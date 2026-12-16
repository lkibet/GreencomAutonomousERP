# Stage 1 work log

**The Stage 1 build and local audit are complete.** The next checkpoint is publication to BC280 and a live diagnostic job. The [Stage 1 audit report](STAGE-1-AUDIT.md) contains the object inventory, verification results and publish instructions.

| Milestone | Status | Evidence |
| --- | --- | --- |
| Workspace and BC280 toolchain | Inspected | The workspace contained a template launch configuration. BC280 is running. The local AL extension includes alc.exe and a neighboring project has BC 28 symbols. |
| AL job table, API, command center and scheduler | Compiled | Local alc.exe built all five AL files against BC 28 symbols with zero errors and zero warnings. The template HelloWorld.al has been removed. |
| Windows SSPI worker and diagnostic agent | Verified locally | All five Python sources compiled and imported. The six HTTP operations, ETag conflict handling and model tool loop passed isolated checks. |
| Live company health | Verified on BC280 | SSPI returned HTTP 200 for Greencom Enterprise Ltd. A separate check also resolved Umoja SACCO Ltd. |
| Package and operator handoff | Ready | Final AL build passed with warnings treated as errors. The authenticated custom job endpoint returned 404 before publication. |
| Live queue acceptance | Pending publication | Publish the extension, allow its outbound HTTP call, run the worker, and follow the diagnostic job through approval. |

## Scope

Business Central owns the queue, job ancestry, processing state and audit history. The worker resolves Greencom Enterprise Ltd using the current Windows identity. Stage 1 stops at diagnostic analysis and a human approval stub. Department posting and the HTML portal belong to later stages.

## Where to follow the implementation

- Start with the [job table](al-extension/src/Core/GCAgentJobTable.al) for lineage, UTF-8 storage and audit revisions.
- Read the [execution and scheduler codeunits](al-extension/src/Core/GCAgentCoreEngine.al) to follow a queued row through its transaction boundary and webhook.
- Follow the [worker supervisor](worker/main.py) and [SSPI client](worker/core/bc_client.py) to see how the worker returns a result to the same BC revision.
- Open [the AL project](al-extension/app.json) from its own directory for F5. Keeping the manifest there prevents the AL compiler from interpreting Python dependency files as extension inputs.
