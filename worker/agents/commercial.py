"""Shared wire contracts for exact BC decimal values and review decisions."""

from decimal import Decimal
from typing import Annotated

import simplejson
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

# BC item/customer numbers are Code[20]. Preserve the same identity when aggregating repeated lines.
BusinessCode = Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, min_length=1, max_length=20)]
Quantity = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=5)]
Price = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=5)]


class SalesRequestLine(BaseModel):
    """Quantities are in base units and unit prices in LCY. An omitted price uses BC's catalog."""
    model_config = ConfigDict(extra="forbid")
    itemNo: BusinessCode
    quantity: Quantity
    unitPrice: Price | None = None


class SalesRequest(BaseModel):
    """The same validated request enters through the convenience route or the job API."""
    model_config = ConfigDict(extra="forbid")
    customerNo: BusinessCode
    externalDocumentNo: str = Field(default="", max_length=35)
    lines: list[SalesRequestLine] = Field(min_length=1)


class SalesInquiry(BaseModel):
    """Free-text requests can use the model's read-only BC tools before the deterministic checks."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    requestText: str = Field(min_length=1)


def review(summary: str, analysis: dict, plan: dict | None = None) -> dict:
    """An intervention clears any older executable plan in the same ETag-protected BC write."""
    return {
        "status": "InterventionRequired" if plan is None else "PendingReview",
        "requiresComplianceGate": plan is None,
        "agentReasoning": summary[:2048],
        "agentAnalysisJson": simplejson.dumps(analysis, ensure_ascii=False),
        "executionPlanJson": "" if plan is None else simplejson.dumps(plan, ensure_ascii=False),
        "inputTokens": 0, "outputTokens": 0, "errorMessage": "",
    }


def lookup_tool(name: str, description: str, argument: str) -> dict:
    """Require a scoped lookup value so a model need not retrieve an entire company ledger."""
    return {"type": "function", "function": {"name": name, "description": description,
            "parameters": {"type": "object", "properties": {argument: {"type": "string", "minLength": 1}},
                           "required": [argument], "additionalProperties": False}}}


def blocked_customer(value: str | bool) -> bool:
    """BC can encode the blank Customer Blocked enum member as whitespace or its OData escape."""
    return value is not False and str(value).strip().lower() not in {"", "_x0020_"}
