# API Reference

## Business Central OData v4

The custom API base is:

```text
http://localhost:7048/BC280/api/greencom/autonomousErp/v1.0/companies({companyId})
```

All published pages use `ODataKeyFields = SystemId`. The entity-set names and principal fields are:

| Page ID | Entity set | Source | Principal properties |
| ---: | --- | --- | --- |
| 50500 | `agentJobs` | `GC Agent Job` | `id`, `entryNo`, `rootCorrelationId`, `parentJobId`, `chainDepth`, `module`, `status`, `jobTitle`, `sourceReferenceNo`, `requiresComplianceGate`, `agentReasoning`, JSON bridges, `createdBcDocumentNo`, telemetry, `auditTrailJson`, `dispatchAttemptId`, `scheduledTaskId` |
| 50510 | `customers` | `Customer` | `id`, `no`, `name`, `address`, `city`, `phoneNo`, `email`, `creditLimitLcy`, `balanceLcy`, `blocked`, `paymentTermsCode` |
| 50511 | `items` | `Item` | `id`, `no`, `description`, `baseUnitOfMeasure`, `unitPrice`, `lastDirectCost`, `inventory`, `reorderPoint`, `maximumInventory`, `blocked` |
| 50512 | `salesOrders` | `Sales Header` orders | `id`, `no`, `sellToCustomerNo`, `sellToCustomerName`, `orderDate`, `status`, `amountIncludingVat`, `externalDocumentNo` |
| 50513 | `salesLines` | `Sales Line` orders | `id`, `documentNo`, `lineNo`, `type`, `no`, `description`, `quantity`, `unitPrice`, `lineAmount` |
| 50520 | `vendors` | `Vendor` | `id`, `no`, `name`, `address`, `city`, `phoneNo`, `email`, `vatRegistrationNo`, `paymentTermsCode`, `balanceLcy`, `blocked` |
| 50521 | `purchaseOrders` | `Purchase Header` orders | `id`, `no`, `buyFromVendorNo`, `buyFromVendorName`, `orderDate`, `status`, `amountIncludingVat`, `yourReference` |
| 50522 | `purchaseLines` | `Purchase Line` orders | `id`, `documentNo`, `lineNo`, `type`, `no`, `description`, `quantity`, `quantityReceived`, `directUnitCost`, `lineAmount` |
| 50530 | `purchaseReceipts` | `Purch. Rcpt. Header` | `id`, `no`, `buyFromVendorNo`, `buyFromVendorName`, `orderNo`, `postingDate`, `vendorShipmentNo` |
| 50531 | `purchaseReceiptLines` | `Purch. Rcpt. Line` | `id`, `documentNo`, `lineNo`, `orderNo`, `orderLineNo`, `type`, `no`, `description`, `quantity`, `unitCostLcy` |
| 50532 | `purchaseInvoices` | `Purchase Header` invoices | `id`, `no`, `buyFromVendorNo`, `buyFromVendorName`, `vendorInvoiceNo`, `postingDate`, `status`, `amountIncludingVat`, `yourReference` |
| 50533 | `customerLedgerEntries` | `Cust. Ledger Entry` | `id`, `entryNo`, `customerNo`, `customerName`, `postingDate`, `documentType`, `documentNo`, `description`, `amountLcy`, `remainingAmtLcy`, `open` |
| 50534 | `genJournalLines` | `Gen. Journal Line` | `id`, `journalTemplateName`, `journalBatchName`, `lineNo`, `postingDate`, `documentType`, `accountType`, `accountNo`, `description`, `amount`, `appliesToDocType`, `appliesToDocNo`, `externalDocumentNo` |
| 50540 | `serviceOrders` | `Service Header` orders | `id`, `no`, `customerNo`, `name`, `description`, `orderDate`, `status`, `priority` |
| 50541 | `serviceLines` | `Service Line` orders | `id`, `documentNo`, `lineNo`, `type`, `no`, `description`, `quantity`, `unitPrice`, `lineAmount` |
| 50542 | `resources` | `Resource` | `id`, `no`, `name`, `baseUnitOfMeasure`, `unitCost`, `unitPrice`, `blocked` |
| 50543 | `glEntries` | `G/L Entry` | `id`, `entryNo`, `glAccountNo`, `glAccountName`, `postingDate`, `documentType`, `documentNo`, `description`, `amount` |

The master-data pages `customers`, `items`, `vendors`, and `resources` accept controlled inserts/updates for the idempotent enterprise seeder; their `DELETE` operations remain disabled. Transactional document and ledger pages reject inserts, updates, and deletes. BC continuation links must be followed; the Python client does so in `_rows`.

## Bound job actions

Actions are published on `agentJobs` and are resolved by metadata before the Python client calls them. The wire namespace is `Microsoft.NAV.<ActionName>`.

### ApproveAndExecuteJob

```http
POST {base}/agentJobs({jobSystemId})/Microsoft.NAV.ApproveAndExecuteJob
Content-Type: application/json

{}
```

The job must be `PendingReview`. BC locks the current revision, dispatches the module executor, and returns the affected job entity. The executor commits an unposted document or journal and changes status to `Executed`, or returns an intervention/error according to the module gate.

### SubmitInterventionReply

```http
POST {base}/agentJobs({jobSystemId})/Microsoft.NAV.SubmitInterventionReply
Content-Type: application/json

{"reply":"Human explanation or override note"}
```

The job must be `InterventionRequired`. BC stores the note, checks that the previous scheduler task is inactive, changes status to `Queued`, clears the attempt/task bookkeeping, and schedules a new attempt. Procurement may submit an empty reply when replacing RFQ evidence; other modules require a non-empty note.

### SpawnChildJob

```http
POST {base}/agentJobs({jobSystemId})/Microsoft.NAV.SpawnChildJob
Content-Type: application/json

{
  "downstreamModule": "Inventory",
  "jobTitle": "Auto-Replenishment for Sales Order S-1001",
  "inboundPayloadJson": "{\"triggerOrderNo\":\"S-1001\",\"shortfallLines\":[] }"
}
```

The parent must be an executed job. BC validates the module name, derives `Parent Job Id`, `Root Correlation Id`, and `Chain Depth`, rejects depth six, inserts the child as `Queued`, and returns the child entity.

## Python worker REST API

Base URL: `http://127.0.0.1:8040`.

| Method and path | Payload/query | Response |
| --- | --- | --- |
| `GET /` | None | `portal/index.html`, HTTP 200 |
| `GET /api/health` | None | `{companyName, companyId, bcConnected, llmMode}` or HTTP 503 with `detail` |
| `GET /api/jobs?limit=50&skip=0` | `limit` 1–250, `skip` >= 0 | BC `agentJobs` page ordered by newest entry |
| `POST /api/jobs` | `{module, jobTitle, sourceReferenceNo?, inboundPayloadJson?, requiresComplianceGate?}` | Created BC job, HTTP 201 |
| `POST /api/jobs/{job_id}/approve` | UUID path, no body | BC bound-action response |
| `POST /api/jobs/{job_id}/intervene` | `{"reply":"..."}`, 1–1024 chars | BC bound-action response |
| `POST /api/modules/sales/request` | Sales object `{customerNo, externalDocumentNo?, lines:[{itemNo,quantity,unitPrice?}]}` or `{requestText}` | Queued Sales root, HTTP 201 |
| `GET /api/modules/sales-inventory/state` | None | Customers, items, sales orders/lines, and `jobChains` |
| `POST /api/modules/procurement/submit-bids` | JSON bid submission or multipart `files`, `bidsJson`, references, and optional `parentProcurementJobId` | Queued RFQ or requeued linked RFQ |
| `GET /api/modules/procurement/state` | None | Vendors, purchase orders/lines, Procurement jobs |
| `POST /api/modules/finance/submit-invoice` | JSON `Invoice3WayMatch` or multipart `file` with `.pdf`/`.json` | Queued Finance invoice job, HTTP 201 |
| `POST /api/modules/finance/reconcile-payments` | JSON `TreasuryRecon` or multipart `file` with `.csv`/`.xlsx`/`.json` | Queued Treasury job, HTTP 201 |
| `GET /api/modules/finance/state` | None | Receipts, invoices, ledger entries, journal lines, Finance jobs |
| `POST /api/modules/service/dispatch` | `{customerNo,description,priority?,resourceNo?,hours?,spareParts:[{itemNo,quantity,unitPrice?}]}` | Queued Service job, HTTP 201 |
| `POST /api/modules/executive/ask` | `{"question":"..."}` | Queued Executive CFO job, HTTP 201 |
| `GET /api/enterprise/command-center` | None | Company identity, BC/LLM badges, KPI cards, jobs, grouped sorted chains, and live customer/item/vendor/resource/order/invoice/ledger/journal records |
| `POST /webhook/erp-job` | BC envelope: `jobSystemId`, `entryNo`, lineage, module, title, inbound JSON, override note, and `dispatchAttemptId` | `{accepted:true, jobSystemId}` or an already-superseded acknowledgement, HTTP 202 |

All decimal-bearing JSON paths are parsed with `simplejson` and `Decimal` where the route or agent needs exact financial arithmetic. The worker maps `BCError` to a safe HTTP status without returning negotiated headers or customer payloads.
