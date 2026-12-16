// Service approval remains unposted. BC 28.0 requires a parent Service Item Line
// before a Service Line can be attached, so the executor creates line 10000 first.
codeunit 50540 "GC Service & Exec Executor"
{
    Access = Internal;

    [CommitBehavior(CommitBehavior::Error)]
    procedure ExecuteServiceJob(var JobRec: Record "GC Agent Job")
    var
        Plan: JsonObject;
        Customer: Record Customer;
        ServiceHeader: Record "Service Header";
        ServiceItemLine: Record "Service Item Line";
        ServiceLine: Record "Service Line";
        Lines: JsonArray;
        Token: JsonToken;
        LinePlan: JsonObject;
        CustomerNo: Code[20];
        LineNo: Integer;
        LineType: Text;
    begin
        JobRec.TestField(Module, JobRec.Module::Service);
        JobRec.TestField(Status, JobRec.Status::PendingReview);
        JobRec.CalcFields("Execution Plan JSON");
        if not Plan.ReadFrom(JobRec.ReadBlobText(JobRec.FieldNo("Execution Plan JSON"))) then
            Error('Service approval requires a valid execution plan.');
        CustomerNo := CopyStr(Plan.GetText('customerNo'), 1, MaxStrLen(CustomerNo));
        Customer.Get(CustomerNo);
        Customer.TestField(Blocked, Customer.Blocked::" ");

        ServiceHeader.Init();
        ServiceHeader."Document Type" := ServiceHeader."Document Type"::Order;
        ServiceHeader.Insert(true);
        ServiceHeader.Validate("Customer No.", CustomerNo);
        ServiceHeader.Description := CopyStr(Plan.GetText('description'), 1, MaxStrLen(ServiceHeader.Description));
        ServiceHeader.Modify(true);

        // BC 28.0 rejects orphan Service Lines. The parent line must use 10000
        // before any child line can carry the same Service Item Line No.
        ServiceItemLine.Init();
        ServiceItemLine."Document Type" := ServiceHeader."Document Type";
        ServiceItemLine."Document No." := ServiceHeader."No.";
        ServiceItemLine."Line No." := 10000;
        ServiceItemLine.Description := CopyStr(ServiceHeader.Description, 1, MaxStrLen(ServiceItemLine.Description));
        ServiceItemLine.Insert(true);

        Lines := Plan.GetArray('lines');
        foreach Token in Lines do begin
            LinePlan := Token.AsObject();
            LineNo += 10000;
            Clear(ServiceLine);
            ServiceLine.Init();
            ServiceLine."Document Type" := ServiceHeader."Document Type";
            ServiceLine."Document No." := ServiceHeader."No.";
            ServiceLine."Line No." := LineNo;
            ServiceLine."Service Item Line No." := 10000;
            LineType := LinePlan.GetText('lineType');
            if LineType = 'Resource' then begin
                ServiceLine.Validate(Type, ServiceLine.Type::Resource)
            end else begin
                if LineType <> 'Item' then
                    Error('Service line type must be Resource or Item.');
                ServiceLine.Validate(Type, ServiceLine.Type::Item);
            end;
            // Strict order is required by Service Management: Type -> No. -> Quantity -> Unit Price.
            ServiceLine.Validate("No.", LinePlan.GetText('no'));
            ServiceLine.Validate(Quantity, LinePlan.GetDecimal('quantity'));
            ServiceLine.Validate("Unit Price", LinePlan.GetDecimal('unitPrice'));
            ServiceLine.Insert(true);
        end;
        JobRec."Created BC Document No." := ServiceHeader."No.";
        JobRec.Status := JobRec.Status::Executed;
        JobRec.Modify(true);
    end;

    [CommitBehavior(CommitBehavior::Error)]
    procedure ExecuteExecutiveJob(var JobRec: Record "GC Agent Job")
    begin
        JobRec.TestField(Module, JobRec.Module::Executive);
        JobRec.TestField(Status, JobRec.Status::PendingReview);
        JobRec."Created BC Document No." := CopyStr('EXEC-BRIEF-' + Format(JobRec."Entry No."), 1, MaxStrLen(JobRec."Created BC Document No."));
        JobRec.Status := JobRec.Status::Executed;
        JobRec.Modify(true);
    end;
}
