"""Sales analysis stages a reviewable order; Business Central creates it on approval."""

from collections import defaultdict
from decimal import Decimal

import simplejson
from pydantic import ValidationError

from .base_agent import BaseModuleAgent
from .commercial import SalesInquiry, SalesRequest, blocked_customer, lookup_tool, review
from ..core.bc_client import BCODataClient
from ..core.llm_router import LLMRouter


class SalesModuleAgent(BaseModuleAgent):
    """Verify customer credit, negotiated prices and total base-unit demand against live BC rows."""

    module_name = "Sales"

    def get_tools(self) -> list:
        """The model may look up facts for an inquiry. All three tools are read-only."""
        return [
            lookup_tool("lookup_customers", "Look up a customer by exact BC number.", "no"),
            lookup_tool("lookup_items", "Look up an item by exact BC number.", "no"),
            lookup_tool("lookup_sales_orders", "Look up a sell-to customer's orders.", "customer_no"),
        ]

    def system_prompt(self) -> str:
        """Limit the model to extracting a proposal. Python and BC own the actual compliance gates."""
        return ("Extract one requested order as JSON with customerNo, externalDocumentNo, and lines "
                "containing itemNo, quantity and optional unitPrice. Quantities use base units and prices use LCY. "
                "Use read-only tools to resolve references. Keep explicit negotiated prices. Omit unitPrice "
                "when unspecified. Never invent customers, quantities or items. If ambiguous return {}.")

    def tool_handlers(self, bc: BCODataClient) -> dict:
        """Project only the fields needed to interpret the inquiry before returning data to the model."""
        def lookup(reader, code, fields):
            """Enforce a specific document or master-data code even for a malformed tool call."""
            if not isinstance(code, str) or not code.strip() or len(code) > 20:
                raise ValueError("A BC lookup needs one specific code of at most 20 characters.")
            return [{key: row[key] for key in fields} for row in reader(code.strip().upper())]

        return {
            "lookup_customers": lambda no: lookup(bc.get_customers, no, ("no", "name", "blocked")),
            "lookup_items": lambda no: lookup(bc.get_items, no, ("no", "description", "baseUnitOfMeasure", "unitPrice")),
            "lookup_sales_orders": lambda customer_no: lookup(bc.get_sales_orders, customer_no,
                                                              ("no", "externalDocumentNo", "orderDate", "status")),
        }

    def process_job(self, job_payload: dict) -> dict:
        """Structured portal orders work offline from the model. Free text goes through the tool router."""
        raw = simplejson.loads(job_payload["inboundPayloadJson"], use_decimal=True)
        usage = None
        with BCODataClient() as bc:
            if isinstance(raw, dict) and "requestText" in raw:
                inquiry = SalesInquiry.model_validate(raw)
                usage = LLMRouter().run(
                    [{"role": "system", "content": self.system_prompt()},
                     {"role": "user", "content": simplejson.dumps({"request": inquiry.requestText,
                                           "clarification": job_payload.get("humanOverrideNote", "")})}],
                    self.get_tools(), self.tool_handlers(bc))
                try:
                    raw = simplejson.loads(usage.content, use_decimal=True)
                except ValueError:
                    raw = {}
            try:
                request = SalesRequest.model_validate(raw)
            except ValidationError:
                result = review("Supply a customer number and valid item lines, quantities and LCY prices.",
                                {"issue": "Invalid sales request"})
            else:
                result = self.assess(request, bc, bool((job_payload.get("humanOverrideNote") or "").strip()))
        if usage:
            result.update(inputTokens=usage.input_tokens, outputTokens=usage.output_tokens)
        return result

    def assess(self, request: SalesRequest, bc: BCODataClient, override: bool) -> dict:
        """Re-read master data even after a model lookup. Only BC-backed facts enter the reviewed plan."""
        customers = bc.get_customers(request.customerNo)
        if len(customers) != 1:
            return review(f"Customer {request.customerNo} could not be resolved.", {"customerNo": request.customerNo})
        customer = customers[0]
        items = {}
        demand = defaultdict(Decimal)
        lines = []
        total = Decimal(0)
        for line in request.lines:
            if line.itemNo not in items:
                rows = bc.get_items(line.itemNo)
                if len(rows) != 1 or rows[0]["blocked"]:
                    return review(f"Item {line.itemNo} is missing or blocked.", {"itemNo": line.itemNo})
                items[line.itemNo] = rows[0]
            price = line.unitPrice if line.unitPrice is not None else Decimal(str(items[line.itemNo]["unitPrice"]))
            lines.append({"itemNo": line.itemNo, "quantity": line.quantity, "unitPrice": price})
            demand[line.itemNo] += line.quantity
            total += line.quantity * price

        limit = Decimal(str(customer["creditLimitLcy"]))
        available = limit - Decimal(str(customer["balanceLcy"]))
        gap = max(Decimal(0), total - available) if limit > 0 else Decimal(0)
        blocked = blocked_customer(customer["blocked"])
        shortages = []
        for no, quantity in demand.items():
            stock = Decimal(str(items[no]["inventory"]))
            if quantity > stock:
                shortages.append({"itemNo": no, "orderedQty": quantity, "availableStock": stock,
                                  "shortfallQty": quantity - stock})
        analysis = {"customerNo": request.customerNo, "customerBlocked": blocked, "creditLimitLcy": limit,
                    "availableCreditLcy": available, "orderTotalLcy": total, "creditShortfallLcy": gap,
                    "humanOverridePresent": override, "shortfallLines": shortages}
        if (blocked or gap > 0) and not override:
            return review(f"Customer {request.customerNo}: block {customer['blocked']!r}, order {total} LCY, "
                          f"available credit {available} LCY, credit shortfall {gap} LCY.", analysis)
        summary = f"Review {len(lines)} sales line(s) totaling {total} LCY."
        if shortages:
            summary += " Stock is short. Approval will enqueue Inventory if the shortage persists."
        return review(summary, analysis, {"customerNo": request.customerNo,
                      "externalDocumentNo": request.externalDocumentNo, "lines": lines})
