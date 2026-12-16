"""Executive CFO and audit intelligence over the company-scoped BC snapshot."""

import os
from decimal import Decimal

import simplejson
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .base_agent import BaseModuleAgent
from .commercial import lookup_tool, review
from ..core.bc_client import BCODataClient
from ..core.llm_router import LLMRouter


class ExecutiveBrief(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(default="", max_length=2000)


def dec(value) -> Decimal:
    """Normalize BC JSON numbers without ever converting through binary float."""
    return value if isinstance(value, Decimal) else Decimal(str(value or 0))


class ExecutiveCFOAgent(BaseModuleAgent):
    module_name = "Executive"

    def get_tools(self) -> list:
        return [
            lookup_tool("lookup_customers", "Look up customers and receivables.", "no"),
            lookup_tool("lookup_vendors", "Look up suppliers and balances.", "no"),
            lookup_tool("lookup_items", "Look up inventory valuation inputs.", "no"),
            lookup_tool("lookup_sales_orders", "Look up open sales orders.", "customer_no"),
            lookup_tool("lookup_purchase_orders", "Look up purchase commitments.", "vendor_no"),
            lookup_tool("lookup_purchase_invoices", "Look up staged purchase invoices.", "vendor_no"),
            lookup_tool("lookup_customer_ledger_entries", "Look up open customer ledger entries.", "customer_no"),
            lookup_tool("lookup_service_orders", "Look up field service orders.", "customer_no"),
            lookup_tool("lookup_gl_entries", "Look up recent G/L entries.", "top"),
        ]

    def system_prompt(self) -> str:
        return ("You are Greencom's CFO and audit intelligence assistant. Answer only from supplied BC evidence, "
                "preserve KES Decimal values, identify compliance gates, and never invent a financial fact.")

    def tool_handlers(self, bc: BCODataClient) -> dict:
        def bounded(reader, value):
            if not isinstance(value, str) or len(value) > 50:
                raise ValueError("Executive lookup identifiers are bounded.")
            return reader(value.strip().upper()) if value.strip() else reader()
        return {
            "lookup_customers": lambda no: bounded(bc.get_customers, no),
            "lookup_vendors": lambda no: bounded(bc.get_vendors, no),
            "lookup_items": lambda no: bounded(bc.get_items, no),
            "lookup_sales_orders": lambda customer_no: bounded(bc.get_sales_orders, customer_no),
            "lookup_purchase_orders": lambda vendor_no: bounded(bc.get_purchase_orders, vendor_no),
            "lookup_purchase_invoices": lambda vendor_no: bounded(bc.get_purchase_invoices, vendor_no),
            "lookup_customer_ledger_entries": lambda customer_no: bounded(
                lambda value=None: bc.get_customer_ledger_entries(value, open_only=True), customer_no),
            "lookup_service_orders": lambda customer_no: bounded(
                lambda value=None: [row for row in bc.get_service_orders() if not value or row.get("customerNo") == value], customer_no),
            "lookup_gl_entries": lambda top: bc.get_gl_entries(int(top)),
        }

    def process_job(self, job_payload: dict) -> dict:
        try:
            brief = ExecutiveBrief.model_validate(
                simplejson.loads(job_payload["inboundPayloadJson"], use_decimal=True))
        except (ValueError, ValidationError):
            return review("Executive brief payload is invalid.", {"issue": "payload"})
        with BCODataClient() as bc:
            snapshot = self.snapshot(bc)
            question = brief.question.strip()
            answer = self.answer(question, snapshot, bc) if question else self.deterministic_answer(snapshot)
        snapshot["executiveAnswer"] = answer
        return review("CFO snapshot is ready for executive review.", snapshot,
                      {"operation": "executiveBrief", "question": question, "answer": answer})

    def snapshot(self, bc: BCODataClient) -> dict:
        customers = bc.get_customers()
        ledger = bc.get_customer_ledger_entries(open_only=True)
        purchase_orders = bc.get_purchase_orders()
        invoices = bc.get_purchase_invoices()
        items = bc.get_items()
        jobs = bc.get_chain_jobs()
        receivable_master = sum((dec(row.get("balanceLcy")) for row in customers), Decimal(0))
        receivable_ledger = sum((dec(row.get("remainingAmtLcy")) for row in ledger), Decimal(0))
        open_statuses = {"open", "released", "pending approval", "pending prepayment"}
        commitments = sum((dec(row.get("amountIncludingVat")) for row in purchase_orders
                           if not str(row.get("status", "")).strip() or
                           str(row.get("status", "")).strip().casefold() in open_statuses), Decimal(0))
        staged = sum((dec(row.get("amountIncludingVat")) for row in invoices), Decimal(0))
        inventory_value = sum((dec(row.get("inventory")) * dec(row.get("lastDirectCost")) for row in items), Decimal(0))
        executed = [row for row in jobs if str(row.get("status", "")).casefold() == "executed"]
        interventions = [row for row in jobs if str(row.get("status", "")).casefold() == "interventionrequired"
                         or row.get("requiresComplianceGate")]
        tokens = sum((int(row.get("inputTokens", 0) or 0) + int(row.get("outputTokens", 0) or 0)
                      for row in jobs), 0)
        latencies = [dec(row.get("latencyMs")) for row in jobs if row.get("latencyMs") is not None]
        average_latency = sum(latencies, Decimal(0)) / Decimal(len(latencies)) if latencies else Decimal(0)
        return {
            "totalCustomerReceivablesKes": receivable_master,
            "openCustomerLedgerBalanceKes": receivable_ledger,
            "totalOpenPurchaseOrderCommitmentsKes": commitments,
            "stagedUnpostedPurchaseInvoicesKes": staged,
            "onHandInventoryValuationKes": inventory_value,
            "automationTelemetry": {"totalJobsExecuted": len(executed), "activeInterventionGates": len(interventions),
                                     "totalTokens": tokens, "averageLatencyMs": average_latency},
            "evidenceCounts": {"customers": len(customers), "openLedgerEntries": len(ledger),
                               "purchaseOrders": len(purchase_orders), "purchaseInvoices": len(invoices),
                               "items": len(items), "jobs": len(jobs)},
        }

    def deterministic_answer(self, snapshot: dict) -> str:
        return (f"Receivables are KES {snapshot['totalCustomerReceivablesKes']}; open ledger balance is "
                f"KES {snapshot['openCustomerLedgerBalanceKes']}. Open PO commitments are KES "
                f"{snapshot['totalOpenPurchaseOrderCommitmentsKes']}; staged invoices are KES "
                f"{snapshot['stagedUnpostedPurchaseInvoicesKes']}. Inventory is valued at KES "
                f"{snapshot['onHandInventoryValuationKes']}.")

    def answer(self, question: str, snapshot: dict, bc: BCODataClient) -> str:
        if not os.environ.get("LLM_API_KEY"):
            return self.deterministic_answer(snapshot)
        result = LLMRouter().run([{"role": "system", "content": self.system_prompt()},
                                  {"role": "user", "content": simplejson.dumps({"question": question, "snapshot": snapshot})}],
                                 self.get_tools(), self.tool_handlers(bc))
        return result.content.strip() or self.deterministic_answer(snapshot)
