# Greencom Autonomous ERP Suite

This file is the engineering contract for AI coding agents working in this repository. Read it before changing AL, Python, portal, scripts, or tests.

## Repository boundaries

| Path | Responsibility |
| --- | --- |
| `al-extension/` | Business Central AL project root. `app.json` and `.alpackages/` live here; compile this directory, not the repository root. |
| `worker/` | FastAPI supervisor, module agents, OData client, document extractors, and the enterprise seeder. |
| `portal/` | Zero-build browser portal. `portal/index.html` is served by the worker at `/`. |
| `scripts/` | PowerShell acceptance scripts for the Stage 2, Stage 3, and Stage 4 workflows. |
| `tests/` | Python `unittest` contracts and regression coverage. |
| `sample_docs/` | Seeder-generated supplier quotes, tax invoices, and payment statements. |

The active BC company is configured in `worker/.env` as `Greencom Enterprise Ltd`. The worker listens on `127.0.0.1:8040`; BC OData is `http://localhost:7048/BC280`.

## AL object registry

The extension keeps the existing app ID and allocates only within `50500..50599`.

| Range | Allocation |
| --- | --- |
| `50500..50509` | Core: table `50500`, enums `50500..50501`, pages `50500..50501`, codeunits `50500..50503` |
| `50510..50519` | Sales and Inventory: pages `50510..50513`, codeunits `50510..50511` |
| `50520..50529` | Procurement: pages `50520..50522`, codeunit `50520` |
| `50530..50539` | Finance and Treasury: pages `50530..50534`, codeunit `50530` |
| `50540..50549` | Service and Executive: pages `50540..50543`, codeunit `50540` |
| `50550..50599` | Reserved for future modules; do not allocate without updating this registry. |

## Business Central invariants

- Every API page uses `ODataKeyFields = SystemId`. Human document numbers remain business fields; immutable GUIDs are the stable OData keys.
- `GC Agent Job` lineage is server-owned. `Parent Job Id`, `Root Correlation Id`, and `Chain Depth` are immutable after insert, and `Chain Depth` is bounded from `0` through `5`.
- The job event subscriber uses `TaskScheduler.CreateTask`. The webhook dispatcher claims `Processing`, calls `Commit()`, and only then performs `HttpClient.Post`; this releases SQL locks and prevents worker visibility and `404` races.
- Validation order is part of the BC contract:
  - Sales Line: `No.` -> `Quantity` -> `Unit Price`.
  - Purchase Line: `No.` -> `Quantity` -> `Direct Unit Cost`.
  - Gen. Journal Line: `Account Type` -> `Account No.` -> `Document Type` -> `Amount` -> `Applies-to Doc. Type` -> `Applies-to Doc. No.`.
  - Service: insert `Service Item Line` at line `10000` before `Service Line` with `Service Item Line No. = 10000`; validate `No.` -> `Quantity` -> `Unit Price` after the line `Type`.
- Executors create unposted Sales Orders, Purchase Orders, Purchase Invoices, Gen. Journal Lines, and Service Orders. They never autonomously invoke posting codeunits `80`, `90`, or `12`.

## Python invariants

- Use `Decimal` for currency, quantities, credit limits, variance percentages, service billing, inventory valuation, and telemetry arithmetic. Never convert financial values through binary `float`.
- Read the current `@odata.etag` and send a concrete `If-Match` value for every PATCH. Never use `*` for worker state updates.
- Create a fresh `BCODataClient` session per request or job. Its `HttpNegotiateAuth()` session is the Windows SSPI boundary for BC280.
- Keep agent tools read-only. The only normal master-data write path is the explicit enterprise seeder through the controlled customer, item, vendor, and resource APIs; human approval remains the only path to executor codeunits.

## Required verification

Run from the repository root in PowerShell:

```powershell
& "$env:USERPROFILE/.vscode/extensions/ms-dynamics-smb.al-18.1.2842859/bin/alc.exe" /project:al-extension /packagecachepath:al-extension/.alpackages '/out:Greencom Autonomous ERP Core.app' /warnaserror+

$python = Join-Path (Get-Location) '.venv\Scripts\python.exe'
$files = Get-ChildItem worker,tests -Recurse -Filter *.py | ForEach-Object FullName
& $python -m py_compile $files
& $python -m pip check
& $python -m unittest discover -s tests -v
```

Do not commit secrets from `worker/.env`. Keep Markdown documentation synchronized with actual object IDs, routes, fields, and commands.
