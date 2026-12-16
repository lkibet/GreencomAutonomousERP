"""Finance intake routes for supplier invoices and statement reconciliation."""

from pathlib import Path
from uuid import UUID

import simplejson
from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import ValidationError
from starlette.datastructures import UploadFile

from .agents.finance_agent import FinanceModuleAgent
from .core.bc_client import BCODataClient
from .core.finance_documents import extract_payment_statement, extract_supplier_invoice

router = APIRouter(prefix="/api/modules/finance")


async def payload_and_file(request: Request, allowed: set[str]):
    content_type = request.headers.get("content-type", "").split(";")[0].lower()
    if content_type == "application/json":
        return simplejson.loads(await request.body(), use_decimal=True), None
    if content_type != "multipart/form-data":
        raise HTTPException(415, "Use application/json or multipart/form-data.")
    async with request.form(max_files=2, max_fields=8) as form:
        upload = next((value for value in form.getlist("file") if isinstance(value, UploadFile)), None)
        if not upload:
            raise ValueError("Supply one Finance document in the file field.")
        if Path(upload.filename or "").suffix.lower() not in allowed:
            raise ValueError("The uploaded Finance document has an unsupported type.")
        data = await upload.read(10 * 1024 * 1024 + 1)
        if len(data) > 10 * 1024 * 1024:
            raise ValueError("The Finance document exceeds 10 MiB.")
        return {"filename": Path(upload.filename or "").name, "data": data}, upload


def create_finance_job(payload: dict, source: str = ""):
    with BCODataClient() as bc:
        created = bc.create({"module": "Finance", "status": "Queued",
                             "jobTitle": "Finance " + payload.get("taskType", "review"),
                             "sourceReferenceNo": source, "inboundPayloadJson": simplejson.dumps(payload)})
    return Response(simplejson.dumps(created), status_code=201, media_type="application/json")


@router.post("/submit-invoice", status_code=201)
async def submit_invoice(request: Request):
    try:
        value, upload = await payload_and_file(request, {".pdf", ".json"})
        if upload:
            payload, evidence = extract_supplier_invoice(value["filename"], value["data"])
            payload.setdefault("taskType", "Invoice3WayMatch")
            payload["documents"] = [evidence]
        else:
            payload = value
            payload.setdefault("taskType", "Invoice3WayMatch")
        return await run_in_threadpool(create_finance_job, payload, payload.get("poNo", ""))
    except (ValueError, ValidationError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/reconcile-payments", status_code=201)
async def reconcile_payments(request: Request):
    try:
        value, upload = await payload_and_file(request, {".csv", ".xlsx", ".json"})
        if upload:
            rows, evidence = extract_payment_statement(value["filename"], value["data"])
            payload = {"taskType": "TreasuryRecon", "payments": rows, "documents": [evidence]}
        else:
            payload = value
            payload.setdefault("taskType", "TreasuryRecon")
        return await run_in_threadpool(create_finance_job, payload)
    except (ValueError, ValidationError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/state")
def finance_state():
    with BCODataClient() as bc:
        state = {"purchaseReceipts": bc.get_purchase_receipts(),
                 "purchaseInvoices": bc.get_purchase_invoices(),
                 "customerLedgerEntries": bc.get_customer_ledger_entries(),
                 "genJournalLines": bc.get_gen_journal_lines(),
                 "jobs": bc._rows("agentJobs", {"$filter": "module eq 'Finance'", "$orderby": "entryNo desc"})}
    return Response(simplejson.dumps(state, ensure_ascii=False), media_type="application/json")
