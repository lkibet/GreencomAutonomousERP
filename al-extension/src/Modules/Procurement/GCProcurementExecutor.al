// The dispatcher locks the reviewed revision. Any failed line or audit write must
// roll back the header too, so approval retries cannot leave a duplicate order.
codeunit 50520 "GC Procurement Stage Executor"
{
    Access = Internal;

    [CommitBehavior(CommitBehavior::Error)]
    procedure ExecuteProcurementJob(var JobRec: Record "GC Agent Job")
    var
        Vendor: Record Vendor;
        Item: Record Item;
        Header: Record "Purchase Header";
        Line: Record "Purchase Line";
        Plan, Quoted: JsonObject;
        Lines: JsonArray;
        Token: JsonToken;
        Cost, Quantity: Decimal;
        LineNo: Integer;
        VendorNo: Code[20];
        Reference: Text;
    begin
        JobRec.TestField(Module, JobRec.Module::Procurement);
        JobRec.TestField(Status, JobRec.Status::PendingReview);
        JobRec.CalcFields("Execution Plan JSON");
        Plan.ReadFrom(JobRec.ReadBlobText(JobRec.FieldNo("Execution Plan JSON")));
        VendorNo := Plan.GetText('winningVendorNo');
        if VendorNo = '' then
            Error('A reviewed winning vendor number is required.');
        if not Vendor.Get(VendorNo) then begin
            ReopenRfq(JobRec, StrSubstNo('Vendor %1 no longer exists. Review the bids.', VendorNo));
            exit;
        end;
        if Vendor.Blocked <> Vendor.Blocked::" " then begin
            ReopenRfq(JobRec, StrSubstNo('Vendor %1 is now blocked. Select an eligible supplier.', VendorNo));
            exit;
        end;
        Reference := JobRec."Source Reference No.";
        if Plan.Get('yourReference', Token) then
            if Token.AsValue().AsText() <> '' then
                Reference := Token.AsValue().AsText();
        Lines := Plan.GetArray('lines');
        if Lines.Count() = 0 then
            Error('The winning bid contains no item lines.');

        // Recheck changing master data before issuing a document number. Cross-
        // multiplication compares the 5 percent boundary without rounding a quotient.
        foreach Token in Lines do begin
            Quoted := Token.AsObject();
            if not Item.Get(Quoted.GetText('itemNo')) then begin
                ReopenRfq(JobRec, StrSubstNo('Item %1 no longer exists. Review the RFQ.', Quoted.GetText('itemNo')));
                exit;
            end;
            if Item.Blocked then begin
                ReopenRfq(JobRec, StrSubstNo('Item %1 is now blocked. Resolve its status before purchase.', Item."No."));
                exit;
            end;
            Cost := Quoted.GetDecimal('directUnitCost');
            Quantity := Quoted.GetDecimal('quantity');
            if (Quantity <= 0) or (Cost < 0) then
                Error('A procurement line needs a positive quantity and nonnegative cost.');
            if (JobRec."Human Override Note".Trim() = '') and (Item."Last Direct Cost" > 0) and
               (Cost > Item."Last Direct Cost" * 1.05) then begin
                ReopenRfq(JobRec, StrSubstNo('Item %1: historical %2 KES, quoted %3 KES, increase %4 percent. Review the variance.',
                    Item."No.", Item."Last Direct Cost", Cost, (Cost - Item."Last Direct Cost") / Item."Last Direct Cost" * 100));
                exit;
            end;
        end;
        Header.Init();
        Header.SetHideValidationDialog(true);
        Header."Document Type" := Header."Document Type"::Order;
        Header.Insert(true);
        Header.Validate("Buy-from Vendor No.", VendorNo);
        // Stage 3 quotes are pre-VAT, in Greencom's local currency and per base unit.
        if Header."Currency Code" <> '' then
            Header.Validate("Currency Code", '');
        if Header."Prices Including VAT" then
            Header.Validate("Prices Including VAT", false);
        Header.Validate("Your Reference", Reference);
        Header.Modify(true);
        foreach Token in Lines do begin
            Quoted := Token.AsObject();
            Item.Get(Quoted.GetText('itemNo'));
            LineNo += 10000;
            Clear(Line);
            Line.Init();
            Line."Document Type" := Header."Document Type";
            Line."Document No." := Header."No.";
            Line."Line No." := LineNo;
            Line.Validate(Type, Line.Type::Item);
            // Item validation loads defaults and quantity may select a price break.
            // Apply the award cost last to preserve the actual quoted base-unit rate.
            Line.Validate("No.", Item."No.");
            if Line."Unit of Measure Code" <> Item."Base Unit of Measure" then
                Line.Validate("Unit of Measure Code", Item."Base Unit of Measure");
            Line.Validate(Quantity, Quoted.GetDecimal('quantity'));
            Line.Validate("Direct Unit Cost", Quoted.GetDecimal('directUnitCost'));
            Line.Insert(true);
        end;
        JobRec."Created BC Document No." := Header."No.";
        JobRec.Status := JobRec.Status::Executed;
        JobRec.Modify(true);
    end;

    // A changed vendor, item or cost must return the same RFQ to a state that
    // accepts replacement bids. The previous reviewed plan remains in its audit.
    local procedure ReopenRfq(var JobRec: Record "GC Agent Job"; Reason: Text)
    begin
        JobRec.Status := JobRec.Status::InterventionRequired;
        JobRec."Requires Compliance Gate" := true;
        JobRec."Agent Reasoning" := CopyStr(Reason, 1, MaxStrLen(JobRec."Agent Reasoning"));
        JobRec.WriteBlobText(JobRec.FieldNo("Execution Plan JSON"), '');
        JobRec.Modify(true);
    end;
}
