"""Loopback supervisor for BC280. Launch from the workspace with python -m worker.main."""

import json
import logging
import os
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Literal
from uuid import UUID

import uvicorn
import simplejson
from dotenv import load_dotenv
from fastapi import APIRouter, BackgroundTasks, FastAPI, Query, Request
from fastapi.routing import APIRoute
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .agents import AGENTS
from .agents.commercial import SalesInquiry, SalesRequest
from .core.bc_client import BCError, BCODataClient
from .core.llm_router import LLMRouter
from .procurement_routes import router as procurement_router
from .finance_routes import router as finance_router
from .service_executive_routes import router as service_executive_router

# Resolve configuration against this module so the current directory cannot select another .env.
load_dotenv(Path(__file__).with_name(".env"))
app = FastAPI(title="Greencom Autonomous ERP Core", version="1.3.0")
app.include_router(procurement_router)
app.include_router(finance_router)
app.include_router(service_executive_router)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
logger = logging.getLogger("greencom.worker")
Module = Literal["Sales", "Inventory", "Procurement", "Finance", "Service", "Executive"]

# Only simultaneous delivery is tracked in memory. BC persists the attempt id,
# job status, analysis and audit history across process restarts.
running_attempts: set[tuple[UUID, UUID]] = set()
attempt_lock = Lock()


class NewJob(BaseModel):
    """Accept root inputs only. BC chooses lineage and owns the initial queue state."""

    model_config = ConfigDict(extra="forbid")
    module: Module
    jobTitle: str = Field(min_length=1, max_length=150)
    sourceReferenceNo: str = Field(default="", max_length=30)
    inboundPayloadJson: str = "{}"
    requiresComplianceGate: bool = False

    @field_validator("inboundPayloadJson")
    @classmethod
    def validate_payload(cls, value):
        """Check the OData text bridge before scheduling a job with malformed JSON."""
        json.loads(value)
        return value


class Reply(BaseModel):
    """Submit a human reply with the transition that wakes the scheduler."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reply: str = Field(min_length=1, max_length=1024)


class JobWebhook(BaseModel):
    """Validate the BC delivery envelope. The persisted job remains the analysis input."""

    jobSystemId: UUID
    entryNo: int
    rootCorrelationId: UUID
    parentJobId: UUID
    chainDepth: int = Field(ge=0, le=5)
    module: Module
    jobTitle: str
    sourceReferenceNo: str
    inboundPayloadJson: str
    humanOverrideNote: str
    dispatchAttemptId: UUID


@app.middleware("http")
async def check_browser_origin(request: Request, call_next):
    """Keep another website from invoking the local Windows account through the browser."""
    origin = request.headers.get("origin")
    if origin and origin != f"{request.url.scheme}://{request.headers.get('host')}":
        return JSONResponse({"detail": "Cross-origin access is disabled."}, status_code=403)
    if request.headers.get("sec-fetch-site") == "cross-site":
        return JSONResponse({"detail": "Cross-site access is disabled."}, status_code=403)
    return await call_next(request)


@app.exception_handler(BCError)
async def bc_failure(request: Request, exc: BCError):
    """Expose BC status for diagnostics while keeping auth and customer payloads private."""
    return JSONResponse({"detail": str(exc)}, status_code=exc.status)


@app.get("/api/health")
def health():
    """Probe the standard BC company API on every request under the current SSPI identity."""
    result = {"companyName": os.environ["BC_COMPANY_NAME"], "llmMode": LLMRouter().mode}
    try:
        with BCODataClient() as bc:
            result["companyId"] = bc.company_id
    except BCError as exc:
        return JSONResponse({**result, "bcConnected": False, "detail": str(exc)}, status_code=503)
    return {**result, "bcConnected": True}


@app.get("/api/jobs")
def jobs(limit: int = Query(50, ge=1, le=250), skip: int = Query(0, ge=0)):
    """Read the command-center queue from BC on demand, newest entries first."""
    with BCODataClient() as bc:
        return bc.list_jobs(limit, skip)


@app.post("/api/jobs", status_code=201)
def create_job(job: NewJob):
    """Let BC commit the new job and its scheduler task together."""
    with BCODataClient() as bc:
        return bc.create({**job.model_dump(), "status": "Queued"})


@app.post("/api/jobs/{job_id}/approve")
def approve(job_id: UUID):
    """Delegate the PendingReview approval check and module dispatch to BC."""
    with BCODataClient() as bc:
        return bc.invoke(job_id, "ApproveAndExecuteJob")


class SalesJsonRequest(Request):
    """Read negotiated price literals directly as decimals before Pydantic validates the order."""

    async def json(self):
        """Avoid introducing binary float rounding on a high-precision portal quote."""
        return simplejson.loads(await self.body(), use_decimal=True)


class SalesRequestRoute(APIRoute):
    """Keep FastAPI validation and OpenAPI while preserving BC decimals on sales intake."""

    def get_route_handler(self):
        """Use the decimal-aware body reader exclusively for this commercial input."""
        original = super().get_route_handler()

        async def handle(request: Request):
            return await original(SalesJsonRequest(request.scope, request.receive))

        return handle


sales_routes = APIRouter(route_class=SalesRequestRoute)


@sales_routes.post("/api/modules/sales/request", status_code=201)
def request_sales_order(request: SalesRequest | SalesInquiry):
    """Create a Queued Sales root through the same BC path used by the generic API and scheduler."""
    reference = request.customerNo if isinstance(request, SalesRequest) else ""
    return create_job(NewJob(module="Sales", jobTitle="Sales order request" + (f" for {reference}" if reference else ""),
                             sourceReferenceNo=reference, inboundPayloadJson=simplejson.dumps(request.model_dump())))


app.include_router(sales_routes)


@app.get("/api/modules/sales-inventory/state")
def sales_inventory_state():
    """Group live BC job identities by their root, including downstream Procurement descendants."""
    with BCODataClient() as bc:
        chains = {}
        for row in bc.get_chain_jobs():
            chains.setdefault(row["rootCorrelationId"], []).append(row)
        state = {"customers": bc.get_customers(), "items": bc.get_items(), "salesOrders": bc.get_sales_orders(),
                 "salesLines": bc.get_sales_lines(), "jobChains": chains}
    # Preserve BC decimal JSON numbers at the HTTP boundary, including negotiated fractional prices.
    return Response(content=simplejson.dumps(state, ensure_ascii=False), media_type="application/json")


@app.post("/api/jobs/{job_id}/intervene")
def intervene(job_id: UUID, note: Reply):
    """A single AL bound action writes the note and requeues an intervention."""
    with BCODataClient() as bc:
        return bc.invoke(job_id, "SubmitInterventionReply", {"reply": note.reply})


def diagnostic(job):
    """Exercise UTF-8 and lineage without contacting a model or posting department documents."""
    payload = json.loads(job["inboundPayloadJson"] or "{}")
    root, parent = UUID(job["rootCorrelationId"]), UUID(job["parentJobId"])
    depth = job["chainDepth"]
    if depth == 0:
        if parent.int or root != UUID(job["id"]):
            raise ValueError("Invalid root lineage.")
    elif not 1 <= depth <= 5 or not parent.int or not root.int:
        raise ValueError("Invalid child lineage.")
    return {
        "status": "PendingReview",
        "agentReasoning": "Stage 1 validated the BC job and its JSON payload.",
        "agentAnalysisJson": json.dumps({"module": job["module"], "echo": payload}, ensure_ascii=False),
        "executionPlanJson": json.dumps({"operation": "diagnostic", "requiresHumanApproval": True}),
        "inputTokens": 0, "outputTokens": 0, "errorMessage": "",
    }


def supervise(job, key):
    """Finish the accepted revision with one conditional write. A 412 preserves a newer decision."""
    started = monotonic()
    try:
        with BCODataClient() as bc:
            try:
                agent_class = AGENTS.get(job["module"])
                if agent_class:
                    agent = agent_class()
                    if agent.module_name != job["module"]:
                        raise ValueError("Module registry mismatch.")
                    changes = agent.process_job(job)
                else:
                    changes = diagnostic(job)
                if changes.get("status") not in {"PendingReview", "InterventionRequired", "Failed"}:
                    raise ValueError("Invalid agent result status.")
            except Exception as exc:
                # Exception messages can contain customer and provider data. Record the safe class.
                changes = {"status": "Failed", "errorMessage": f"Analysis failed ({type(exc).__name__})."}
            changes["latencyMs"] = round((monotonic() - started) * 1000)
            bc.patch(job["id"], changes, etag=job["@odata.etag"])
    except BCError as exc:
        # A transport failure after PATCH is ambiguous. Leave SQL state authoritative
        # and allow recovery from the BC command page once connectivity returns.
        logger.warning("Job %s attempt %s writeback: %s", *key, exc)
    finally:
        with attempt_lock:
            running_attempts.discard(key)


@app.post("/webhook/erp-job", status_code=202)
def webhook(event: JobWebhook, tasks: BackgroundTasks):
    """Acknowledge after reading the committed BC snapshot. Dispatch analysis after HTTP 202."""
    key = (event.jobSystemId, event.dispatchAttemptId)
    with BCODataClient() as bc:
        job = bc.get(event.jobSystemId)
    if job["status"] != "Processing" or UUID(job["dispatchAttemptId"]) != event.dispatchAttemptId:
        return {"accepted": True, "detail": "Attempt already superseded."}
    if not job.get("@odata.etag"):
        raise BCError(502, "BC280 omitted the processing revision ETag.")
    with attempt_lock:
        if key in running_attempts:
            return {"accepted": True, "detail": "Attempt in progress."}
        running_attempts.add(key)
    tasks.add_task(supervise, job, key)
    return {"accepted": True, "jobSystemId": event.jobSystemId}


if __name__ == "__main__":
    # Match the AL service-tier loopback destination. Run one supervisor per BC host.
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8040")))
