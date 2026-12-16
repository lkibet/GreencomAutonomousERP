"""Finance matching for supplier invoices and Treasury statements."""

from collections import defaultdict
from decimal import Decimal
from typing import Annotated, Any, Literal

import simplejson
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from .base_agent import BaseModuleAgent
from .commercial import BusinessCode, lookup_tool, review
from ..core.bc_client import BCODataClient


Phone = Annotated[str, StringConstraints(strip_whitespace=True, min_length=7, max_length=30)]


class InvoiceLine(BaseModel):
    itemNo: BusinessCode
    quantity: Decimal = Field(gt=0)
    unitCost: Decimal = Field(ge=0)


class InvoicePayload(BaseModel):
    taskType: Literal["Invoice3WayMatch"] = "Invoice3WayMatch"
    vendorNo: BusinessCode
    poNo: str = Field(min_length=1, max_length=30)
    vendorInvoiceNo: str = Field(min_length=1, max_length=50)
    etimsCuNo: str = ""
    lines: list[InvoiceLine] = Field(min_length=1)


class PaymentRow(BaseModel):
    transactionRef: str = Field(min_length=1, max_length=100)
    payerName: str = ""
    payerPhone: Phone = ""
    customerNo: BusinessCode | None = None
    amountKes: Decimal = Field(gt=0)
    paymentDate: str = ""


class TreasuryPayload(BaseModel):
    taskType: Literal["TreasuryRecon"] = "TreasuryRecon"
    payments: list[PaymentRow] = Field(min_length=1)


def normalize_phone(value: str) -> str:
    """Treat 07/01 and +254 Kenyan forms as the same national number."""
    digits = "".join(char for char in (value or "") if char.isdigit())
    if digits.startswith("254"):
        return digits[3:]
    if digits.startswith("0"):
        return digits[1:]
    return digits


def is_blocked(value: object) -> bool:
    """BC may serialize a blank enum as whitespace, an escape token, or false in test/API adapters."""
    return value not in (None, False, "", " ", "_x0020_") and str(value).strip().lower() not in {"false", "none"}


class FinanceModuleAgent(BaseModuleAgent):
    module_name = "Finance"

    def get_tools(self) -> list:
        return [
            lookup_tool("lookup_purchase_orders", "Look up a purchase order by number.", "order_no"),
            lookup_tool("lookup_purchase_lines", "Look up purchase lines by order number.", "document_no"),
            lookup_tool("lookup_purchase_receipts", "Look up posted purchase receipts by order number.", "order_no"),
            lookup_tool("lookup_purchase_receipt_lines", "Look up receipt lines by order number.", "order_no"),
            lookup_tool("lookup_purchase_invoices", "Look up supplier invoices by vendor number.", "vendor_no"),
            lookup_tool("lookup_customers", "Look up a customer by number.", "no"),
            lookup_tool("lookup_customer_ledger_entries", "Look up open customer ledger entries.", "customer_no"),
        ]

    def system_prompt(self) -> str:
        return ("Extract Finance evidence only. Supplier invoices require vendorNo, poNo, vendorInvoiceNo, "
                "etimsCuNo and item lines. Payment rows require transactionRef, payer identity and amountKes. "
                "Use read-only BC tools. Never invent ledger entries or CU numbers.")

    def tool_handlers(self, bc: BCODataClient) -> dict:
        def scoped(reader, value):
            if not isinstance(value, str) or not value.strip() or len(value) > 50:
                raise ValueError("Finance lookup requires one bounded identifier.")
            return reader(value.strip().upper())
        return {
            "lookup_purchase_orders": lambda order_no: scoped(bc.get_purchase_orders, order_no),
            "lookup_purchase_lines": lambda document_no: scoped(bc.get_purchase_lines, document_no),
            "lookup_purchase_receipts": lambda order_no: scoped(bc.get_purchase_receipts, order_no),
            "lookup_purchase_receipt_lines": lambda order_no: scoped(bc.get_purchase_receipt_lines, order_no),
            "lookup_purchase_invoices": lambda vendor_no: scoped(bc.get_purchase_invoices, vendor_no),
            "lookup_customers": lambda no: scoped(bc.get_customers, no),
            "lookup_customer_ledger_entries": lambda customer_no: scoped(
                lambda value: bc.get_customer_ledger_entries(value, open_only=True), customer_no),
        }

    def process_job(self, job_payload: dict) -> dict:
        try:
            raw = simplejson.loads(job_payload["inboundPayloadJson"], use_decimal=True)
            task = raw.get("taskType") if isinstance(raw, dict) else None
            if task == "Invoice3WayMatch":
                payload = InvoicePayload.model_validate(raw)
            elif task == "TreasuryRecon":
                payload = TreasuryPayload.model_validate(raw)
            else:
                return review("Finance taskType must be Invoice3WayMatch or TreasuryRecon.", {"issue": "taskType"})
        except (ValueError, ValidationError):
            return review("Finance payload is invalid or incomplete.", {"issue": "payload"})
        note = (job_payload.get("humanOverrideNote") or "").strip()
        with BCODataClient() as bc:
            if isinstance(payload, InvoicePayload):
                return self.match_invoice(payload, bc, note)
            return self.reconcile(payload, bc, note)

    def match_invoice(self, invoice: InvoicePayload, bc: BCODataClient, note: str) -> dict:
        vendors = bc.get_vendors(invoice.vendorNo)
        orders = bc.get_purchase_orders()
        order = next((row for row in orders if row.get("no") == invoice.poNo), None)
        analysis: dict[str, Any] = {"taskType": "Invoice3WayMatch", "poNo": invoice.poNo,
                                    "vendorNo": invoice.vendorNo, "etimsCuNo": invoice.etimsCuNo,
                                    "lineMatches": []}
        issues = []
        if len(vendors) != 1 or is_blocked(vendors[0].get("blocked")):
            issues.append(f"Vendor {invoice.vendorNo} is missing or blocked.")
        if not order:
            issues.append(f"Purchase Order {invoice.poNo} was not found.")
        elif order.get("buyFromVendorNo") != invoice.vendorNo:
            issues.append(f"Purchase Order {invoice.poNo} belongs to another vendor.")
        if not invoice.etimsCuNo or len(invoice.etimsCuNo.strip()) < 10 or not invoice.etimsCuNo.replace("-", "").isalnum():
            issues.append("KRA eTIMS Control Unit verification failed.")
        po_lines = {row.get("no"): row for row in bc.get_purchase_lines(invoice.poNo)}
        receipts = bc.get_purchase_receipt_lines(invoice.poNo)
        received = defaultdict(Decimal)
        for row in receipts:
            received[row.get("no")] += Decimal(str(row.get("quantity", 0)))
        for line in invoice.lines:
            po = po_lines.get(line.itemNo)
            received_qty = received[line.itemNo]
            if po:
                received_qty = max(received_qty, Decimal(str(po.get("quantityReceived", 0))))
            expected_cost = Decimal(str(po.get("directUnitCost", 0))) if po else None
            match = {"itemNo": line.itemNo, "invoiceQty": line.quantity, "receivedQty": received_qty,
                     "invoiceUnitCost": line.unitCost, "poUnitCost": expected_cost}
            analysis["lineMatches"].append(match)
            if not po:
                issues.append(f"Item {line.itemNo} is absent from PO {invoice.poNo}.")
            elif received_qty < line.quantity:
                issues.append(f"Item {line.itemNo} invoice quantity exceeds received quantity.")
            elif expected_cost != line.unitCost:
                issues.append(f"Item {line.itemNo} invoice cost {line.unitCost} differs from PO cost {expected_cost}.")
        if issues and not note:
            analysis["issues"] = issues
            return review("Invoice match requires intervention. " + " ".join(issues), analysis)
        plan = {"actionType": "CreatePurchaseInvoice", "vendorNo": invoice.vendorNo, "poNo": invoice.poNo,
                "vendorInvoiceNo": invoice.vendorInvoiceNo, "etimsCuNo": invoice.etimsCuNo,
                "lines": [line.model_dump() for line in invoice.lines]}
        return review("3-way match is ready for Finance approval.", analysis, plan)

    def reconcile(self, payload: TreasuryPayload, bc: BCODataClient, note: str) -> dict:
        customers = bc.get_customers()
        analysis: dict[str, Any] = {"taskType": "TreasuryRecon", "payments": []}
        journal_lines = []
        issues = []
        for payment in payload.payments:
            candidates = []
            if payment.customerNo:
                candidates = [c for c in customers if c.get("no") == payment.customerNo]
            if not candidates and payment.payerPhone:
                phone = normalize_phone(payment.payerPhone)
                candidates = [c for c in customers if normalize_phone(c.get("phoneNo", "")) == phone]
            if not candidates and payment.payerName:
                candidates = [c for c in customers if str(c.get("name", "")).casefold() == payment.payerName.casefold()]
            candidates = [c for c in candidates if not is_blocked(c.get("blocked"))]
            row = {"transactionRef": payment.transactionRef, "amountKes": payment.amountKes,
                   "candidateCustomers": [c.get("no") for c in candidates], "allocations": []}
            if len(candidates) != 1:
                issues.append(f"Payment {payment.transactionRef} did not uniquely match an unblocked customer.")
                analysis["payments"].append(row)
                continue
            customer = candidates[0]
            remaining = payment.amountKes
            entries = sorted(bc.get_customer_ledger_entries(customer["no"], open_only=True),
                             key=lambda entry: (entry.get("postingDate", ""), entry.get("entryNo", 0)))
            for entry in entries:
                if remaining <= 0:
                    break
                open_amount = Decimal(str(entry.get("remainingAmtLcy", 0)))
                allocation = min(remaining, open_amount)
                if allocation <= 0:
                    continue
                row["allocations"].append({"documentNo": entry.get("documentNo"), "amountKes": allocation})
                journal_lines.append({"customerNo": customer["no"], "amount": -allocation,
                                      "appliesToDocNo": entry.get("documentNo", ""), "transactionRef": payment.transactionRef,
                                      "description": f"FIFO receipt {payment.transactionRef}"})
                remaining -= allocation
            row["unallocatedKes"] = remaining
            if remaining > 0 and not note:
                issues.append(f"Payment {payment.transactionRef} has {remaining} KES unapplied.")
            if remaining > 0 and note:
                journal_lines.append({"customerNo": customer["no"], "amount": -remaining, "appliesToDocNo": "",
                                      "transactionRef": payment.transactionRef, "description": "On-account receipt"})
            analysis["payments"].append(row)
        if issues:
            analysis["issues"] = issues
            return review("Treasury reconciliation requires intervention. " + " ".join(issues), analysis)
        return review("Treasury reconciliation is balanced and ready for approval.", analysis,
                      {"actionType": "StageCashReceiptJournal", "journalLines": journal_lines})
