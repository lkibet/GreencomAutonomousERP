# Architecture and Domino Chaining Blueprint

## System topology

| Component | Location or port | Responsibility |
| --- | --- | --- |
| Executive portal | `portal/index.html`, served at `127.0.0.1:8040/` | Five-role workspace, KPI ribbon, evidence upload, chain visualizer, and maker-checker actions |
| Python supervisor | `worker/main.py` on `127.0.0.1:8040` | FastAPI routes, job webhook, agent dispatch, ETag writeback, and LLM tool router |
| BC OData v4 | `http://localhost:7048/BC280` | Company resolution and all published `greencom/autonomousErp/v1.0` reads/writes |
| AL development/publish service | `7049` | BC development endpoint used by the AL tooling in environments that expose it |
| BC Web Client | `8080` | Operator Command Center and normal BC review experience when configured on that port |
| Business Central extension | `al-extension/` | `Greencom Autonomous ERP Core`, version `1.4.0.0`, company-scoped SQL state and executors |

The worker uses `HttpNegotiateAuth()` for every BC session. The portal and worker remain loopback-only; BC is the authoritative source for documents, jobs, lineage, and audit history.

## Master control plane: table 50500

`table 50500 "GC Agent Job"` is per-company SQL state. Its enum fields are:

| Enum | Values in persisted order |
| --- | --- |
| `GC ERP Module` (`enum 50500`) | `Sales`, `Inventory`, `Procurement`, `Finance`, `Service`, `Executive` |
| `GC Agent Job Status` (`enum 50501`) | `Queued`, `Processing`, `InterventionRequired`, `PendingReview`, `Executed`, `Rejected`, `Failed` |

The table fields are:

| Field | Purpose |
| --- | --- |
| `Entry No.` | Auto-increment company-local queue sequence |
| `Root Correlation Id`, `Parent Job Id`, `Chain Depth` | Immutable ancestry; roots have depth 0 and descendants are capped at 5 |
| `Module`, `Status`, `Job Title`, `Source Reference No.` | Routing, state, operator context, and business reference |
| `Confidence Score`, `Requires Compliance Gate`, `Agent Reasoning`, `Human Override Note` | Review metadata and human decision context |
| `Inbound Payload JSON`, `Agent Analysis JSON`, `Execution Plan JSON` | UTF-8 BLOBs exposed through API text bridges |
| `Created BC Document No.` | Server-owned unposted document or plan reference |
| `Input Tokens`, `Output Tokens`, `Latency Ms`, `Error Message` | Model and worker telemetry |
| `Audit Trail JSON` | Server-owned immutable append-only revision snapshots |
| `Dispatch Attempt Id`, `Scheduled Task Id` | Stale-worker fencing and scheduler recovery |

`GCAgentCoreAPI.al` hydrates BLOBs with `CalcFields` and exposes text through `OnAfterGetRecord`; partial PATCH handling preserves omitted BLOBs. `OnModify` appends actor, timestamp, lineage, status, payload, analysis, plan, and telemetry to the audit BLOB. `OnDelete` rejects deletion.

## Asynchronous webhook and concurrency pipeline

1. A root or child insert enters status `Queued`. `codeunit 50501 "GC Job Event Subscribers"` handles `OnAfterInsertEvent` and creates a durable `TaskScheduler.CreateTask` for `codeunit 50502`.
2. The scheduler claims the row as `Processing`, assigns a fresh `Dispatch Attempt Id`, and modifies it under lock.
3. `codeunit 50502 "GC Core Webhook Dispatcher"` calls `Commit()` before any network call. It then posts the committed snapshot to `http://127.0.0.1:8040/webhook/erp-job` and requires HTTP 202.
4. FastAPI verifies the attempt GUID, status, lineage envelope, and current `@odata.etag`, then schedules `supervise` as a background task.
5. The registered module agent reads BC through bounded, read-only tools. `LLMRouter` may execute a bounded tool-calling loop, but deterministic Python validation owns gates and Decimal calculations.
6. The worker writes `PendingReview`, `InterventionRequired`, or `Failed` through `PATCH` with the exact webhook ETag and a concrete `If-Match` header. A stale write returns a conflict rather than overwriting an operator decision.
7. The portal or BC Command Center displays the analysis and execution plan. A reviewer invokes the `[ServiceEnabled]` `ApproveAndExecuteJob` bound action, or submits an intervention reply.
8. `codeunit 50500 "GC Job Execution Dispatcher"` locks the current row, checks `PendingReview`, and dispatches to the module executor. Document creation, job revision, and any child insert share the same BC transaction.

## Domino state machine

| State | Meaning |
| --- | --- |
| `Queued` | BC has committed a job and scheduler task |
| `Processing` | One attempt has claimed the job and is delivering its snapshot |
| `InterventionRequired` | A compliance or evidence gate blocks autonomous progression |
| `PendingReview` | A validated execution plan awaits human approval |
| `Executed` | The unposted document/plan and job revision committed successfully |
| `Failed` | Scheduler or analysis failure is recorded for operator recovery |

The Sales executor (`codeunit 50510`) creates the unposted Sales Order, marks its job executed, and, when posted on-hand stock is short, calls `CreateChildJob` for Inventory in the same transaction. The Inventory executor (`codeunit 50511`) validates the current item card, marks its plan executed, and creates the Procurement child in that same transaction. `GC Agent Job.OnInsert` resolves the child's root from its parent and rejects depth six.

Finance, Service, and Executive roots use the same queue and approval boundary. Finance creates unposted invoices or `GC-RECON` journal lines; Service creates an unposted Service Order with its required parent Service Item Line; Executive records an approved briefing reference (`EXEC-BRIEF-<Entry No.>`).

## Transaction safety boundary

All executors use `[CommitBehavior(CommitBehavior::Error)]`. They do not invoke posting codeunits `80`, `90`, or `12`. Approval creates staged, unposted BC documents or journals for a separate human-controlled posting decision.
