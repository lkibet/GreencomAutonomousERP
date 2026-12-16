# Stage 2 audit report

This report records version 1.1.0.0. The current workspace package and its checksum are documented in the [Stage 3 audit](STAGE-3-AUDIT.md).

**Greencom Autonomous ERP Core 1.1.0.0 · BC280 · Greencom Enterprise Ltd · 9 December 2026**

**Build passed. All 10 contract tests passed.** The published Stage 1 job endpoint was reachable with Windows SSPI. The four Stage 2 endpoints returned HTTP 404 on the same company. The first live Sales order and its Inventory and Procurement descendants still need post-publication acceptance.

## Verification record

| Check | Result | Evidence |
| --- | --- | --- |
| AL compilation | 0 errors, 0 warnings | Microsoft AL Compiler 18.1.43.24897 compiled seven AL source files against the existing BC 28 symbol cache with `/warnaserror+`. Exit code 0. |
| Python syntax, import and dependencies | Passed | Project Python compiled all eight worker files and the test file. `worker.main` imported, both agent registrations and both new HTTP paths were present, and `pip check` found no broken requirements. |
| Agent and transport contracts | 10 passed | Tests cover insufficient credit and override, zero and exact-boundary credit limits, missing and blocked customers, negotiated and zero prices, aggregate demand, blocked stock, both branches of the replenishment formula, KES cost, scoped model tools, token counts, ETag writeback, intake precision, state grouping and paginated lookup filters. [Contract tests](tests/test_stage2.py) |
| Lineage | Verified in the compiled implementation | Source checks traced the two executor calls through the shared insert trigger, the executed-parent requirement, depth limit, scheduler event and commit-before-POST sequence. |
| Acceptance script | Passed with simulated HTTP responses | PowerShell parsed the script and exercised its request, polling, order-price comparison, two approvals and both parent-link assertions using a local fixture. |
| Live deployment probe | Publication pending | Authenticated read-only GET resolved Greencom Enterprise Ltd to `820aa3a4-98f3-f111-b779-b00cd14b7853`. `agentJobs` was available. `customers`, `items`, `salesOrders` and `salesLines` each returned `404 BadRequest_NotFound` under the Greencom custom API. |

The repeat verification on 9 December reproduced the clean AL build and all 10 passing tests. The authenticated probe again returned HTTP 200 for `agentJobs` and HTTP 404 for the four new collections.

The [rebuilt package](<Greencom Autonomous ERP Core.app>) has SHA-256 `A5F01110360391E84E94DBC4CF589618757CF1EFFAFF605AA47AF104A7C8E06F`. The package keeps the Stage 1 app ID. Starlette emitted a deprecation notice about its HTTP test adapter during the passing Python tests.

## New AL objects

| Type | ID | Exact name | File |
| --- | ---: | --- | --- |
| Page | 50510 | GC ERP Customer API | [al-extension/src/Modules/SalesInventory/GCSalesInventoryAPIs.al](al-extension/src/Modules/SalesInventory/GCSalesInventoryAPIs.al) |
| Page | 50511 | GC ERP Item API | [al-extension/src/Modules/SalesInventory/GCSalesInventoryAPIs.al](al-extension/src/Modules/SalesInventory/GCSalesInventoryAPIs.al) |
| Page | 50512 | GC ERP Sales Order API | [al-extension/src/Modules/SalesInventory/GCSalesInventoryAPIs.al](al-extension/src/Modules/SalesInventory/GCSalesInventoryAPIs.al) |
| Page | 50513 | GC ERP Sales Line API | [al-extension/src/Modules/SalesInventory/GCSalesInventoryAPIs.al](al-extension/src/Modules/SalesInventory/GCSalesInventoryAPIs.al) |
| Codeunit | 50510 | GC Sales Stage Executor | [al-extension/src/Modules/SalesInventory/GCSalesInventoryExecutors.al](al-extension/src/Modules/SalesInventory/GCSalesInventoryExecutors.al) |
| Codeunit | 50511 | GC Inventory Stage Executor | [al-extension/src/Modules/SalesInventory/GCSalesInventoryExecutors.al](al-extension/src/Modules/SalesInventory/GCSalesInventoryExecutors.al) |

All four APIs use `ODataKeyFields = SystemId`. Their read-only projections support company-scoped lookups. The Sales pages filter to orders and the API exposes native document and line numbers for business searches.

### Modified core files

| File | Change |
| --- | --- |
| [GCAgentJobTable.al](al-extension/src/Core/GCAgentJobTable.al) | Public `CreateChildJob` assigns the immediate parent and invokes the existing table lineage and insert triggers. |
| [GCAgentCoreAPI.al](al-extension/src/Core/GCAgentCoreAPI.al) | The existing bound action delegates to the shared helper and returns the new entity key. |
| [GCAgentCoreEngine.al](al-extension/src/Core/GCAgentCoreEngine.al) | Dispatches locked Sales and Inventory approvals to their executors. An old Stage 1 diagnostic plan can be reset for Stage 2 analysis before approval. |
| [bc_client.py](worker/core/bc_client.py) | Adds typed master-data, order, line and job-chain reads with decimal preservation, escaped OData filters and server-driven paging. |
| [llm_router.py](worker/core/llm_router.py) | Serializes BC decimal tool results without converting negotiated values to binary floats. |
| [main.py](worker/main.py) and [agent registry](worker/agents/__init__.py) | Register Sales and Inventory. Add structured or free-text Sales intake and a live company state endpoint. Executive retains the diagnostic handler. |

## What the approvals do

| Job | Parent Job Id | Root Correlation Id | Depth | Approval result |
| --- | --- | --- | ---: | --- |
| Sales root | Empty GUID | Sales SystemId | 0 | Creates an unposted BC Sales Order. A live item shortage creates one Inventory child containing all shortfalls. |
| Inventory child | Sales SystemId | Sales SystemId | 1 | Issues `INV-PLAN-<entryNo>` and creates the Procurement child with its order number, replenishment lines and estimated cost. |
| Procurement child | Inventory SystemId | Sales SystemId | 2 | Available to the Stage 3 agent. During Stage 2 the fallback may move it from Queued to PendingReview. |

The dispatcher locks the job and requires PendingReview. In the same transaction, each executor writes Executed before inserting the child. The child reads the persisted parent and computes its own depth. An insertion or scheduling error rolls back the approval. Codeunit 50501 schedules the child and 50502 commits its Processing claim before it calls the worker. Repeated approvals encounter the state guard.

Sales validates the item number, selects the base unit if needed, validates quantity and finally validates the negotiated unit price. BC can apply quantity-based pricing during validation, so the final price assignment matters. The executor sums repeated lines per item when comparing ordered quantity with the live Inventory FlowField. Sufficient stock ends the chain at Sales. [Sales and Inventory executors](al-extension/src/Modules/SalesInventory/GCSalesInventoryExecutors.al) · [Microsoft Sales Line reference](https://learn.microsoft.com/en-us/dynamics365/business-central/application/base-application/table/microsoft.sales.document.sales-line)

The worker compares the sum of quantity × unit price with credit limit less balance. A zero limit disables the amount gate. A blocked customer or positive credit shortfall pauses the job until a human reply. Missing customers and blocked items require a master-data correction. An override allows review, and native BC customer and item restrictions still apply during execution. The credit calculation uses requested line values in LCY before any BC document tax or discount calculation. [Sales agent](worker/agents/sales_agent.py)

Inventory reads the current on-hand quantity, reorder point, maximum inventory, blocking status and last direct cost. For each shortfall the recommended quantity is `max(shortfallQty, reorderPoint + shortfallQty - availableStock)`. The report includes the maximum for reviewer context. Cost uses the approved quantity times last direct cost, treating Greencom's LCY as KES. A blocked item pauses the handover until it is unblocked. [Inventory agent](worker/agents/inventory_agent.py)

## Publish and run the live acceptance test

The following commands use the existing project virtual environment. Use a designated acceptance customer and item. The script creates a real unposted sales order and retained audit records. It approves Sales and Inventory only.

**1. Open the AL project in VS Code.**

```powershell
Set-Location 'C:\Users\linzs\Projects\GreencomAutonomousERP'
code --new-window .\al-extension
```

In that window, press **F5** with **Greencom Core - BC280** selected to publish version **1.1.0.0**. Verify **Allow HttpClient Requests** remains enabled for the extension, the service tier can reach `127.0.0.1:8040`, and the Windows accounts have the permissions needed for the APIs, Sales Order creation and scheduled jobs.

**2. Start the updated worker from the repository root.** If Stage 1 is still running in its terminal, stop that process with **Ctrl+C** first so Stage 2 owns port 8040.

```powershell
Set-Location 'C:\Users\linzs\Projects\GreencomAutonomousERP'
& .\.venv\Scripts\python.exe -m pip install -r .\worker\requirements.txt
& .\.venv\Scripts\python.exe -m worker.main
```

**3. Run acceptance from another PowerShell terminal.** Supply an existing unblocked customer with enough credit and a suitable unblocked inventory item. The script orders one base unit above current nonnegative stock and applies your selected LCY unit price. Structured requests exercise the full workflow without calling a model.

```powershell
Set-Location 'C:\Users\linzs\Projects\GreencomAutonomousERP'
$customerNo = Read-Host 'Acceptance customer number in Greencom Enterprise Ltd'
$itemNo = Read-Host 'Acceptance inventory item number'
$portalPrice = [decimal](Read-Host 'Negotiated LCY unit price for this acceptance order')
& .\scripts\Test-Stage2Domino.ps1 -CustomerNo $customerNo -ItemNo $itemNo -UnitPrice $portalPrice
```

The script prints the root ID as soon as BC creates it. It checks the actual order number, external reference, quantity, price, Inventory plan number, both parent GUIDs, shared root, depths and Procurement handover. On intervention or failure it reports the BC reason. Use the printed root to inspect an interrupted run before submitting a new order. [PowerShell acceptance script](scripts/Test-Stage2Domino.ps1)

To inspect the same chain through the worker, run this in the second terminal. The state endpoint returns `customers`, `items`, `salesOrders`, `salesLines` and `jobChains`.

```powershell
$rootId = Read-Host 'Sales acceptance root printed by the script'
$state = Invoke-RestMethod 'http://127.0.0.1:8040/api/modules/sales-inventory/state'
$state.jobChains.PSObject.Properties[$rootId].Value |
    Format-Table module, status, chainDepth, parentJobId, createdBcDocumentNo
```

## Reproduce the build and worker tests

```powershell
Set-Location 'C:\Users\linzs\Projects\GreencomAutonomousERP'
$compiler = Get-ChildItem "$env:USERPROFILE/.vscode/extensions/ms-dynamics-smb.al-*/bin/alc.exe" |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
& $compiler.FullName /project:al-extension /packagecachepath:al-extension/.alpackages '/out:Greencom Autonomous ERP Core.app' /warnaserror+
$pythonSources = @(Get-ChildItem worker,tests -Recurse -File -Filter *.py | Select-Object -ExpandProperty FullName)
& .\.venv\Scripts\python.exe -m py_compile @pythonSources
& .\.venv\Scripts\python.exe -c "import worker.main; print(worker.main.app.title, worker.main.app.version)"
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
& .\.venv\Scripts\python.exe -m pip check
```
