"""Local bid intake and state endpoints sharing the Stage 1 Windows identity and job lifecycle."""

import hashlib
import re
from decimal import Decimal
from pathlib import Path
from typing import Literal
from uuid import UUID

import simplejson
from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.datastructures import UploadFile
from openai import OpenAIError

from .agents.commercial import BusinessCode
from .agents.procurement_agent import DemandLine, ProcurementModuleAgent, VendorBid
from .core.bc_client import BCError, BCODataClient
from .core.bid_documents import MAX_FILE_BYTES, extract_quote_text, native_bids
from .core.llm_router import LLMRouter

router = APIRouter(prefix="/api/modules/procurement")


class BidSubmission(BaseModel):
    """Evidence intake cannot set a human override, change job lineage or authorize a purchase."""
    model_config = ConfigDict(extra="forbid")
    parentProcurementJobId: UUID | None = None
    referenceNo: str = Field(default="", max_length=30)
    yourReference: str = Field(default="", max_length=35)
    preferredVendorNo: BusinessCode | None = None
    currency: Literal["KES"] = "KES"
    vendorBids: list[VendorBid] = Field(default_factory=list)
    replenishmentLines: list[DemandLine] = Field(default_factory=list)


async def read_submission(request: Request):
    """Parse either JSON or multipart fully before a single BC write; preserve decimal literals."""
    media = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if media == "application/json":
        raw = simplejson.loads(await request.body(), use_decimal=True)
        return BidSubmission.model_validate({"vendorBids": raw} if isinstance(raw, list) else raw), []
    if media != "multipart/form-data":
        raise HTTPException(415, "Use application/json or multipart/form-data.")
    files = []
    async with request.form(max_files=12, max_fields=12) as form:
        bid_field = form.get("bidsJson", "{}")
        if not isinstance(bid_field, str):
            raise ValueError("bidsJson must be a JSON text field.")
        raw = simplejson.loads(bid_field, use_decimal=True)
        if isinstance(raw, list):
            raw = {"vendorBids": raw}
        if not isinstance(raw, dict):
            raise ValueError("bidsJson must be a bid array or submission object.")
        for key in ("parentProcurementJobId", "referenceNo", "yourReference", "preferredVendorNo"):
            if form.get(key):
                raw[key] = form[key]
        for upload in form.getlist("files"):
            if not isinstance(upload, UploadFile):
                raise ValueError("The files field must contain an uploaded quotation.")
            data = await upload.read(MAX_FILE_BYTES + 1)
            if len(data) > MAX_FILE_BYTES:
                raise ValueError("A quotation exceeds 10 MiB.")
            files.append((Path(upload.filename or "").name, data))
    return BidSubmission.model_validate(raw), files


def extract_bids(filename, data, bc):
    """A native table or JSON needs no model. Free-layout text uses the configured read-only extractor."""
    text = extract_quote_text(filename, data)
    rows = native_bids(text)
    evidence = {"filename": filename, "sha256": hashlib.sha256(data).hexdigest(), "extraction": "native"}
    model_extracted = rows is None
    if rows is None:
        agent = ProcurementModuleAgent()
        result = LLMRouter().run([{"role": "system", "content": agent.system_prompt()}, {"role": "user", "content": text}],
                                 agent.get_tools(), agent.tool_handlers(bc))
        parsed = simplejson.loads(result.content, use_decimal=True)
        rows = parsed.get("vendorBids") if isinstance(parsed, dict) else parsed
        evidence.update(extraction="model", inputTokens=result.input_tokens, outputTokens=result.output_tokens,
                        extractedText=text)
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"No complete supplier quotation could be extracted from {filename}.")
    bids = [VendorBid.model_validate(row) for row in rows]
    if model_extracted:
        # A model may identify the BC item, but a quantity or price sourced only from
        # a master record is not a quote. Match the decimal literals in the supplier text.
        literals = {Decimal(token.replace(",", "")) for token in
                    re.findall(r"(?<![\w.])-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![\w.])", text)}
        for bid in bids:
            amounts = {value for line in bid.lines for value in (line.quantity, line.quotedUnitCost)}
            if bid.freightKes:
                amounts.add(bid.freightKes)
            if bid.leadTimeDays is not None:
                amounts.add(Decimal(bid.leadTimeDays))
            if not amounts <= literals:
                raise ValueError("Extracted quote figures could not be verified against the document. Submit named columns or bid JSON.")
    evidence["vendors"] = [bid.vendorNo for bid in bids]
    return bids, evidence


def store_submission(submission, files):
    """Merge by vendor on the existing RFQ revision. A replacement quote retains the other bids and order context."""
    with BCODataClient() as bc:
        bids = list(submission.vendorBids)
        evidence = []
        for filename, data in files:
            extracted, record = extract_bids(filename, data, bc)
            bids.extend(extracted)
            evidence.append(record)
        if len({bid.vendorNo for bid in bids}) != len(bids):
            raise ValueError("Submit one complete bid per vendor in a single submission.")
        if submission.parentProcurementJobId:
            job = bc.get(submission.parentProcurementJobId)
            if job["module"] != "Procurement" or job["status"] != "InterventionRequired":
                raise BCError(409, "Submit bids to a Procurement job in InterventionRequired.")
            if submission.replenishmentLines:
                raise ValueError("Use the existing RFQ demand when submitting quotes to a linked job.")
            if not bids and not submission.preferredVendorNo:
                raise ValueError("Supply vendor quotes or a preferred vendor for this RFQ.")
            inbound = simplejson.loads(job["inboundPayloadJson"], use_decimal=True)
            current = {bid["vendorNo"].strip().upper(): bid for bid in inbound.get("vendorBids", [])}
            current.update({bid.vendorNo: bid.model_dump() for bid in bids})
            inbound["vendorBids"] = list(current.values())
            if submission.preferredVendorNo:
                inbound["preferredVendorNo"] = submission.preferredVendorNo
            if submission.yourReference or submission.referenceNo:
                inbound["yourReference"] = submission.yourReference or submission.referenceNo
            inbound.setdefault("documents", []).extend(evidence)
            bc.resume_procurement(job, simplejson.dumps(inbound))
            return JSONResponse({"id": job["id"], "rootCorrelationId": job["rootCorrelationId"],
                                 "parentJobId": job["parentJobId"], "chainDepth": job["chainDepth"],
                                 "requeued": True}, status_code=200)
        if not bids and not submission.replenishmentLines:
            raise ValueError("A standalone RFQ needs requested lines or supplier bids.")
        inbound = submission.model_dump(exclude={"parentProcurementJobId", "vendorBids"}, exclude_none=True)
        inbound.update(vendorBids=[bid.model_dump() for bid in bids], documents=evidence)
        created = bc.create({"module": "Procurement", "status": "Queued", "jobTitle": "Supplier bid evaluation",
                             "sourceReferenceNo": submission.referenceNo, "inboundPayloadJson": simplejson.dumps(inbound)})
        return Response(simplejson.dumps(created), status_code=201, media_type="application/json")


@router.post("/submit-bids", responses={201: {"description": "Standalone Procurement job created"}},
             openapi_extra={"requestBody": {"required": True, "content": {
                 "application/json": {"schema": {"type": "object"}, "example": {
                     "referenceNo": "RFQ-1", "vendorBids": [{"vendorNo": "V1", "lines": [
                         {"itemNo": "I1", "quantity": "2", "quotedUnitCost": "100.00"}]}]}},
                 "multipart/form-data": {"schema": {"type": "object", "properties": {
                     "files": {"type": "array", "items": {"type": "string", "format": "binary"}},
                     "referenceNo": {"type": "string"}, "parentProcurementJobId": {"type": "string", "format": "uuid"},
                     "bidsJson": {"type": "string"}}}}}}})
async def submit_bids(request: Request):
    """Accept structured or uploaded supplier quotes without blocking the event loop on BC or parsing."""
    try:
        submission, files = await read_submission(request)
        return await run_in_threadpool(store_submission, submission, files)
    except ValidationError as exc:
        raise HTTPException(422, exc.errors(include_input=False, include_context=False, include_url=False)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except OpenAIError as exc:
        raise HTTPException(502, "The configured model could not interpret this layout. Submit a named-column table or bid JSON.") from exc


@router.get("/state")
def procurement_state():
    """Return live company purchase records and the Procurement jobs that explain the awards."""
    with BCODataClient() as bc:
        state = {"vendors": bc.get_vendors(), "purchaseOrders": bc.get_purchase_orders(),
                 "purchaseLines": bc.get_purchase_lines(), "jobs": bc.get_procurement_jobs()}
    return Response(simplejson.dumps(state, ensure_ascii=False), media_type="application/json")
