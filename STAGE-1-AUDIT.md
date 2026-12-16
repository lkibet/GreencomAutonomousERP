# Stage 1 audit report

This is the historical verification of version 1.0.0.0. The workspace package now contains the [Stage 2 build and audit](STAGE-2-AUDIT.md).

**9 December 2026 · BC280 · Greencom Autonomous ERP Core 1.0.0.0**

The extension compiled with **0 errors and 0 warnings**. All five worker source files passed syntax and import checks. Live Windows authentication resolved **Greencom Enterprise Ltd**. The custom `agentJobs` endpoint returned HTTP 404 during the read-only deployment check. Publication and live queue acceptance are pending.

## Verification record

| Check | Result | Evidence |
| --- | --- | --- |
| AL package | Passed | Microsoft AL Compiler 18.1.43.24897, runtime 17.0, OnPrem. Final compile used `/warnaserror+` and exited 0. |
| Symbols | Passed | Microsoft application, base, system application and business foundation 28.0.46665.49032, and platform system symbols 28.0.48982.0. |
| Python source and dependencies | Passed | Project-local Windows Python 3.11.9 ran `-m py_compile` across all five files. Importing `worker.main` succeeded with SSPI loaded. `pip check` found no broken requirements. |
| Worker contract | Passed with test doubles | Exercised all six HTTP operations, input rejection, Unicode diagnostic echo, agent registration, superseded attempts, original-revision writeback and browser-origin checks. |
| OData concurrency and actions | Passed with simulated OData responses | Observed an exact `If-Match` header, one PATCH after the ETag read, HTTP 412 propagation and rejection of empty or wildcard tags. A metadata fixture verified case-sensitive action routing and a single action POST. |
| Model router | Passed with simulated model responses | Two model rounds, one registered tool call, combined token counts, local runtime detection and the round limit. The diagnostic job uses zero model tokens. |
| Active company health | HTTP 200, live BC | Windows SSPI resolved `Greencom Enterprise Ltd` to `820aa3a4-98f3-f111-b779-b00cd14b7853`. The health route reported `CLOUD_HYBRID` from the configured endpoint. |
| Brief's original company | HTTP 200, live BC | A separate read-only check resolved `Umoja SACCO Ltd` to `e44830bf-dff2-f111-b779-b00cd14b7853`. |
| Published custom API | HTTP 404, live BC | An authenticated, company-scoped GET requesting only the job ID returned `BadRequest_NotFound`. Live dispatch, BLOB round trips, bound actions and child inserts await publication. |

The Python HTTP test client emitted a Starlette deprecation notice for its httpx adapter. The worker import and dependency checks passed. Model tests used simulated responses throughout.

## AL object inventory

| Object type | ID | Exact name | File path |
| --- | ---: | --- | --- |
| Enum | 50500 | GC ERP Module | [al-extension/src/Core/GCAgentEnums.al](al-extension/src/Core/GCAgentEnums.al) |
| Enum | 50501 | GC Agent Job Status | [al-extension/src/Core/GCAgentEnums.al](al-extension/src/Core/GCAgentEnums.al) |
| Table | 50500 | GC Agent Job | [al-extension/src/Core/GCAgentJobTable.al](al-extension/src/Core/GCAgentJobTable.al) |
| Page | 50500 | GC Agent Job API | [al-extension/src/Core/GCAgentCoreAPI.al](al-extension/src/Core/GCAgentCoreAPI.al) |
| Page | 50501 | Greencom AI Command Center | [al-extension/src/Core/GCAgentCommandPage.al](al-extension/src/Core/GCAgentCommandPage.al) |
| Codeunit | 50500 | GC Job Execution Dispatcher | [al-extension/src/Core/GCAgentCoreEngine.al](al-extension/src/Core/GCAgentCoreEngine.al) |
| Codeunit | 50501 | GC Job Event Subscribers | [al-extension/src/Core/GCAgentCoreEngine.al](al-extension/src/Core/GCAgentCoreEngine.al) |
| Codeunit | 50502 | GC Core Webhook Dispatcher | [al-extension/src/Core/GCAgentCoreEngine.al](al-extension/src/Core/GCAgentCoreEngine.al) |
| Codeunit | 50503 | GC Core Webhook Error | [al-extension/src/Core/GCAgentCoreEngine.al](al-extension/src/Core/GCAgentCoreEngine.al) |

The publishable artifact is [Greencom Autonomous ERP Core.app](<Greencom Autonomous ERP Core.app>). Its SHA-256 is `EEC757C727B18D0C1DDF9B6F7D4A4F479DE56E08E674B6D392FAF9697CF2B644`.

## Architecture and security checklist

- **Stable OData identity.** Page 50500 declares `ODataKeyFields = SystemId` and reads committed rows. A GUID addresses each entity and bound action even if the SQL key changes. Root and child insertion explicitly preserve the assigned GUID with `Insert(true, true)`. [API implementation](al-extension/src/Core/GCAgentCoreAPI.al) · [Microsoft's AL insert semantics](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/methods-auto/record/record-insert-boolean-boolean-method)
- **Transactional dispatch.** Codeunit 50501 calls `TaskScheduler.CreateTask` in the transaction that queues the job. Codeunit 50502 records `Processing` and its attempt ID, builds the envelope, and calls `Commit()` before `HttpClient.Post`. The worker can read the committed entity while the HTTP call is outstanding. Codeunit 50503 records scheduler failures. [Scheduling and dispatch](al-extension/src/Core/GCAgentCoreEngine.al)
- **Chain integrity.** Each root uses its own SystemId and depth zero. The child action requires an executed parent. The insert trigger reads that parent in BC, inherits its root GUID, derives the next depth and rejects a parent already at depth five. Lineage and module are immutable on modification. Human approval and stub execution happen in the same transaction. [Job table](al-extension/src/Core/GCAgentJobTable.al)
- **BLOBs and audit.** Four UTF-8 BLOBs hold inbound JSON, analysis, plan and server-owned audit history. The API reads them into Text on retrieval, writes supplied values on POST and PATCH, and preserves omitted BLOB properties. Each job revision records its time, BC security identity, state, payloads, decision, human reply, metrics and error. Direct API deletion is disabled. [Job API](al-extension/src/Core/GCAgentCoreAPI.al) · [Audit implementation](al-extension/src/Core/GCAgentJobTable.al)
- **Authentication and concurrency.** Each worker operation owns a `requests.Session` with `HttpNegotiateAuth()`. Python uses the Windows process identity and the selected company's GUID. The supervisor retains the ETag alongside the snapshot it analyzes. `BCODataClient.patch()` sends the concrete ETag in `If-Match` and surfaces a 412. BC actions recheck state under a lock. [OData client](worker/core/bc_client.py) · [Supervisor](worker/main.py)
- **Operator identity.** The local worker's routes act with the account running the process. A Command Center approval records the signed-in BC operator. A worker-mediated approval records the worker account. Run the worker on the trusted service-tier host and use the Command Center when individual operator attribution is required.
- **Recovery.** A worker can exit after acknowledging a webhook. Once the original scheduled task has finished, an operator can use **Reset to Queued** on a stranded Processing or Failed job. The replacement attempt gets a fresh GUID. The worker checks the attempt and original ETag before its result can replace a newer revision.

## Publish and verify before Stage 2

1. Open the **al-extension** directory as the AL project in VS Code and press **F5**. Its manifest owns IDs 50500–50599. The launch profile selects BC280 on port 7049, Windows authentication, page 50501 and **Greencom Enterprise Ltd**. The installed debugger names its company setting `startupCompany`. The original Umoja example remains in `worker/.env.example`.
2. In **Extension Management**, open **Greencom Autonomous ERP Core** and enable **Allow HttpClient Requests**. Verify task scheduling is enabled for BC280 and the account creating the task can run the relevant codeunits. The worker identity needs access to the company, the job API and the job table. For BC28 installations using outbound address validation, verify that the existing `NavHttpClientAntiSSRFAllowedAddresses` setting permits `127.0.0.1` for the local worker. [Microsoft's BC28 outbound HTTP settings](https://learn.microsoft.com/en-us/dynamics365/release-plan/2026wave1/smb/dynamics365-business-central/get-more-secure-outgoing-http-calls-default)
3. From a PowerShell terminal at the repository root, start the worker using the project environment that passed the audit. Keep this terminal open.

   ```powershell
   .\.venv\Scripts\python.exe -m worker.main
   ```

4. From a second terminal, run the following acceptance check. The POST creates a retained diagnostic job in the active company. The response to the health request should show the Greencom company GUID from the verification table.

   ```powershell
   $workerUrl = 'http://127.0.0.1:8040'
   Invoke-RestMethod "$workerUrl/api/health"
   $testJob = @{
       module = 'Executive'
       jobTitle = 'Stage 1 acceptance'
       inboundPayloadJson = '{"check":"queue and review"}'
   } | ConvertTo-Json
   Invoke-RestMethod "$workerUrl/api/jobs" -Method Post -ContentType 'application/json' -Body $testJob
   Invoke-RestMethod "$workerUrl/api/jobs?limit=5"
   ```

5. In the Command Center, locate **Stage 1 acceptance**. Verify it reaches **PendingReview**, inspect the diagnostic plan, then choose **Approve & Execute**. The resulting **Executed** audit revision should contain the module confirmation and an empty created-document number.
6. For live chaining acceptance, use the published custom API's `$metadata` to identify the `SpawnChildJob` action under `Microsoft.NAV`. On the executed root send a downstream module name, a title and serialized JSON. Verify that the child has the parent's SystemId, the same root, depth 1 and its own audit. Repeating through approved children should allow depth 5 and reject depth 6. The intervention action accepts a `reply` string on an InterventionRequired job. The diagnostic handler normally produces PendingReview.

## Reproduce the local checks

Run these commands from the repository root. The AL project boundary keeps Python dependency files outside compiler input. The worker virtual environment and BC symbol cache are local build inputs.

```powershell
$compiler = Get-ChildItem "$env:USERPROFILE/.vscode/extensions/ms-dynamics-smb.al-*/bin/alc.exe" |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
& $compiler.FullName /project:al-extension /packagecachepath:al-extension/.alpackages '/out:Greencom Autonomous ERP Core.app' /warnaserror+
$sources = @(Get-ChildItem worker -Recurse -Filter *.py -File | Select-Object -ExpandProperty FullName)
& ./.venv/Scripts/python.exe -m py_compile @sources
& ./.venv/Scripts/python.exe -c "import worker.main; print(worker.main.app.title)"
& ./.venv/Scripts/python.exe -m pip check
```
