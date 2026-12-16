"""Evaluate a Sales shortfall against live BC stock and stage a Procurement handover."""

from decimal import Decimal

import simplejson
from pydantic import BaseModel, Field

from .base_agent import BaseModuleAgent
from .commercial import BusinessCode, Quantity, lookup_tool, review
from ..core.bc_client import BCODataClient


class ShortfallLine(BaseModel):
    """Sales records the unmet demand at approval time, in the item's base units."""
    itemNo: BusinessCode
    shortfallQty: Quantity


class InventoryRequest(BaseModel):
    """The originating BC order number travels unchanged through the rest of the chain."""
    triggerOrderNo: BusinessCode
    shortfallLines: list[ShortfallLine] = Field(min_length=1)


class InventoryModuleAgent(BaseModuleAgent):
    """Recompute stock policy and estimated KES cost from the current item card."""

    module_name = "Inventory"

    def get_tools(self) -> list:
        """The item lookup exposes the same inventory data available to the Sales agent."""
        return [lookup_tool("lookup_items", "Read an item's stock and replenishment parameters.", "no")]

    def system_prompt(self) -> str:
        """Keep the planning boundary explicit for future model-assisted explanations."""
        return "Explain BC item replenishment recommendations in KES. Vendor sourcing belongs to Procurement."

    def process_job(self, job_payload: dict) -> dict:
        """Preserve the sales shortfall and show the current stock and planning inputs to the reviewer."""
        request = InventoryRequest.model_validate(simplejson.loads(job_payload["inboundPayloadJson"], use_decimal=True))
        lines, blocked, seen = [], [], set()
        total = Decimal(0)
        with BCODataClient() as bc:
            for line in request.shortfallLines:
                if line.itemNo in seen:
                    return review(f"Duplicate shortfall for {line.itemNo}.", {"triggerOrderNo": request.triggerOrderNo})
                seen.add(line.itemNo)
                rows = bc.get_items(line.itemNo)
                if len(rows) != 1:
                    return review(f"Item {line.itemNo} could not be resolved.", {"itemNo": line.itemNo})
                item = rows[0]
                stock = Decimal(str(item["inventory"]))
                reorder = Decimal(str(item["reorderPoint"]))
                cost = Decimal(str(item["lastDirectCost"]))
                qty = max(line.shortfallQty, reorder + line.shortfallQty - stock)
                if item["blocked"]:
                    blocked.append(line.itemNo)
                total += qty * cost
                lines.append({"itemNo": line.itemNo, "shortfallQty": line.shortfallQty, "availableStock": stock,
                              "reorderPoint": reorder, "maximumInventory": item["maximumInventory"],
                              "recommendedOrderQty": qty, "estimatedUnitCost": cost, "estimatedCostKes": qty * cost})
        plan = {"triggerOrderNo": request.triggerOrderNo, "currency": "KES",
                "replenishmentLines": lines, "estimatedTotalCostKes": total}
        analysis = {**plan, "blockedItems": blocked}
        if blocked:
            return review("Resolve blocked item(s) before sourcing: " + ", ".join(blocked), analysis)
        return review(f"Review replenishment for {request.triggerOrderNo}, estimated at {total} KES. "
                      "Approval will enqueue Procurement.", analysis, plan)
