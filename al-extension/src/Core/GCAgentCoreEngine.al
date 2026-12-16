// All approvals enter through this codeunit so a later module can implement posting
// in one transaction with the audited job update.
codeunit 50500 "GC Job Execution Dispatcher"
{
    // Re-read under an update lock and reject stale views before acting on a reviewed plan.
    procedure LockCurrent(var JobRec: Record "GC Agent Job")
    var
        ExpectedVersion: BigInteger;
    begin
        ExpectedVersion := JobRec.SystemRowVersion;
        JobRec.LockTable();
        JobRec.Get(JobRec."Entry No.");
        if JobRec.SystemRowVersion <> ExpectedVersion then
            Error('This job changed. Refresh and review its latest revision.');
        JobRec.LoadJsonFields();
    end;

    // The module owns its executed revision and any children. Returning immediately
    // avoids a second audit write after Sales or Inventory completes.
    procedure ExecuteApprovedJob(var JobRec: Record "GC Agent Job")
    var
        Sales: Codeunit "GC Sales Stage Executor";
        Inventory: Codeunit "GC Inventory Stage Executor";
        Procurement: Codeunit "GC Procurement Stage Executor";
        Finance: Codeunit "GC Finance Stage Executor";
        ServiceExecutive: Codeunit "GC Service & Exec Executor";
    begin
        LockCurrent(JobRec);
        JobRec.TestField(Status, JobRec.Status::PendingReview);
        if IsLegacyDiagnostic(JobRec) then
            Error('This diagnostic has no executable plan. Use Reset to Queued to run the current module analysis.');
        case JobRec.Module of
            JobRec.Module::Sales:
                begin
                    Sales.ExecuteSalesJob(JobRec);
                    exit;
                end;
            JobRec.Module::Inventory:
                begin
                    Inventory.ExecuteInventoryJob(JobRec);
                    exit;
                end;
            JobRec.Module::Procurement:
                begin
                    Procurement.ExecuteProcurementJob(JobRec);
                    exit;
                end;
            JobRec.Module::Finance:
                begin
                    Finance.ExecuteFinanceJob(JobRec);
                    exit;
                end;
            JobRec.Module::Service:
                begin
                    ServiceExecutive.ExecuteServiceJob(JobRec);
                    exit;
                end;
            JobRec.Module::Executive:
                begin
                    ServiceExecutive.ExecuteExecutiveJob(JobRec);
                    exit;
                end;
        end;
        JobRec.Status := JobRec.Status::Executed;
        JobRec.Modify(true);
    end;

    // Callers lock the row before editing the reply. An active scheduler failure
    // handler must finish before the operator can create a replacement attempt.
    procedure Requeue(var JobRec: Record "GC Agent Job")
    begin
        if not (JobRec.Status in [JobRec.Status::Failed, JobRec.Status::Processing, JobRec.Status::InterventionRequired]) and
           not IsLegacyDiagnostic(JobRec) then
            Error('Only failed, interrupted or intervention jobs can be requeued.');
        if TaskScheduler.TaskExists(JobRec."Scheduled Task Id") then
            Error('The previous scheduler task is still active. Retry when it finishes.');
        JobRec.Status := JobRec.Status::Queued;
        Clear(JobRec."Error Message");
        Clear(JobRec."Dispatch Attempt Id");
        Clear(JobRec."Scheduled Task Id");
        JobRec.Modify(true);
    end;

    // A PendingReview diagnostic created before the upgrade has no executable order
    // or replenishment lines. Permit an explicit re-analysis without executing it.
    local procedure IsLegacyDiagnostic(var Job: Record "GC Agent Job"): Boolean
    var
        Plan: JsonObject;
        Operation: JsonToken;
    begin
        if (Job.Status <> Job.Status::PendingReview) or not (Job.Module in [Job.Module::Sales, Job.Module::Inventory, Job.Module::Procurement]) then
            exit(false);
        if not Plan.ReadFrom(Job.ReadBlobText(Job.FieldNo("Execution Plan JSON"))) then
            exit(false);
        if not Plan.Get('operation', Operation) then
            exit(false);
        exit(Operation.AsValue().AsText() = 'diagnostic');
    end;
}

// Scheduling in the originating SQL transaction creates a durable handoff. A rollback
// removes both the row change and its scheduled task.
codeunit 50501 "GC Job Event Subscribers"
{
    // An inserted root and an inserted child follow exactly the same wakeup path.
    [EventSubscriber(ObjectType::Table, Database::"GC Agent Job", 'OnAfterInsertEvent', '', false, false)]
    local procedure AfterInsert(var Rec: Record "GC Agent Job"; RunTrigger: Boolean)
    begin
        if not Rec.IsTemporary() and (Rec.Status = Rec.Status::Queued) then
            Schedule(Rec);
    end;

    // Intervention replies and explicit operator resets each produce one new wakeup.
    [EventSubscriber(ObjectType::Table, Database::"GC Agent Job", 'OnAfterModifyEvent', '', false, false)]
    local procedure AfterModify(var Rec: Record "GC Agent Job"; var xRec: Record "GC Agent Job"; RunTrigger: Boolean)
    begin
        // Some AL Modify callers pass a changed buffer as xRec. Requeue also clears
        // the completed task id, so that path still schedules the replacement once.
        if RunTrigger and not Rec.IsTemporary() and (Rec.Status = Rec.Status::Queued) and
           ((xRec.Status <> Rec.Status) or IsNullGuid(Rec."Scheduled Task Id")) then
            Schedule(Rec);
    end;

    // The internal task id fences manual recovery. Modify(false) updates bookkeeping
    // only and the status comparison above prevents scheduling on that write.
    local procedure Schedule(var Job: Record "GC Agent Job")
    begin
        Job."Scheduled Task Id" := TaskScheduler.CreateTask(Codeunit::"GC Core Webhook Dispatcher",
            Codeunit::"GC Core Webhook Error", true, CompanyName(), CurrentDateTime(), Job.RecordId());
        Job.Modify(false);
    end;
}

// A separate BC session owns the network call. Its RecordId selects the job in the original company.
codeunit 50502 "GC Core Webhook Dispatcher"
{
    TableNo = "GC Agent Job";

    // Commit the Processing claim and close SQL locks before HTTP. A worker that
    // immediately reads the job by SystemId can now see the row and its current ETag.
    trigger OnRun()
    var
        Client: HttpClient;
        Content: HttpContent;
        Headers: HttpHeaders;
        Response: HttpResponseMessage;
        Body: JsonObject;
        Payload: Text;
    begin
        Rec.LockTable();
        Rec.Get(Rec."Entry No.");
        if not (Rec.Status in [Rec.Status::Queued, Rec.Status::Processing]) then
            exit;
        Rec.LoadJsonFields();
        if Rec.Status = Rec.Status::Queued then begin
            Rec.Status := Rec.Status::Processing;
            Rec."Dispatch Attempt Id" := CreateGuid();
            Rec.Modify(true);
        end;
        Body.Add('jobSystemId', Format(Rec.SystemId, 0, 4));
        Body.Add('entryNo', Rec."Entry No.");
        Body.Add('rootCorrelationId', Format(Rec."Root Correlation Id", 0, 4));
        Body.Add('parentJobId', Format(Rec."Parent Job Id", 0, 4));
        Body.Add('chainDepth', Rec."Chain Depth");
        Body.Add('module', Rec.Module.Names().Get(Rec.Module.Ordinals().IndexOf(Rec.Module.AsInteger())));
        Body.Add('jobTitle', Rec."Job Title");
        Body.Add('sourceReferenceNo', Rec."Source Reference No.");
        Body.Add('inboundPayloadJson', Rec.ReadBlobText(Rec.FieldNo("Inbound Payload JSON")));
        Body.Add('humanOverrideNote', Rec."Human Override Note");
        Body.Add('dispatchAttemptId', Format(Rec."Dispatch Attempt Id", 0, 4));
        Body.WriteTo(Payload);
        Commit();
        Content.WriteFrom(Payload);
        Content.GetHeaders(Headers);
        Headers.Remove('Content-Type');
        Headers.Add('Content-Type', 'application/json');
        Client.Timeout(30000);
        if not Client.Post('http://127.0.0.1:8040/webhook/erp-job', Content, Response) then
            Error('Worker unreachable. Check port 8040 and Allow HttpClient Requests.');
        if Response.HttpStatusCode() <> 202 then
            Error('Worker did not accept the job (HTTP %1).', Response.HttpStatusCode());
    end;
}

// Scheduler errors are recorded against the company job. A late network error
// cannot replace analysis that the worker already committed.
codeunit 50503 "GC Core Webhook Error"
{
    TableNo = "GC Agent Job";

    // Capture the scheduler error before any database call changes the error context.
    trigger OnRun()
    var
        Failure: Text;
    begin
        Failure := GetLastErrorText();
        Rec.LockTable();
        Rec.Get(Rec."Entry No.");
        if not (Rec.Status in [Rec.Status::Queued, Rec.Status::Processing]) then
            exit;
        Rec.LoadJsonFields();
        Rec.Status := Rec.Status::Failed;
        Rec."Error Message" := CopyStr(Failure, 1, MaxStrLen(Rec."Error Message"));
        Rec.Modify(true);
    end;
}
