"""Company-scoped OData transport for the BC280 service tier."""

import os
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID
from xml.etree import ElementTree

import requests
import pywintypes
from requests_negotiate_sspi import HttpNegotiateAuth


class BCError(Exception):
    """Preserve actionable HTTP status without leaking negotiated headers or job bodies."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class BCODataClient:
    """Own one SSPI session per request or background job, outside shared thread state."""

    def __init__(self):
        self.server = os.environ["BC_SERVER"].rstrip("/")
        self.company_name = os.environ["BC_COMPANY_NAME"]
        self._company_id = None
        self.session = requests.Session()
        # Windows negotiates against the BC service using the process access token.
        # Keep intranet authentication on the configured service and out of proxies.
        self.session.trust_env = False
        self.session.auth = HttpNegotiateAuth()
        self.session.headers.update({"Accept": "application/json"})

    def __enter__(self):
        """Keep negotiated connections alive across lookup, read and conditional write."""
        return self

    def __exit__(self, *_):
        """Release pooled connections when the operation or its background task ends."""
        self.session.close()

    def _request(self, method, url, *, metadata=False, exact_decimals=False, **kwargs):
        """Bound network waits and keep mutations single-attempt after ambiguous failures."""
        if urlsplit(url).netloc != urlsplit(self.server).netloc or not url.startswith(self.server + "/"):
            raise BCError(502, "BC returned a continuation outside the configured service.")
        try:
            response = self.session.request(method, url, timeout=(5, 25), allow_redirects=False, **kwargs)
        except pywintypes.error as exc:
            raise BCError(503, "Windows SSPI could not authenticate the worker account to BC280.") from exc
        except requests.RequestException as exc:
            raise BCError(503, "BC280 connection failed or timed out.") from exc
        if not 200 <= response.status_code < 300:
            # The BC error code is suitable for operators. The server message can contain customer data.
            try:
                code = response.json()["error"]["code"]
            except (ValueError, TypeError, KeyError):
                code = "OData request failed"
            status = response.status_code
            raise BCError(status if 400 <= status < 600 else 502, f"BC280 {method} returned {status} ({code}).")
        if metadata:
            try:
                return ElementTree.fromstring(response.content)
            except ElementTree.ParseError as exc:
                raise BCError(502, "BC280 returned invalid service metadata.") from exc
        if not response.content:
            return {}
        try:
            return response.json(parse_float=Decimal) if exact_decimals else response.json()
        except ValueError as exc:
            raise BCError(502, "BC280 returned an invalid JSON response.") from exc

    @property
    def company_id(self) -> str:
        """Resolve the exact BC company name lazily. Jobs use its GUID for OData routing."""
        if self._company_id is None:
            url = self.server + "/api/v2.0/companies"
            escaped_name = self.company_name.replace("'", "''")
            params = {"$filter": f"name eq '{escaped_name}'", "$select": "id,name"}
            while url:
                page = self._request("GET", url, params=params)
                for company in page["value"]:
                    if company["name"] == self.company_name:
                        self._company_id = str(UUID(company["id"]))
                        return self._company_id
                url, params = page.get("@odata.nextLink"), None
            raise BCError(404, f"Configured BC company '{self.company_name}' is unavailable.")
        return self._company_id

    @property
    def company_url(self) -> str:
        """Keep every commercial read in the same custom API and SSPI-resolved company as its job."""
        return f"{self.server}/api/greencom/autonomousErp/v1.0/companies({self.company_id})"

    @property
    def jobs_url(self) -> str:
        """Mirror the publisher/group/version and SystemId routing of API page 50500."""
        return f"{self.company_url}/agentJobs"

    def _rows(self, entity: str, params: dict[str, str]) -> list[dict[str, Any]]:
        """Follow BC's continuation links so a late-page item or child job is never silently omitted."""
        url = f"{self.company_url}/{entity}"
        rows = []
        while url:
            page = self._request("GET", url, params=params, exact_decimals=True)
            rows.extend(page["value"])
            url, params = page.get("@odata.nextLink"), {}
        return rows

    @staticmethod
    def _filter(field: str, value: str | None) -> dict[str, str]:
        """Keep lookup values inside an OData string literal, including document numbers with apostrophes."""
        if value is None:
            return {}
        escaped = value.replace("'", "''")
        return {"$filter": f"{field} eq '{escaped}'"}

    def get_customers(self, no: str | None = None) -> list[dict[str, Any]]:
        """Read customer identity, live balance and credit policy from page 50510."""
        return self._rows("customers", self._filter("no", no))

    def get_items(self, no: str | None = None) -> list[dict[str, Any]]:
        """Read base-unit stock, blocking status, planning parameters and unit cost from BC."""
        return self._rows("items", self._filter("no", no))

    def get_sales_orders(self, customer_no: str | None = None) -> list[dict[str, Any]]:
        """Fetch order headers, optionally limited to one sell-to customer."""
        return self._rows("salesOrders", self._filter("sellToCustomerNo", customer_no))

    def get_sales_lines(self, document_no: str | None = None) -> list[dict[str, Any]]:
        """Use the business order number as a filter while BC retains SystemId as its entity key."""
        return self._rows("salesLines", self._filter("documentNo", document_no))

    def get_vendors(self, no: str | None = None) -> list[dict[str, Any]]:
        """Resolve the supplier and current block status within the job's BC company."""
        return self._rows("vendors", self._filter("no", no))

    def get_purchase_orders(self, vendor_no: str | None = None) -> list[dict[str, Any]]:
        """Read company purchase orders, optionally limited to a single buy-from vendor."""
        return self._rows("purchaseOrders", self._filter("buyFromVendorNo", vendor_no))

    def get_purchase_lines(self, document_no: str | None = None) -> list[dict[str, Any]]:
        """Keep negotiated purchase costs as Decimal on every OData page."""
        return self._rows("purchaseLines", self._filter("documentNo", document_no))

    def get_procurement_jobs(self) -> list[dict[str, Any]]:
        """Include the open RFQ and comparison matrix for a procurement reviewer."""
        return self._rows("agentJobs", {**self._filter("module", "Procurement"), "$orderby": "entryNo desc"})

    def get_purchase_receipts(self, order_no: str | None = None) -> list[dict[str, Any]]:
        """Read posted receipt headers so invoice matching uses received goods, not open orders alone."""
        return self._rows("purchaseReceipts", self._filter("orderNo", order_no))

    def get_purchase_receipt_lines(self, order_no: str | None = None) -> list[dict[str, Any]]:
        """Read receipt quantities and unit costs with Decimal-preserving JSON parsing."""
        return self._rows("purchaseReceiptLines", self._filter("orderNo", order_no))

    def get_purchase_invoices(self, vendor_no: str | None = None) -> list[dict[str, Any]]:
        """Expose previously created unposted invoice headers for duplicate-review checks."""
        return self._rows("purchaseInvoices", self._filter("buyFromVendorNo", vendor_no))

    def get_customer_ledger_entries(self, customer_no: str | None = None, open_only: bool = False) -> list[dict[str, Any]]:
        """Return ledger entries oldest-first so Treasury can allocate payments FIFO."""
        params = {**self._filter("customerNo", customer_no), "$orderby": "postingDate asc,entryNo asc"}
        if open_only:
            params["$filter"] = ((params.get("$filter") + " and ") if params.get("$filter") else "") + "open eq true and remainingAmtLcy gt 0"
        return self._rows("customerLedgerEntries", params)

    def get_gen_journal_lines(self, batch_name: str | None = None) -> list[dict[str, Any]]:
        """Inspect staged receipt lines without posting them to the general ledger."""
        return self._rows("genJournalLines", self._filter("journalBatchName", batch_name))

    def get_resources(self) -> list[dict[str, Any]]:
        """Read field technicians and prices with Decimal-preserving pagination."""
        return self._rows("resources", {})

    def get_service_orders(self) -> list[dict[str, Any]]:
        """Read BC service orders for dispatch planning and the Command Center."""
        return self._rows("serviceOrders", {})

    def get_service_lines(self, document_no: str | None = None) -> list[dict[str, Any]]:
        """Read service lines, optionally scoped to one order number."""
        return self._rows("serviceLines", self._filter("documentNo", document_no))

    def get_gl_entries(self, top: int = 200) -> list[dict[str, Any]]:
        """Read a bounded recent G/L slice for CFO telemetry and audit summaries."""
        if not isinstance(top, int) or not 1 <= top <= 1000:
            raise ValueError("G/L entry limit must be between 1 and 1000.")
        return self._rows("glEntries", {"$top": str(top), "$orderby": "entryNo desc"})

    def get_chain_jobs(self) -> list[dict[str, Any]]:
        """Project operator fields for all jobs, ordered so each parent appears before its children."""
        return self._rows("agentJobs", {"$orderby": "entryNo asc", "$select": (
            "id,entryNo,rootCorrelationId,parentJobId,chainDepth,module,status,jobTitle,"
            "sourceReferenceNo,createdBcDocumentNo,requiresComplianceGate,agentReasoning,errorMessage,"
            "inputTokens,outputTokens,latencyMs"
        )})

    def _job_url(self, job_id):
        """Validate the single OData key before interpolating it into a resource path."""
        return f"{self.jobs_url}({UUID(str(job_id))})"

    def list_jobs(self, limit=50, skip=0):
        """Page newest jobs first using their immutable unique queue sequence."""
        return self._request("GET", self.jobs_url, params={
            "$top": limit, "$skip": skip, "$orderby": "entryNo desc",
        })

    def create(self, fields):
        """Insert the root in BC, where table events atomically schedule the first dispatch."""
        return self._request("POST", self.jobs_url, json=fields)

    def get(self, job_id):
        """Return the entity and its exact @odata.etag from the same read."""
        return self._request("GET", self._job_url(job_id))

    def patch(self, job_id, changes, *, etag=None):
        """Use the analysis read's ETag. Standalone edits fetch one if omitted.

        A 412 belongs to the caller. Retrying with a newer tag would overwrite the
        intervening operator decision, defeating optimistic concurrency in BC.
        """
        if etag is None:
            etag = self.get(job_id).get("@odata.etag")
        if not isinstance(etag, str) or not etag.strip() or etag.strip() == "*":
            raise BCError(502, "BC280 must supply a concrete entity ETag.")
        return self._request("PATCH", self._job_url(job_id), json=changes, headers={"If-Match": etag})

    def invoke(self, job_id, action, parameters=None):
        """Use BC's published action namespace and keep side-effecting calls single-attempt."""
        return self._request("POST", f"{self._job_url(job_id)}/{self._action_name(action)}", json=parameters or {})

    def _action_name(self, action):
        """Resolve the service's case-sensitive spelling for single calls and transactional batches."""
        if action not in {"ApproveAndExecuteJob", "SubmitInterventionReply", "SpawnChildJob"}:
            raise ValueError("Unknown BC job action.")
        # OData action identifiers are case-sensitive on the wire. Use the spelling
        # BC published before making the single mutating request.
        service = self.jobs_url.split("/companies(", 1)[0]
        schema = self._request("GET", service + "/$metadata", metadata=True,
                               headers={"Accept": "application/xml"})
        for operation in schema.iterfind(".//{*}Action[@IsBound='true']"):
            name = operation.get("Name", "")
            binding = operation.find("{*}Parameter")
            if (name.casefold() == action.casefold() and binding is not None
                    and binding.get("Type", "").rsplit(".", 1)[-1] == "agentJob"):
                return f"Microsoft.NAV.{name}"
        raise BCError(502, f"BC280 metadata does not expose the agentJob action {action}.")

    def resume_procurement(self, job: dict, inbound_json: str) -> None:
        """Patch the exact RFQ revision and requeue the same entity in one BC snapshot transaction."""
        etag = job.get("@odata.etag")
        if not isinstance(etag, str) or etag.strip() in {"", "*"}:
            raise BCError(502, "BC280 must supply a concrete RFQ ETag.")
        service, relative = self._job_url(job["id"]).split("/companies(", 1)
        row = "companies(" + relative
        action = self._action_name("SubmitInterventionReply")
        result = self._request("POST", service + "/$batch", headers={"Isolation": "snapshot"}, json={"requests": [
            {"id": "1", "method": "PATCH", "url": row, "headers": {"Content-Type": "application/json", "If-Match": etag},
             "body": {"inboundPayloadJson": inbound_json}},
            {"id": "2", "dependsOn": ["1"], "method": "POST", "url": f"{row}/{action}",
             "headers": {"Content-Type": "application/json"}, "body": {"reply": ""}},
        ]})
        replies = result.get("responses", [])
        for reply in replies:
            status = reply.get("status", 502)
            if not 200 <= status < 300:
                raise BCError(status, f"BC280 could not update and requeue the RFQ (HTTP {status}).")
        if {reply.get("id") for reply in replies} != {"1", "2"}:
            raise BCError(502, "BC280 returned an incomplete batch response. Check the job before retrying.")
