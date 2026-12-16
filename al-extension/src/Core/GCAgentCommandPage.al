// The operator reviews a company-scoped queue. Guarded actions own all mutations.
page 50501 "Greencom AI Command Center"
{
    PageType = List;
    ApplicationArea = All;
    UsageCategory = Lists;
    SourceTable = "GC Agent Job";
    SourceTableView = sorting("Entry No.") order(descending);
    Editable = false;
    InsertAllowed = false;
    DeleteAllowed = false;

    layout
    {
        area(Content)
        {
            repeater(Jobs)
            {
                // The clustered sequence gives operators a short, company-local queue number.
                field("Entry No."; Rec."Entry No.") { }
                // One indexed GUID retrieves the entire chain in BC even across different module handlers.
                field("Root Correlation Id"; Rec."Root Correlation Id") { }
                // A child references its immediate parent's immutable SystemId. A null GUID identifies the root.
                field("Parent Job Id"; Rec."Parent Job Id") { }
                // The table computes depth from the persisted parent so callers cannot bypass the loop limit.
                field("Chain Depth"; Rec."Chain Depth") { }
                // A closed routing vocabulary keeps worker and AL dispatch aligned.
                field("Module"; Rec."Module") { }
                // Queued rows become visible to a separate scheduler session only when the creating transaction commits.
                field("Status"; Rec."Status") { }
                // A bounded summary makes the queue readable without fetching payloads.
                field("Job Title"; Rec."Job Title") { }
                // BC code normalization preserves familiar document lookup semantics across modules.
                field("Source Reference No."; Rec."Source Reference No.") { }
                // Store the worker's reported precision independently of the JSON analysis.
                field("Confidence Score"; Rec."Confidence Score") { }
                // Persist the review flag alongside the plan an operator will approve.
                field("Requires Compliance Gate"; Rec."Requires Compliance Gate") { }
                // Store the agent's decision summary for the reviewer.
                field("Agent Reasoning"; Rec."Agent Reasoning") { }
                // An intervention reply must survive retries and travel with the next dispatch.
                field("Human Override Note"; Rec."Human Override Note") { }
                // Only a future posting routine may attach a document issued by BC.
                field("Created BC Document No."; Rec."Created BC Document No.") { }
                // Record model usage per attempt for operator reconciliation.
                field("Input Tokens"; Rec."Input Tokens") { }
                // Separate generated tokens from input usage for cost accounting.
                field("Output Tokens"; Rec."Output Tokens") { }
                // Persist elapsed processing time with the result it measures.
                field("Latency Ms"; Rec."Latency Ms") { }
                // Keep a bounded operator-facing error on the current row.
                field("Error Message"; Rec."Error Message") { }
                // Show the exact plan that this approval will cover.
                field(Plan; PlanText) { Caption = 'Execution Plan JSON'; }
            }
        }
    }
    actions
    {
        area(Processing)
        {
            action(Approve)
            {
                Caption = 'Approve & Execute';
                Image = Approve;
                // The execution dispatcher validates the displayed revision before approval.
                trigger OnAction()
                begin
                    Dispatcher.ExecuteApprovedJob(Rec);
                    CurrPage.Update(false);
                end;
            }
            action(Reset)
            {
                Caption = 'Reset to Queued';
                Image = ReOpen;
                // Recovery creates a new dispatch attempt and preserves earlier results in audit.
                trigger OnAction()
                begin
                    Dispatcher.LockCurrent(Rec);
                    Dispatcher.Requeue(Rec);
                    CurrPage.Update(false);
                end;
            }
        }
    }
    var
        Dispatcher: Codeunit "GC Job Execution Dispatcher";
        PlanText: Text;

    // Load just the plan for display, leaving the potentially large audit BLOB lazy.
    trigger OnAfterGetRecord()
    begin
        Rec.CalcFields("Execution Plan JSON");
        PlanText := Rec.ReadBlobText(Rec.FieldNo("Execution Plan JSON"));
    end;
}
