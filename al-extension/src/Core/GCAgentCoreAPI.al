// SystemId gives OData v4 a single immutable GUID for jobs and bound actions.
// URLs stay stable independently of SQL key shape, display values and company names.
page 50500 "GC Agent Job API"
{
    PageType = API;
    APIPublisher = 'greencom';
    APIGroup = 'autonomousErp';
    APIVersion = 'v1.0';
    EntityName = 'agentJob';
    EntitySetName = 'agentJobs';
    SourceTable = "GC Agent Job";
    ODataKeyFields = SystemId;
    DelayedInsert = true;
    DeleteAllowed = false;

    layout
    {
        area(Content)
        {
            repeater(Jobs)
            {
                // The API id is the same GUID used by the webhook and child links.
                field(id; Rec.SystemId) { Editable = false; }
                // The clustered sequence gives operators a short, company-local queue number.
                field(entryNo; Rec."Entry No.") { Editable = false; }
                // One indexed GUID retrieves the entire chain in BC even across different module handlers.
                field(rootCorrelationId; Rec."Root Correlation Id") { Editable = false; }
                // A child references its immediate parent's immutable SystemId. A null GUID identifies the root.
                field(parentJobId; Rec."Parent Job Id") { Editable = false; }
                // The table computes depth from the persisted parent so callers cannot bypass the loop limit.
                field(chainDepth; Rec."Chain Depth") { Editable = false; }
                // A closed routing vocabulary keeps worker and AL dispatch aligned.
                field(module; Rec."Module") { }
                // Queued rows become visible to a separate scheduler session only when the creating transaction commits.
                field(status; Rec."Status") { }
                // A bounded summary makes the queue readable without fetching payloads.
                field(jobTitle; Rec."Job Title") { }
                // BC code normalization preserves familiar document lookup semantics across modules.
                field(sourceReferenceNo; Rec."Source Reference No.") { }
                // Store the worker's reported precision independently of the JSON analysis.
                field(confidenceScore; Rec."Confidence Score") { }
                // Persist the review flag alongside the plan an operator will approve.
                field(requiresComplianceGate; Rec."Requires Compliance Gate") { }
                // Store the agent's decision summary for the reviewer.
                field(agentReasoning; Rec."Agent Reasoning") { }
                // An intervention reply must survive retries and travel with the next dispatch.
                field(humanOverrideNote; Rec."Human Override Note") { Editable = false; }
                // UTF-8 streams retain complete inbound JSON beyond fixed-length AL text limits.
                field(inboundPayloadJson; InboundPayloadJsonText)
                {
                    // Track presence so omitted properties survive a partial PATCH.
                    trigger OnValidate()
                    begin
                        inboundPayloadJsonSupplied := true;
                    end;
                }
                // Store structured findings independently of the short review summary.
                field(agentAnalysisJson; AgentAnalysisJsonText)
                {
                    // Track presence so omitted properties survive a partial PATCH.
                    trigger OnValidate()
                    begin
                        agentAnalysisJsonSupplied := true;
                    end;
                }
                // Version the proposed work in BC so a reviewer can inspect what was approved.
                field(executionPlanJson; ExecutionPlanJsonText)
                {
                    // Track presence so omitted properties survive a partial PATCH.
                    trigger OnValidate()
                    begin
                        executionPlanJsonSupplied := true;
                    end;
                }
                // Only a future posting routine may attach a document issued by BC.
                field(createdBcDocumentNo; Rec."Created BC Document No.") { Editable = false; }
                // Record model usage per attempt for operator reconciliation.
                field(inputTokens; Rec."Input Tokens") { }
                // Separate generated tokens from input usage for cost accounting.
                field(outputTokens; Rec."Output Tokens") { }
                // Persist elapsed processing time with the result it measures.
                field(latencyMs; Rec."Latency Ms") { }
                // Keep a bounded operator-facing error on the current row.
                field(errorMessage; Rec."Error Message") { }
                // BC appends a timestamped snapshot on every change. API clients receive a read-only text bridge.
                field(auditTrailJson; AuditTrailJsonText) { Editable = false; }
                // A fresh claim token fences late background work after an operator requeues a job.
                field(dispatchAttemptId; Rec."Dispatch Attempt Id") { Editable = false; }
                // Expose scheduler bookkeeping for diagnosing an active or failed delivery.
                field(scheduledTaskId; Rec."Scheduled Task Id") { Editable = false; }
            }
        }
    }
    var
        Dispatcher: Codeunit "GC Job Execution Dispatcher";
        InboundPayloadJsonText: Text;
        AgentAnalysisJsonText: Text;
        ExecutionPlanJsonText: Text;
        AuditTrailJsonText: Text;
        inboundPayloadJsonSupplied: Boolean;
        agentAnalysisJsonSupplied: Boolean;
        executionPlanJsonSupplied: Boolean;

    // A freshly dispatched worker must see committed revisions under concurrent API reads.
    trigger OnOpenPage()
    begin
        Rec.ReadIsolation := IsolationLevel::ReadCommitted;
    end;

    // API pages expose UTF-8 BLOBs as JSON strings, avoiding binary media endpoints.
    trigger OnAfterGetRecord()
    begin
        Rec.LoadJsonFields();
        inboundPayloadJsonText := Rec.ReadBlobText(Rec.FieldNo("Inbound Payload JSON"));
        agentAnalysisJsonText := Rec.ReadBlobText(Rec.FieldNo("Agent Analysis JSON"));
        executionPlanJsonText := Rec.ReadBlobText(Rec.FieldNo("Execution Plan JSON"));
        auditTrailJsonText := Rec.ReadBlobText(Rec.FieldNo("Audit Trail JSON"));
    end;

    // DelayedInsert collects the entire POST before assigning the GUID shared by
    // the row and its root. Returning false suppresses the page's second insert.
    trigger OnInsertRecord(BelowxRec: Boolean): Boolean
    begin
        ApplyJsonFields();
        Rec.SystemId := CreateGuid();
        Rec.Insert(true, true);
        exit(false);
    end;

    // BC checks If-Match for PATCH. Only a current processing revision may publish
    // worker output. Approval and intervention use their guarded bound actions.
    trigger OnModifyRecord(): Boolean
    var
        Previous: Record "GC Agent Job";
    begin
        Previous.Get(Rec."Entry No.");
        // An RFQ accepts a fresh inbound BLOB while waiting for suppliers. Start
        // from the persisted row so this narrow edit cannot change lineage, status,
        // the review decision or fields belonging to the worker's previous revision.
        if (Previous.Module = Previous.Module::Procurement) and (Previous.Status = Previous.Status::InterventionRequired) then begin
            if not inboundPayloadJsonSupplied or agentAnalysisJsonSupplied or executionPlanJsonSupplied then
                Error('An open procurement RFQ accepts only its updated inbound payload.');
            Rec := Previous;
            Rec.LoadJsonFields();
            Clear(Rec."Human Override Note");
            ApplyJsonFields();
            exit(true);
        end;
        Previous.TestField(Status, Previous.Status::Processing);
        if not (Rec.Status in [Rec.Status::Processing, Rec.Status::PendingReview,
                               Rec.Status::InterventionRequired, Rec.Status::Failed]) then
            Error('A worker may only submit a review, request intervention or record a failure.');
        Rec.LoadJsonFields();
        ApplyJsonFields();
        exit(true);
    end;

    // Preserve omitted fields and also support explicit empty-string clears.
    local procedure ApplyJsonFields()
    begin
        if inboundPayloadJsonSupplied then
            Rec.WriteBlobText(Rec.FieldNo("Inbound Payload JSON"), inboundPayloadJsonText);
        inboundPayloadJsonSupplied := false;
        if agentAnalysisJsonSupplied then
            Rec.WriteBlobText(Rec.FieldNo("Agent Analysis JSON"), agentAnalysisJsonText);
        agentAnalysisJsonSupplied := false;
        if executionPlanJsonSupplied then
            Rec.WriteBlobText(Rec.FieldNo("Execution Plan JSON"), executionPlanJsonText);
        executionPlanJsonSupplied := false;
    end;

    // The same dispatcher enforces approval for both the command page and HTTP callers.
    [ServiceEnabled]
    procedure ApproveAndExecuteJob(var ActionContext: WebServiceActionContext)
    begin
        Dispatcher.ExecuteApprovedJob(Rec);
        SetActionResult(ActionContext, Rec, WebServiceActionResultCode::Updated);
    end;

    // Store the reply and requeue atomically so the scheduler sees the operator's note.
    [ServiceEnabled]
    procedure SubmitInterventionReply(reply: Text; var ActionContext: WebServiceActionContext)
    begin
        Dispatcher.LockCurrent(Rec);
        Rec.TestField(Status, Rec.Status::InterventionRequired);
        // Supplier evidence resumes Procurement with an empty reply. Only a genuine
        // operator note may acknowledge a cost spike. Replacing bids invalidates an older note.
        if ((reply.Trim() = '') and (Rec.Module <> Rec.Module::Procurement)) or (StrLen(reply) > MaxStrLen(Rec."Human Override Note")) then
            Error('Provide a reply of 1 to 1024 characters.');
        Rec."Human Override Note" := reply;
        Dispatcher.Requeue(Rec);
        SetActionResult(ActionContext, Rec, WebServiceActionResultCode::Updated);
    end;

    // Only an executed parent may launch a child. The table derives both ancestry
    // fields and rejects depth six before the insert can enqueue another task.
    [ServiceEnabled]
    procedure SpawnChildJob(downstreamModule: Text; jobTitle: Text; inboundPayloadJson: Text; var ActionContext: WebServiceActionContext)
    var
        Child: Record "GC Agent Job";
    begin
        Dispatcher.LockCurrent(Rec);
        if not Child.Module.Names().Contains(downstreamModule) then
            Error('Unknown downstream module.');
        Child.Module := Enum::"GC ERP Module".FromInteger(Child.Module.Ordinals().Get(Child.Module.Names().IndexOf(downstreamModule)));
        Child.GetBySystemId(Rec.CreateChildJob(Child.Module, jobTitle, Rec."Source Reference No.", inboundPayloadJson));
        SetActionResult(ActionContext, Child, WebServiceActionResultCode::Created);
    end;

    // Give OData the actual affected entity, particularly the new child on creation.
    local procedure SetActionResult(var Context: WebServiceActionContext; Job: Record "GC Agent Job"; ResultCode: WebServiceActionResultCode)
    begin
        Context.SetObjectType(ObjectType::Page);
        Context.SetObjectId(Page::"GC Agent Job API");
        Context.AddEntityKey(Job.FieldNo(SystemId), Job.SystemId);
        Context.SetResultCode(ResultCode);
    end;
}
