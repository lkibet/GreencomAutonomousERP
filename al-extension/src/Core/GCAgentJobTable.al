// Per-company SQL state is authoritative across scheduler sessions and worker restarts.
table 50500 "GC Agent Job"
{
    Caption = 'Greencom Agent Job';
    DataClassification = CustomerContent;

    fields
    {
        // The clustered sequence gives operators a short, company-local queue number.
        field(1; "Entry No."; BigInteger) { Caption = 'Entry No.'; AutoIncrement = true; }
        // One indexed GUID retrieves the entire chain in BC even across different module handlers.
        field(2; "Root Correlation Id"; Guid) { Caption = 'Root Correlation Id'; }
        // A child references its immediate parent's immutable SystemId. A null GUID identifies the root.
        field(3; "Parent Job Id"; Guid) { Caption = 'Parent Job Id'; }
        // The table computes depth from the persisted parent so callers cannot bypass the loop limit.
        field(4; "Chain Depth"; Integer) { Caption = 'Chain Depth'; MinValue = 0; MaxValue = 5; }
        // A closed routing vocabulary keeps worker and AL dispatch aligned.
        field(5; "Module"; Enum "GC ERP Module") { Caption = 'Module'; }
        // Queued rows become visible to a separate scheduler session only when the creating transaction commits.
        field(6; "Status"; Enum "GC Agent Job Status") { Caption = 'Status'; InitValue = Queued; }
        // A bounded summary makes the queue readable without fetching payloads.
        field(7; "Job Title"; Text[150]) { Caption = 'Job Title'; }
        // BC code normalization preserves familiar document lookup semantics across modules.
        field(8; "Source Reference No."; Code[30]) { Caption = 'Source Reference No.'; }
        // Store the worker's reported precision independently of the JSON analysis.
        field(9; "Confidence Score"; Decimal) { Caption = 'Confidence Score'; DecimalPlaces = 2 : 4; }
        // Persist the review flag alongside the plan an operator will approve.
        field(10; "Requires Compliance Gate"; Boolean) { Caption = 'Requires Compliance Gate'; }
        // Store the agent's decision summary for the reviewer.
        field(11; "Agent Reasoning"; Text[2048]) { Caption = 'Agent Reasoning'; }
        // An intervention reply must survive retries and travel with the next dispatch.
        field(12; "Human Override Note"; Text[1024]) { Caption = 'Human Override Note'; }
        // UTF-8 streams retain complete inbound JSON beyond fixed-length AL text limits.
        field(13; "Inbound Payload JSON"; Blob) { Caption = 'Inbound Payload JSON'; }
        // Store structured findings independently of the short review summary.
        field(14; "Agent Analysis JSON"; Blob) { Caption = 'Agent Analysis JSON'; }
        // Version the proposed work in BC so a reviewer can inspect what was approved.
        field(15; "Execution Plan JSON"; Blob) { Caption = 'Execution Plan JSON'; }
        // Only a future posting routine may attach a document issued by BC.
        field(16; "Created BC Document No."; Code[30]) { Caption = 'Created BC Document No.'; Editable = false; }
        // Record model usage per attempt for operator reconciliation.
        field(17; "Input Tokens"; Integer) { Caption = 'Input Tokens'; MinValue = 0; }
        // Separate generated tokens from input usage for cost accounting.
        field(18; "Output Tokens"; Integer) { Caption = 'Output Tokens'; MinValue = 0; }
        // Persist elapsed processing time with the result it measures.
        field(19; "Latency Ms"; Integer) { Caption = 'Latency Ms'; MinValue = 0; }
        // Keep a bounded operator-facing error on the current row.
        field(20; "Error Message"; Text[500]) { Caption = 'Error Message'; }
        // BC appends a timestamped snapshot on every change. API clients receive a read-only text bridge.
        field(21; "Audit Trail JSON"; Blob) { Caption = 'Audit Trail JSON'; }
        // A fresh claim token fences late background work after an operator requeues a job.
        field(22; "Dispatch Attempt Id"; Guid) { Caption = 'Dispatch Attempt Id'; }
        // BC owns the scheduled task. Its id prevents manual recovery racing the failure handler.
        field(23; "Scheduled Task Id"; Guid) { Caption = 'Scheduled Task Id'; }
    }
    keys
    {
        key(PK; "Entry No.") { Clustered = true; }
        key(Chain; "Root Correlation Id", "Chain Depth") { }
        key(Parent; "Parent Job Id") { }
    }

    // Derive lineage on the BC side for every supported insertion path.
    trigger OnInsert()
    begin
        TestField("Job Title");
        TestField(Status, Status::Queued);
        InitRootIds();
        AppendAudit('');
    end;

    // Load the persisted audit separately so an omitted OData field cannot erase history.
    trigger OnModify()
    var
        Previous: Record "GC Agent Job";
    begin
        Previous.Get("Entry No.");
        TestField("Parent Job Id", Previous."Parent Job Id");
        TestField("Root Correlation Id", Previous."Root Correlation Id");
        TestField("Chain Depth", Previous."Chain Depth");
        TestField(Module, Previous.Module);
        TestField("Job Title");
        Previous.CalcFields("Audit Trail JSON");
        AppendAudit(Previous.ReadBlobText(Previous.FieldNo("Audit Trail JSON")));
    end;

    // Prevent the standard UI and trigger-aware AL callers from deleting chain evidence.
    trigger OnDelete()
    begin
        Error('Agent jobs are retained for audit.');
    end;

    // Explicit Insert(true, true) at the API and child creation boundaries preserves
    // this GUID as SystemId when BC writes the row after OnInsert.
    procedure InitRootIds()
    var
        Parent: Record "GC Agent Job";
    begin
        if IsNullGuid(SystemId) then
            SystemId := CreateGuid();
        if IsNullGuid("Parent Job Id") then begin
            "Root Correlation Id" := SystemId;
            "Chain Depth" := 0;
            exit;
        end;
        Parent.GetBySystemId("Parent Job Id");
        Parent.TestField(Status, Status::Executed);
        if Parent."Chain Depth" >= 5 then
            Error('A job chain may be at most five levels below its root.');
        "Root Correlation Id" := Parent."Root Correlation Id";
        "Chain Depth" := Parent."Chain Depth" + 1;
    end;

    // Record only the immediate parent here. OnInsert resolves its committed or same-transaction
    // revision and owns the root/depth rules for API, Sales and Inventory alike.
    procedure CreateChildJob(DownstreamModule: Enum "GC ERP Module"; ChildTitle: Text[150]; SourceRef: Code[30]; InboundJson: Text): Guid
    var
        Child: Record "GC Agent Job";
    begin
        TestField(Status, Status::Executed);
        TestField(SystemId);
        Child.Init();
        Child.SystemId := CreateGuid();
        Child."Parent Job Id" := SystemId;
        Child.Module := DownstreamModule;
        Child."Job Title" := ChildTitle;
        Child."Source Reference No." := SourceRef;
        Child.WriteBlobText(Child.FieldNo("Inbound Payload JSON"), InboundJson);
        Child.Insert(true, true);
        exit(Child.SystemId);
    end;

    // Select the actual table field so stream writes modify this record buffer in place.
    procedure WriteBlobText(FieldNumber: Integer; Value: Text)
    var
        Sink: OutStream;
        Parsed: JsonToken;
    begin
        if Value <> '' then
            if not Parsed.ReadFrom(Value) then
                Error('The payload must contain valid JSON.');
        case FieldNumber of
            FieldNo("Inbound Payload JSON"):
                begin
                    Clear("Inbound Payload JSON");
                    "Inbound Payload JSON".CreateOutStream(Sink, TextEncoding::UTF8);
                end;
            FieldNo("Agent Analysis JSON"):
                begin
                    Clear("Agent Analysis JSON");
                    "Agent Analysis JSON".CreateOutStream(Sink, TextEncoding::UTF8);
                end;
            FieldNo("Execution Plan JSON"):
                begin
                    Clear("Execution Plan JSON");
                    "Execution Plan JSON".CreateOutStream(Sink, TextEncoding::UTF8);
                end;
            FieldNo("Audit Trail JSON"):
                begin
                    Clear("Audit Trail JSON");
                    "Audit Trail JSON".CreateOutStream(Sink, TextEncoding::UTF8);
                end;
            else
                Error('Unsupported JSON field %1.', FieldNumber);
        end;
        Sink.WriteText(Value);
    end;

    // The caller controls CalcFields: reloading a BLOB after a PATCH would discard its
    // uncommitted replacement. ReadText decodes UTF-8 one line at a time. Joining
    // lines preserves pretty-printed JSON values and escapes inside JSON strings.
    procedure ReadBlobText(FieldNumber: Integer): Text
    var
        Source: InStream;
        Buffer: TextBuilder;
        Line: Text;
    begin
        case FieldNumber of
            FieldNo("Inbound Payload JSON"):
                "Inbound Payload JSON".CreateInStream(Source, TextEncoding::UTF8);
            FieldNo("Agent Analysis JSON"):
                "Agent Analysis JSON".CreateInStream(Source, TextEncoding::UTF8);
            FieldNo("Execution Plan JSON"):
                "Execution Plan JSON".CreateInStream(Source, TextEncoding::UTF8);
            FieldNo("Audit Trail JSON"):
                "Audit Trail JSON".CreateInStream(Source, TextEncoding::UTF8);
            else
                Error('Unsupported JSON field %1.', FieldNumber);
        end;
        while not Source.EOS() do begin
            Source.ReadText(Line);
            Buffer.Append(Line);
            if not Source.EOS() then
                Buffer.AppendLine();
        end;
        exit(Buffer.ToText());
    end;

    // Hydrate lazy SQL BLOBs once before changing a row or constructing an HTTP response.
    procedure LoadJsonFields()
    begin
        CalcFields("Inbound Payload JSON", "Agent Analysis JSON", "Execution Plan JSON", "Audit Trail JSON");
    end;

    // Store the actor and complete job revision in the transaction that changed the row.
    // The trail excludes itself so snapshots cannot recursively embed their own history.
    local procedure AppendAudit(Existing: Text)
    var
        Trail: JsonArray;
        Item: JsonObject;
        Serialized: Text;
    begin
        if Existing <> '' then
            Trail.ReadFrom(Existing);
        Item.Add('at', CurrentDateTime());
        Item.Add('actor', UserSecurityId());
        Item.Add('jobSystemId', SystemId);
        Item.Add('entryNo', "Entry No.");
        Item.Add('rootCorrelationId', "Root Correlation Id");
        Item.Add('parentJobId', "Parent Job Id");
        Item.Add('chainDepth', "Chain Depth");
        Item.Add('module', "Module".Names().Get("Module".Ordinals().IndexOf("Module".AsInteger())));
        Item.Add('status', "Status".Names().Get("Status".Ordinals().IndexOf("Status".AsInteger())));
        Item.Add('jobTitle', "Job Title");
        Item.Add('sourceReferenceNo', "Source Reference No.");
        Item.Add('confidenceScore', "Confidence Score");
        Item.Add('requiresComplianceGate', "Requires Compliance Gate");
        Item.Add('agentReasoning', "Agent Reasoning");
        Item.Add('humanOverrideNote', "Human Override Note");
        Item.Add('inboundPayloadJson', ReadBlobText(FieldNo("Inbound Payload JSON")));
        Item.Add('agentAnalysisJson', ReadBlobText(FieldNo("Agent Analysis JSON")));
        Item.Add('executionPlanJson', ReadBlobText(FieldNo("Execution Plan JSON")));
        Item.Add('createdBcDocumentNo', "Created BC Document No.");
        Item.Add('inputTokens', "Input Tokens");
        Item.Add('outputTokens', "Output Tokens");
        Item.Add('latencyMs', "Latency Ms");
        Item.Add('errorMessage', "Error Message");
        Item.Add('dispatchAttemptId', "Dispatch Attempt Id");
        Trail.Add(Item);
        Trail.WriteTo(Serialized);
        WriteBlobText(FieldNo("Audit Trail JSON"), Serialized);
    end;
}
