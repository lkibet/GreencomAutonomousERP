"""Field Service, CFO and unified Command Center HTTP surfaces."""

from decimal import Decimal
from pathlib import Path

import simplejson
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .core.bc_client import BCODataClient
from .core.llm_router import LLMRouter

router = APIRouter()
PORTAL_PATH = Path(__file__).resolve().parent.parent / "portal" / "index.html"


class DispatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customerNo: str = Field(min_length=1, max_length=20)
    description: str = Field(min_length=1, max_length=100)
    priority: str = Field(default="Normal", max_length=30)
    resourceNo: str | None = Field(default=None, max_length=20)
    hours: Decimal = Field(default=Decimal("1"), gt=0)
    spareParts: list[dict] = Field(default_factory=list)


class ExecutiveAsk(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(default="", max_length=2000)


async def body_json(request: Request):
    try:
        return simplejson.loads(await request.body(), use_decimal=True)
    except ValueError as exc:
        raise HTTPException(422, "Request body must be valid JSON.") from exc


@router.get("/", include_in_schema=False)
def portal():
    """Serve the zero-build portal from the same loopback origin as the worker."""
    return FileResponse(PORTAL_PATH)


@router.post("/api/modules/service/dispatch", status_code=201)
async def dispatch_service(request: Request):
    try:
        payload = DispatchRequest.model_validate(await body_json(request))
    except ValidationError as exc:
        raise HTTPException(422, exc.errors(include_input=False, include_context=False, include_url=False)) from exc
    with BCODataClient() as bc:
        return Response(simplejson.dumps(bc.create({
            "module": "Service", "status": "Queued", "jobTitle": "Field Service dispatch",
            "sourceReferenceNo": payload.customerNo,
            "inboundPayloadJson": simplejson.dumps(payload.model_dump(), ensure_ascii=False),
        })), status_code=201, media_type="application/json")


@router.post("/api/modules/executive/ask", status_code=201)
async def ask_executive(request: Request):
    try:
        payload = ExecutiveAsk.model_validate(await body_json(request))
    except ValidationError as exc:
        raise HTTPException(422, exc.errors(include_input=False, include_context=False, include_url=False)) from exc
    with BCODataClient() as bc:
        return Response(simplejson.dumps(bc.create({
            "module": "Executive", "status": "Queued", "jobTitle": "CFO intelligence brief",
            "sourceReferenceNo": "EXECUTIVE",
            "inboundPayloadJson": simplejson.dumps(payload.model_dump(), ensure_ascii=False),
        })), status_code=201, media_type="application/json")


@router.get("/api/enterprise/command-center")
def command_center():
    """Return one company-scoped snapshot for every role in the portal."""
    def rows(value):
        return value if isinstance(value, list) else []

    with BCODataClient() as bc:
        jobs = rows(bc.get_chain_jobs())
        chains = {}
        for job in jobs:
            chains.setdefault(job.get("rootCorrelationId"), []).append(job)
        for chain_rows in chains.values():
            chain_rows.sort(key=lambda row: (row.get("chainDepth", 0), row.get("entryNo", 0)))
        customers = rows(bc.get_customers())
        items = rows(bc.get_items())
        vendors = rows(bc.get_vendors())
        purchase_orders = rows(bc.get_purchase_orders())
        invoices = rows(bc.get_purchase_invoices())
        journals = rows(bc.get_gen_journal_lines("GC-RECON"))
        state = {
            "companyName": bc.company_name, "companyId": bc.company_id, "bcVersion": "BC280",
            "llmMode": LLMRouter().mode,
            "kpis": {
                "activeAgentChains": len({job.get("rootCorrelationId") for job in jobs
                                           if str(job.get("status", "")).casefold() not in {"executed", "failed"}}),
                "pendingHumanReviews": sum(str(job.get("status", "")).casefold() == "pendingreview" for job in jobs),
                "complianceAlerts": sum(bool(job.get("requiresComplianceGate")) or
                                         str(job.get("status", "")).casefold() == "interventionrequired" for job in jobs),
                "openSalesOrders": len([row for row in rows(bc.get_sales_orders())
                                        if str(row.get("status", "")).casefold() not in {"closed", "cancelled"}]),
                "openPurchaseOrders": len([row for row in purchase_orders
                                           if str(row.get("status", "")).casefold() not in {"closed", "cancelled"}]),
                "stagedInvoicesAndJournals": len(invoices) + len(journals),
            },
            "jobs": jobs, "jobChains": chains,
            "procurementWaitingJobs": [job for job in jobs if job.get("module") == "Procurement" and
                                        str(job.get("status", "")).casefold() == "interventionrequired"],
            "customers": customers, "items": items, "vendors": vendors,
            "resources": rows(bc.get_resources()), "salesOrders": rows(bc.get_sales_orders()),
            "purchaseOrders": purchase_orders, "purchaseInvoices": invoices,
            "serviceOrders": rows(bc.get_service_orders()),
            "customerLedgerEntries": rows(bc.get_customer_ledger_entries()),
            "genJournalLines": rows(bc.get_gen_journal_lines()),
        }
    return Response(simplejson.dumps(state, ensure_ascii=False), media_type="application/json")
