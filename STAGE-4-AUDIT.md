# Stage 4 audit report

Date: 2026-12-09  
Environment: BC280 / `Greencom Enterprise Ltd`  
Extension version: `1.3.0.0`

## Verification

- AL compile completed with warnings treated as errors: **0 errors, 0 warnings**.
- Python verification: **32 tests passed** (`tests/test_stage2.py`, `tests/test_stage3.py`, `tests/test_stage4.py`).
- Finance endpoints are mounted in the worker, but live BC publication is still pending. Until F5 publication, the new Finance API pages will remain unavailable from BC OData.

## Stage 4 inventory

| Object | ID | Purpose |
| --- | ---: | --- |
| `GC ERP Purch Rcpt Header API` | 50530 | Posted purchase receipt headers |
| `GC ERP Purch Rcpt Line API` | 50531 | Posted purchase receipt lines |
| `GC ERP Purchase Invoice API` | 50532 | Posted purchase invoices |
| `GC ERP Cust Ledger API` | 50533 | Customer ledger evidence |
| `GC ERP Gen Journal Line API` | 50534 | Journal-line evidence |
| `GC Finance Stage Executor` | 50530 | Unposted supplier invoice and cash-receipt staging |

The existing agent queue and Command Center flow remain the approval boundary. Finance jobs are not posted automatically.

## Implemented controls

- Supplier invoice extraction accepts PDF, JSON, CSV and XLSX evidence with a 10 MiB limit and SHA-256 metadata.
- Invoice matching requires an existing, unblocked vendor; the PO must belong to that vendor; every invoice item must exist on the PO; invoice quantity cannot exceed received quantity; unit cost must equal the PO cost; and the eTIMS CU value must pass the format gate.
- Treasury matching supports exact customer number, normalized Kenyan phone (`07…`, `01…`, `+254…`) and exact case-insensitive name matching. Open customer ledger entries are allocated oldest-first (FIFO).
- Unmatched customers and unapplied overpayments become intervention-required unless a human override note explicitly permits an on-account line.
- Purchase invoices and cash receipts are created as **unposted** documents only. No posting codeunit is called.
- Validation order is deterministic and follows Business Central field dependencies.

## Manual live acceptance

After publishing the `.app` to BC280, run:

```powershell
./scripts/Test-Stage4Finance.ps1 -VendorNo '<vendor>' -PurchaseOrderNo '<po>' -ItemNo '<item>' -CustomerNo '<customer>' -PaymentReference 'S4-TEST-001' -PaymentAmountKes 100
```

The script queues one invoice-match job and one Treasury job. Review the evidence and approve them from the Command Center; inspect the resulting unposted Purchase Invoice and `GC-RECON` journal before any separate posting decision.

## Build artifact

Final package SHA-256: `C501E91A28ABB96E99C6B2CAD959FEA1C067ACD8FB0198A164A64C11962C4679`

