"""Deterministic Field Service dispatch planning against live BC master data."""

from decimal import Decimal
from typing import Annotated

import simplejson
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from .base_agent import BaseModuleAgent
from .commercial import BusinessCode, Quantity, Price, lookup_tool, review, blocked_customer
from ..core.bc_client import BCODataClient


ResourceCode = Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, min_length=1, max_length=20)]


class SparePart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    itemNo: BusinessCode
    quantity: Quantity
    unitPrice: Price | None = None


class ServiceDispatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customerNo: BusinessCode
    description: str = Field(min_length=1, max_length=100)
    priority: str = Field(default="Normal", max_length=30)
    resourceNo: ResourceCode | None = None
    hours: Quantity = Decimal("1")
    spareParts: list[SparePart] = Field(default_factory=list)


class ServiceModuleAgent(BaseModuleAgent):
    """Verify customer, technician and stock gates before staging a service order."""

    module_name = "Service"

    def get_tools(self) -> list:
        return [
            lookup_tool("lookup_customers", "Look up a customer by exact BC number.", "no"),
            lookup_tool("lookup_resources", "Look up a field technician by exact BC number.", "no"),
            lookup_tool("lookup_items", "Look up a spare part by exact BC number.", "no"),
            lookup_tool("lookup_service_orders", "Look up service orders for a customer.", "customer_no"),
        ]

    def system_prompt(self) -> str:
        return ("Extract a Field Service dispatch with customerNo, description, priority, optional resourceNo, "
                "hours and spareParts. Use only read-only BC tools. Never invent technicians, items or stock.")

    def tool_handlers(self, bc: BCODataClient) -> dict:
        def scoped(reader, value):
            if not isinstance(value, str) or not value.strip() or len(value) > 20:
                raise ValueError("Service lookup requires one bounded identifier.")
            return reader(value.strip().upper())
        return {
            "lookup_customers": lambda no: scoped(bc.get_customers, no),
            "lookup_resources": lambda no: scoped(lambda key: [r for r in bc.get_resources() if r.get("no") == key], no),
            "lookup_items": lambda no: scoped(bc.get_items, no),
            "lookup_service_orders": lambda customer_no: scoped(
                lambda key: [r for r in bc.get_service_orders() if r.get("customerNo") == key], customer_no),
        }

    def process_job(self, job_payload: dict) -> dict:
        try:
            request = ServiceDispatch.model_validate(
                simplejson.loads(job_payload["inboundPayloadJson"], use_decimal=True))
        except (ValueError, ValidationError):
            return review("Supply a valid customer, dispatch description and service lines.", {"issue": "payload"})
        note = (job_payload.get("humanOverrideNote") or "").strip()
        with BCODataClient() as bc:
            return self.assess(request, bc, bool(note))

    def assess(self, request: ServiceDispatch, bc: BCODataClient, override: bool = False) -> dict:
        customers = bc.get_customers(request.customerNo)
        if len(customers) != 1 or blocked_customer(customers[0].get("blocked")):
            return review(f"Customer {request.customerNo} is missing or blocked.",
                          {"customerNo": request.customerNo, "customerBlocked": True})

        resources = [r for r in bc.get_resources() if not blocked_customer(r.get("blocked"))]
        requested = None
        if request.resourceNo:
            requested_rows = [r for r in bc.get_resources() if r.get("no") == request.resourceNo]
            if len(requested_rows) != 1 or blocked_customer(requested_rows[0].get("blocked")):
                return review(f"Technician {request.resourceNo} is missing or blocked.",
                              {"resourceNo": request.resourceNo})
            requested = requested_rows[0]
        elif resources:
            requested = sorted(resources, key=lambda row: row.get("no", ""))[0]
        if requested is None:
            return review("No unblocked technician resource is available.", {"issue": "resource"})

        lines = [{"lineType": "Resource", "no": requested["no"], "quantity": request.hours,
                  "unitPrice": Decimal(str(requested.get("unitPrice", 0)))}]
        shortages = []
        for spare in request.spareParts:
            rows = bc.get_items(spare.itemNo)
            if len(rows) != 1 or rows[0].get("blocked"):
                return review(f"Spare part {spare.itemNo} is missing or blocked.", {"itemNo": spare.itemNo})
            item = rows[0]
            inventory = Decimal(str(item.get("inventory", 0)))
            if inventory < spare.quantity:
                shortages.append({"itemNo": spare.itemNo, "requestedQty": spare.quantity,
                                  "availableQty": inventory, "shortfallQty": spare.quantity - inventory})
            lines.append({"lineType": "Item", "no": spare.itemNo, "quantity": spare.quantity,
                          "unitPrice": spare.unitPrice if spare.unitPrice is not None else Decimal(str(item.get("unitPrice", 0)))})
        analysis = {"customerNo": request.customerNo, "resourceNo": requested["no"],
                    "resourceAutoSelected": request.resourceNo is None, "hours": request.hours,
                    "sparePartShortfalls": shortages, "humanOverridePresent": override}
        if shortages and not override:
            return review("Spare-part stock is below the requested quantity; human intervention is required.", analysis)
        plan = {"customerNo": request.customerNo, "description": request.description,
                "priority": request.priority, "lines": lines}
        return review(f"Field dispatch for {request.customerNo} is ready for human review.", analysis, plan)
