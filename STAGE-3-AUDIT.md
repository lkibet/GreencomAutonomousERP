# Stage 3 audit report

**Greencom Autonomous ERP Core 1.2.0.0 · BC280 · Greencom Enterprise Ltd · 9 December 2026**

**The extension compiled with 0 errors and 0 warnings. All 26 tests passed.** Procurement can open an RFQ from an Inventory handover, compare supplier quotes and create an unposted Purchase Order on approval. The linked bid submission keeps the existing Procurement job, parent and root. Live PO creation awaits publication of version 1.2.0.0.

## Verification record

| Check | Result | Evidence |
| --- | --- | --- |
| AL package | Passed | Microsoft AL Compiler 18.1.43.24897 compiled nine source files against the BC 28 symbol cache with `/warnaserror+`. Exit code 0. The app ID and range 50500–50599 were retained. |
| Python and dependencies | Passed | All Python files under `worker` and `tests` compiled. The application imported as 1.2.0 with Procurement registered and both new routes present in OpenAPI. `pip check` reported no broken requirements. |
| Contract and document tests | 26 passed | 16 Stage 3 tests and 10 Stage 2 regression tests. PDF and XLSX tests used actual in-memory documents. Model responses and BC mutations were simulated. [Stage 3 tests](tests/test_stage3.py) |
| Variance gate | Passed | With a historical cost of 100 KES, 105.00000 passed, 105.00001 paused and 111.02 produced an 11.02% spike. A separate human reply allowed the lowest eligible supplier to proceed. Blocked suppliers and missing items remained ineligible. |
| PO execution | Verified in compiled source | The dispatcher locks PendingReview. The executor rechecks the vendor and items, validates the item number, quantity and quoted direct unit cost in order, inserts the lines and writes the PO number and Executed status in the same transaction. [Executor](al-extension/src/Modules/Procurement/GCProcurementExecutor.al) |
| Linked submission | Passed in contract tests | A depth-2 job received both JSON and uploaded evidence. The update preserved the original demand, existing competing quotes and all lineage IDs. The batch used the original ETag. A simulated HTTP 412 propagated to the caller. |
| Live BC connectivity | Verified with Windows SSPI | Greencom Enterprise Ltd resolved to `820aa3a4-98f3-f111-b779-b00cd14b7853`. The jobs API and its Procurement filter returned HTTP 200. A live snapshot batch with two dependent GET requests returned HTTP 200 for each. |
| Deployment | Pending | The Greencom custom `items`, `vendors`, `purchaseOrders` and `purchaseLines` collections returned HTTP 404. The live bid PATCH, requeue, approval and persisted PO checks require publication. |
| PowerShell runner | Verified with fixtures | Both standalone and linked runs checked the awarded price, issued PO number, zero received quantity and preserved lineage using simulated HTTP responses. [Acceptance script](scripts/Test-Stage3Procurement.ps1) |

The [compiled package](<Greencom Autonomous ERP Core.app>) has SHA-256 `79217D57AA1A459D2DA04ECEED9C86CF2C9A22DAA523F3C8605178EF2980931A`. The test client emitted its existing Starlette deprecation notice. The malformed-PDF rejection test also produced the expected parser diagnostic.

## New AL objects

| Type | ID | Exact name | File |
| --- | ---: | --- | --- |
| Page | 50520 | GC ERP Vendor API | [al-extension/src/Modules/Procurement/GCProcurementAPIs.al](al-extension/src/Modules/Procurement/GCProcurementAPIs.al) |
| Page | 50521 | GC ERP Purchase Order API | [al-extension/src/Modules/Procurement/GCProcurementAPIs.al](al-extension/src/Modules/Procurement/GCProcurementAPIs.al) |
| Page | 50522 | GC ERP Purchase Line API | [al-extension/src/Modules/Procurement/GCProcurementAPIs.al](al-extension/src/Modules/Procurement/GCProcurementAPIs.al) |
| Codeunit | 50520 | GC Procurement Stage Executor | [al-extension/src/Modules/Procurement/GCProcurementExecutor.al](al-extension/src/Modules/Procurement/GCProcurementExecutor.al) |

The three read-only API pages use `SystemId` for OData keys. Purchase headers and lines are restricted to orders. Their business numbers remain available for searching and cross-checking the issued PO.

### Modified core files and integration points

| File | Change |
| --- | --- |
| [GCAgentCoreEngine.al](al-extension/src/Core/GCAgentCoreEngine.al) | Routes Procurement approval to codeunit 50520 and allows older diagnostic Procurement plans to be reset for analysis. |
| [GCAgentCoreAPI.al](al-extension/src/Core/GCAgentCoreAPI.al) | Allows the inbound BLOB on a waiting Procurement job to be updated while preserving the persisted job fields. A supplier submission clears any previous human override. |
| [bc_client.py](worker/core/bc_client.py) | Adds paginated vendor, PO and PO-line lookups, Procurement job reads, and a conditional bid update with requeue. |
| [main.py](worker/main.py), [registry](worker/agents/__init__.py) and [routes](worker/procurement_routes.py) | Registers Procurement, exposes submit-bids and state endpoints, and accepts multipart or exact-decimal JSON. |
| [Procurement agent](worker/agents/procurement_agent.py) and [document readers](worker/core/bid_documents.py) | Evaluate structured bids and the Inventory handover, extract supplier evidence and build the comparison matrix. |
| [Manifest](al-extension/app.json), [dependencies](worker/requirements.txt) and [Stage 2 acceptance script](scripts/Test-Stage2Domino.ps1) | Updates the version and dependencies and lets the existing Sales-to-Inventory test recognize the new open-RFQ state. |

## Award and intervention rules

- **An Inventory handover with no quotes opens an RFQ.** The matrix and specification live in `agentAnalysisJson`. A reviewer can submit bids to the same job or select a known vendor with `preferredVendorNo=V001` in an intervention reply. The latter proposes an estimate-based order using the approved planning estimate or live last direct cost. The analysis identifies its pricing basis.
- **Only comparable offers compete.** Vendor and item status come from live BC. Item numbers and base-unit quantities must match the RFQ. For standalone quotes with no explicit demand, different baskets require clarification. Invalid offers remain visible with their reasons for exclusion.
- **Rank uses landed pre-VAT KES cost.** Merchandise subtotal is the sum of quantity × quoted unit cost. Optional fixed `freightKes` contributes to the landed comparison. Ties use shorter known lead time, then vendor number. Stage 3 writes the reviewed item rates to the PO. Freight remains a separately identified comparison amount in the plan and does not create a BC charge line. The implementation assumes Greencom's local currency is KES.
- **A spike in any eligible comparable bid pauses evaluation.** The comparison uses exact decimal multiplication. A historical cost of zero has no computable percentage and is recorded as such. The first flagged item is named in the operator prompt and every flagged item appears in the matrix. A human must acknowledge the variance via the intervention endpoint. Uploading a quote cannot supply that acknowledgment.
- **Bid replacement and requeue use one transaction.** The worker merges complete quotes by vendor, preserves the original Inventory payload and patches the exact job revision using `If-Match`. The same BC snapshot batch calls `SubmitInterventionReply` with an empty note. The audit and scheduled task belong to the existing job. The table continues to enforce immutable parent, root and depth. [BC transactional batch behavior](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/webservices/use-odata-batch)
- **Approval creates an unposted order.** BC validates the buy-from vendor, uses the supplied reference or the job source reference, and applies quoted base-unit cost after item and quantity validation. A changed block or unacknowledged winning price spike reopens the RFQ before allocating the order. The executor records the issued document number on the job.

## Supplier input formats

`POST /api/modules/procurement/submit-bids` accepts JSON or multipart. A new root returns HTTP 201. A successful linked submission returns HTTP 200 with the existing job and lineage IDs. Use `parentProcurementJobId` for the waiting **Procurement** job itself.

```json
{
  "referenceNo": "RFQ-017",
  "vendorBids": [{
    "vendorNo": "V001",
    "currency": "KES",
    "leadTimeDays": 3,
    "freightKes": "0",
    "lines": [{"itemNo": "I001", "quantity": "2", "quotedUnitCost": "100.12500"}]
  }]
}
```

For a standalone RFQ without quotes, supply `replenishmentLines` with `itemNo` and `recommendedOrderQty`. Add a `parentProcurementJobId` to the bid example when responding to an open RFQ. Each uploaded vendor bid replaces that vendor's prior complete quote. Other vendors' quotes are retained.

PDFs with selectable text and XLSX workbooks support the following named columns. Optional columns are `currency`, `leadTimeDays` and `freightKes`. For numeric Excel cells the parser reads the decimal value stored in the sheet XML. For formula prices it needs a saved numeric result.

| vendorNo | itemNo | quantity | quotedUnitCost | leadTimeDays |
| --- | --- | ---: | ---: | ---: |
| V001 | I001 | 2 | 100.12500 | 3 |

Named-column tables and embedded bid JSON are processed locally. Free-layout quotations send the **extracted text** to the configured LLM endpoint with scoped vendor, item and purchase-order lookup tools. This can send supplier information to the configured cloud provider. The worker checks extracted numeric figures against the source text and retains the filename, SHA-256 and extraction method with the bid. Scanned image-only PDFs need OCR before upload.

## Publish and verify on Greencom Enterprise Ltd

**1. Open the AL project.** In the new VS Code window select **Greencom Core - BC280** and press **F5** to publish version **1.2.0.0**. The package contains the earlier-stage objects too.

```powershell
Set-Location 'C:\Users\linzs\Projects\GreencomAutonomousERP'
code --new-window .\al-extension
```

**2. Start the updated worker.** Stop the previous worker in its own terminal with Ctrl+C if it owns port 8040. Use the existing BC280 task scheduler and outbound loopback configuration and verify **Allow HttpClient Requests** remains enabled. The acting BC account needs access to the new APIs and permission to create unposted Purchase Orders.

```powershell
Set-Location 'C:\Users\linzs\Projects\GreencomAutonomousERP'
& .\.venv\Scripts\python.exe -m pip install -r .\worker\requirements.txt
& .\.venv\Scripts\python.exe -m worker.main
```

**3. Run either acceptance path from a second terminal.** Each invocation creates a real unposted PO. Choose designated acceptance records. The script quotes 1% below the live last direct cost, verifies the staged plan, approves it, then checks the persisted header, direct unit costs, quantities, zero received quantities and job ancestry.

```powershell
Set-Location 'C:\Users\linzs\Projects\GreencomAutonomousERP'
$worker = 'http://127.0.0.1:8040'
Invoke-RestMethod "$worker/api/health"
$vendorNo = Read-Host 'Unblocked acceptance vendor number'
$itemNo = Read-Host 'Unblocked acceptance item with positive last direct cost'
& .\scripts\Test-Stage3Procurement.ps1 -VendorNo $vendorNo -ItemNo $itemNo -Quantity 2
```

For the **linked** path, use an unquoted Procurement child created by the [Stage 2 acceptance run](scripts/Test-Stage2Domino.ps1). The script verifies the Sales root and Inventory parent before submitting bids. For a pre-upgrade Procurement job still holding a diagnostic plan in PendingReview, use **Reset to Queued** in the Command Center and wait for the open RFQ.

```powershell
Set-Location 'C:\Users\linzs\Projects\GreencomAutonomousERP'
$vendorNo = Read-Host 'Unblocked acceptance vendor number'
$jobId = [guid](Read-Host 'Waiting depth-2 Procurement job SystemId')
& .\scripts\Test-Stage3Procurement.ps1 -VendorNo $vendorNo -ProcurementJobId $jobId
```

**4. Inspect the result.** The state endpoint includes the persisted comparison matrix, approval status and PO number for each Procurement job.

```powershell
$state = Invoke-RestMethod 'http://127.0.0.1:8040/api/modules/procurement/state'
$state.jobs | Select-Object id,status,createdBcDocumentNo,parentJobId,rootCorrelationId,chainDepth
```

To exercise multipart intake on a separate waiting acceptance RFQ, use PowerShell 7 with a real PDF or XLSX and the Procurement child ID. This submission resumes evaluation. Approvals remain separate.

```powershell
$jobId = Read-Host 'Waiting Procurement job SystemId'
$file = Get-Item -LiteralPath (Read-Host 'Full path to a supplier quotation')
Invoke-RestMethod 'http://127.0.0.1:8040/api/modules/procurement/submit-bids' -Method Post -Form @{
    parentProcurementJobId = $jobId
    files = $file
}
```

If a quote triggers the historical-cost gate, inspect the matrix in the state response. To record a reviewed exception, submit an operator note to the existing intervention action. The job is then re-evaluated before it can reach PendingReview.

```powershell
$jobId = Read-Host 'Procurement job with a reviewed price variance'
$note = Read-Host 'Reason for acknowledging the identified vendor, item and price increase'
Invoke-RestMethod "http://127.0.0.1:8040/api/jobs/$jobId/intervene" -Method Post -ContentType 'application/json' -Body (@{reply=$note} | ConvertTo-Json)
```

## Reproduce local checks

Run the build and test suite from the repository root.

```powershell
Set-Location 'C:\Users\linzs\Projects\GreencomAutonomousERP'
$compiler = Get-ChildItem "$env:USERPROFILE/.vscode/extensions/ms-dynamics-smb.al-*/bin/alc.exe" |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
& $compiler.FullName /project:al-extension /packagecachepath:al-extension/.alpackages '/out:Greencom Autonomous ERP Core.app' /warnaserror+
$sources = @(Get-ChildItem worker,tests -Recurse -File -Filter *.py | Select-Object -ExpandProperty FullName)
& .\.venv\Scripts\python.exe -m py_compile @sources
& .\.venv\Scripts\python.exe -c "import worker.main; print(worker.main.app.version)"
& .\.venv\Scripts\python.exe -m pip check
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
