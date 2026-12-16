# Security, Compliance, and Governance

## Authentication and transport

- BC calls originate from the worker's Windows identity through a fresh `requests.Session` configured with `HttpNegotiateAuth()`. No BC password is stored in the Python code.
- The FastAPI worker binds to `127.0.0.1:8040`. Trusted-host and browser-origin middleware reject unapproved hosts and cross-site browser calls.
- BC's AL webhook uses loopback HTTP to `http://127.0.0.1:8040/webhook/erp-job`; enable the BC per-company **Allow HttpClient Requests** setting for the extension/company that performs this call.
- On BC installations that enforce it, configure the anti-SSRF allowlist (`NavHttpClientAntiSSRFAllowedAddresses`) to permit only the worker loopback address and required internal service destinations. Do not broaden it to arbitrary Internet hosts.
- Company resolution is exact by name. OData URLs are scoped to the resolved company GUID, so one worker identity cannot accidentally read another company through a reused URL.

## Maker-checker and segregation of duties

Agents never post to the General Ledger and never bypass human approval. Analysis ends in `PendingReview`, `InterventionRequired`, or `Failed`; only the `[ServiceEnabled]` `ApproveAndExecuteJob` action can enter an executor, and all executors create unposted records.

| Gate | Enforcement |
| --- | --- |
| Sales credit and customer status | `SalesModuleAgent` and the Sales executor recheck blocked status and available LCY credit before creating an order. |
| Procurement variance | Supplier quotes above `5.0%` of `Item.Last Direct Cost` require intervention unless a human override is present. |
| Finance eTIMS and three-way match | The Finance agent requires a CU-format value, vendor ownership, PO item, received quantity, and exact PO unit cost before staging an invoice. |
| Treasury reconciliation | Payer matching uses customer number, normalized Kenyan phone, or exact name. Open ledger entries are allocated FIFO; unmatched payers and unapplied overpayments require intervention or a human on-account note. |
| Field Service | Customer and technician must be unblocked. Missing technicians are not invented; spare-part shortfalls pause the job unless a human note authorizes the exception. |

The extension does not invoke posting codeunits `80`, `90`, or `12`. Purchase Invoices, Purchase Orders, Sales Orders, Service Orders, and Gen. Journal Lines remain unposted until a separate operator decision.

## Concurrency, tamper resistance, and audit

- Worker writeback always uses the `@odata.etag` read from the webhook snapshot and a concrete `If-Match` header. A stale revision fails rather than overwriting a reviewer.
- `Dispatch Attempt Id` fences a late webhook or worker attempt after a requeue. The worker also tracks active attempts in memory to avoid duplicate concurrent processing.
- `Parent Job Id`, `Root Correlation Id`, and `Chain Depth` are server-owned. The table derives descendants from the parent and rejects chain depth above five.
- `Audit Trail JSON` is a server-owned UTF-8 BLOB appended by the table `OnModify` trigger. It records actor security ID, time, lineage, status, payload, analysis, plan, reasoning, override, and telemetry.
- OData `DELETE` is disabled on the job API and the table `OnDelete` trigger rejects deletion. Transactional document and ledger API pages are read-only; controlled master-data writes are limited to the seeder's customer, item, vendor, and resource pages, all of which also disable `DELETE`.

## Data sovereignty and air-gapped mode

`worker/core/llm_router.py` supports any OpenAI-compatible endpoint. For regulated SACCO, banking, or public-sector deployments, set `LLM_BASE_URL` in `worker/.env` to an on-premises Ollama or vLLM endpoint (for example `http://localhost:11434/v1`) and set a local model/API token. The BC and customer evidence then remain on-premises; the deterministic Python gates continue to operate without a cloud key.

The current `.env` contains a cloud endpoint configuration. Treat it as a secret-bearing local file and replace the exposed key if it has ever been shared outside the Windows host.

## Operational security and recovery

- Keep `worker/.env` out of Git and restrict it to the worker service identity. Never paste API keys, SSPI credentials, or customer payloads into tickets.
- Operators must use their own BC account for approvals and intervention replies. Shared accounts weaken the actor recorded in the audit trail.
- Review `Requires Compliance Gate`, `Agent Reasoning`, `Agent Analysis JSON`, and the full audit history before overriding tax, credit, stock, or price controls.
- If a scheduler or worker is stranded in `Processing` or `Failed`, use the BC Command Center's **Reset to Queued** recovery path after confirming no active scheduler task remains. The next attempt receives a new GUID and must pass the ETag check again.
