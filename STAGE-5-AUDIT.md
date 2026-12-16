# STAGE 5 FINAL AUDIT REPORT

Date: 2026-12-09  
Environment: Dynamics 365 Business Central 28.0 (`BC280`) / `Greencom Enterprise Ltd`  
Extension version: `1.4.0.1`

## 1. AL compilation

Command used:

```powershell
& "$env:USERPROFILE/.vscode/extensions/ms-dynamics-smb.al-18.1.2842859/bin/alc.exe" /project:al-extension /packagecachepath:al-extension/.alpackages '/out:Greencom Autonomous ERP Core.app' /warnaserror+
```

Result: **0 errors, 0 warnings**. Final package SHA-256: `009E67BC23C0F1CBBCFFE0857B22610FB71BC42409FE23F2AD10F46B9565226F`.

### AL object inventory (50500–50543)

| ID | Object |
| ---: | --- |
| 50500 | `GC Agent Job` table; `GC Agent Job API` page; `GC Job Execution Dispatcher` codeunit |
| 50501 | `GC Agent Job Status` enum; `Greencom AI Command Center` page; `GC Job Event Subscribers` codeunit |
| 50502 | `GC Core Webhook Dispatcher` codeunit |
| 50503 | `GC Core Webhook Error` codeunit |
| 50510 | `GC ERP Customer API` page; `GC Sales Stage Executor` codeunit |
| 50511 | `GC ERP Item API` page; `GC Inventory Stage Executor` codeunit |
| 50512 | `GC ERP Sales Order API` page |
| 50513 | `GC ERP Sales Line API` page |
| 50520 | `GC ERP Vendor API` page; `GC Procurement Stage Executor` codeunit |
| 50521 | `GC ERP Purchase Order API` page |
| 50522 | `GC ERP Purchase Line API` page |
| 50530 | Purchase receipt header/line API pages; `GC Finance Stage Executor` codeunit |
| 50531 | Purchase receipt line API page |
| 50532 | Purchase invoice API page |
| 50533 | Customer ledger API page |
| 50534 | General journal line API page |
| 50540 | Service order API page; `GC Service & Exec Executor` codeunit |
| 50541 | Service line API page |
| 50542 | Resource API page |
| 50543 | G/L entry API page |

Every new API page uses `ODataKeyFields = SystemId` so immutable GUID URLs remain stable even when display numbers or composite business keys change. The Service executor inserts the BC 28.0 parent `Service Item Line` at line 10000 before child `Service Line` records and validates `Type → No. → Quantity → Unit Price` in that order.

## 2. Python verification

Commands:

```powershell
$python = Join-Path (Get-Location) '.venv\Scripts\python.exe'
$files = Get-ChildItem worker,tests -Recurse -Filter *.py | ForEach-Object FullName
& $python -m py_compile $files
& $python -m pip check
& $python -m unittest discover -s tests -v
```

Result: **37 tests passed**, including Stage 2, Stage 3, Stage 4, and Stage 5. Python uses `Decimal` for service prices, financial KPIs, inventory valuation, token/latency aggregation, and cross-module telemetry.

## 3. Portal and seeder verification

- `GET /` serves `portal/index.html` with HTTP 200.
- `GET /api/enterprise/command-center` returns company identity, BC/LLM badges, KPI ribbon data, jobs, grouped/sorted chains, and live customer/item/vendor/resource/order/invoice/ledger/journal records.
- `worker/seed_greencom_enterprise.py --dry-run` completed without network access and generated five files in `sample_docs/`.
- Generated evidence: competitive Mfano PDF, Rift Valley +11.5% XLSX spike, valid eTIMS PDF, missing-eTIMS PDF, and M-Pesa CSV.

## 4. Five-minute executive demo runbook

1. Publish the extension from VS Code: open `al-extension/`, select the BC280 launch profile, press **F5**, and wait for the publish confirmation.
2. From the repository root, generate and seed demo data:

   ```powershell
   .\.venv\Scripts\python.exe -m worker.seed_greencom_enterprise
   ```

3. Start the loopback supervisor:

   ```powershell
   .\.venv\Scripts\python.exe -m worker.main
   ```

4. Open `http://127.0.0.1:8040` and confirm the `Greencom Enterprise Ltd`, `BC280 · SSPI sync`, and LLM badges.
5. In **Customer Portal**, click **Load Domino Demo Order**, then submit it. Approve the Sales review; the stock shortfall visibly creates the Inventory → Procurement chain.
6. In **Vendor Portal**, upload `sample_docs/Quote_RiftValley_PriceHike.xlsx` to show the >5% compliance gate. Submit `sample_docs/Invoice_Mfano_eTIMS_Valid.pdf` for Finance matching; use `Invoice_Missing_eTIMS.pdf` to demonstrate the tax gate.
7. In **Warehouse & Field Ops**, submit a Field Service ticket with a spare-part quantity above stock. Review the intervention, add a human note if leadership authorizes the exception, and approve the resulting unposted service order.
8. In **Finance & Treasury**, click **Load Sample M-Pesa Batch** and approve the FIFO reconciliation after checking the `GC-RECON` lines.
9. In **CFO Intelligence Console**, ask for receivables, PO commitments, inventory valuation and compliance alerts. The offline path returns a deterministic Decimal-backed brief; a configured API key enables the LLM answer path.

The maker-checker boundary remains active throughout: approvals create unposted documents or journals, while intervention replies are persisted in BC before a job is requeued.
