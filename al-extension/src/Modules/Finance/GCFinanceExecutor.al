// Finance approval creates only unposted BC documents. Posting remains a later
// controlled operation, so a failed match or journal validation cannot create ledger entries.
codeunit 50530 "GC Finance Stage Executor"
{
    Access = Internal;

    [CommitBehavior(CommitBehavior::Error)]
    procedure ExecuteFinanceJob(var JobRec: Record "GC Agent Job")
    var
        Plan: JsonObject;
        Action: JsonToken;
    begin
        JobRec.TestField(Module, JobRec.Module::Finance);
        JobRec.TestField(Status, JobRec.Status::PendingReview);
        JobRec.CalcFields("Execution Plan JSON");
        Plan.ReadFrom(JobRec.ReadBlobText(JobRec.FieldNo("Execution Plan JSON")));
        if not Plan.Get('actionType', Action) then
            Error('Finance approval requires an action type.');
        case Action.AsValue().AsText() of
            'CreatePurchaseInvoice':
                CreatePurchaseInvoice(JobRec, Plan);
            'StageCashReceiptJournal':
                StageCashReceiptJournal(JobRec, Plan);
            else
                Error('Unsupported Finance action %1.', Action.AsValue().AsText());
        end;
    end;

    local procedure CreatePurchaseInvoice(var JobRec: Record "GC Agent Job"; Plan: JsonObject)
    var
        Vendor: Record Vendor;
        Header: Record "Purchase Header";
        Item: Record Item;
        Line: Record "Purchase Line";
        Lines: JsonArray;
        Token: JsonToken;
        Quoted: JsonObject;
        VendorNo: Code[20];
        InvoiceNo: Text;
        YourReference: Text;
        LineNo: Integer;
    begin
        VendorNo := Plan.GetText('vendorNo');
        InvoiceNo := Plan.GetText('vendorInvoiceNo');
        if VendorNo = '' then
            Error('A supplier invoice requires a vendor.');
        if InvoiceNo = '' then
            Error('A supplier invoice requires its verified KRA eTIMS CU reference.');
        Vendor.Get(VendorNo);
        Vendor.TestField(Blocked, Vendor.Blocked::" ");
        Lines := Plan.GetArray('lines');
        if Lines.Count() = 0 then
            Error('A supplier invoice requires item lines.');

        Header.Init();
        Header.SetHideValidationDialog(true);
        Header."Document Type" := Header."Document Type"::Invoice;
        Header.Insert(true);
        Header.Validate("Buy-from Vendor No.", VendorNo);
        Header.Validate("Vendor Invoice No.", InvoiceNo);
        YourReference := JobRec."Source Reference No.";
        if Plan.GetText('poNo') <> '' then
            YourReference := Plan.GetText('poNo');
        Header.Validate("Your Reference", YourReference);
        Header.Modify(true);

        foreach Token in Lines do begin
            Quoted := Token.AsObject();
            Item.Get(Quoted.GetText('itemNo'));
            Item.TestField(Blocked, false);
            LineNo += 10000;
            Clear(Line);
            Line.Init();
            Line."Document Type" := Header."Document Type";
            Line."Document No." := Header."No.";
            Line."Line No." := LineNo;
            Line.Validate(Type, Line.Type::Item);
            // No. loads item defaults. Quantity can apply unit conversions. Direct
            // Unit Cost is last so BC cannot replace the supplier's verified cost.
            Line.Validate("No.", Item."No.");
            Line.Validate(Quantity, Quoted.GetDecimal('quantity'));
            Line.Validate("Direct Unit Cost", Quoted.GetDecimal('unitCost'));
            Line.Insert(true);
        end;
        JobRec."Created BC Document No." := Header."No.";
        JobRec.Status := JobRec.Status::Executed;
        JobRec.Modify(true);
    end;

    local procedure StageCashReceiptJournal(var JobRec: Record "GC Agent Job"; Plan: JsonObject)
    var
        Template: Record "Gen. Journal Template";
        Batch: Record "Gen. Journal Batch";
        Line: Record "Gen. Journal Line";
        JournalLines: JsonArray;
        Token: JsonToken;
        Allocation: JsonObject;
        TemplateName: Code[10];
        BatchName: Code[10];
        DocumentNo: Code[30];
        LineNo: Integer;
        JournalAmount: Decimal;
    begin
        EnsureCashBatch(Template, Batch);
        TemplateName := Template.Name;
        BatchName := Batch.Name;
        DocumentNo := 'GC-MPESA-' + Format(JobRec."Entry No.", 0, 9);
        LineNo := NextJournalLineNo(TemplateName, BatchName);
        JournalLines := Plan.GetArray('journalLines');
        if JournalLines.Count() = 0 then
            Error('A Treasury plan requires at least one journal allocation.');

        foreach Token in JournalLines do begin
            Allocation := Token.AsObject();
            JournalAmount := Allocation.GetDecimal('amount');
            if JournalAmount >= 0 then
                Error('Receipt journal amounts must be negative.');
            Clear(Line);
            Line.Init();
            Line."Journal Template Name" := TemplateName;
            Line."Journal Batch Name" := BatchName;
            Line."Line No." := LineNo;
            Line.Validate("Posting Date", WorkDate());
            // Validate the account before the payment type and amount. BC derives
            // customer dimensions and LCY from this sequence before application.
            Line.Validate("Account Type", Line."Account Type"::Customer);
            Line.Validate("Account No.", Allocation.GetText('customerNo'));
            Line.Validate("Document Type", Line."Document Type"::Payment);
            Line.Validate("Document No.", DocumentNo);
            Line.Validate(Amount, JournalAmount);
            if Allocation.GetText('appliesToDocNo') <> '' then begin
                Line.Validate("Applies-to Doc. Type", Line."Applies-to Doc. Type"::Invoice);
                Line.Validate("Applies-to Doc. No.", Allocation.GetText('appliesToDocNo'));
            end;
            Line.Validate("External Document No.", Allocation.GetText('transactionRef'));
            Line.Validate(Description, Allocation.GetText('description'));
            Line.Insert(true);
            LineNo += 10000;
        end;
        JobRec."Created BC Document No." := 'GC-RECON:' + DocumentNo;
        JobRec.Status := JobRec.Status::Executed;
        JobRec.Modify(true);
    end;

    local procedure EnsureCashBatch(var Template: Record "Gen. Journal Template"; var Batch: Record "Gen. Journal Batch")
    begin
        if not Template.Get('CASHRCPT') then begin
            Template.Init();
            Template.Name := 'CASHRCPT';
            Template.Description := 'Greencom M-Pesa and Bank Receipts';
            Template.Type := Template.Type::Payments;
            Template.Insert(true);
        end;
        if not Batch.Get(Template.Name, 'GC-RECON') then begin
            Batch.Init();
            Batch."Journal Template Name" := Template.Name;
            Batch.Name := 'GC-RECON';
            Batch.Description := 'Greencom automated receipt reconciliation';
            Batch.Insert(true);
        end;
    end;

    local procedure NextJournalLineNo(TemplateName: Code[10]; BatchName: Code[10]): Integer
    var
        Existing: Record "Gen. Journal Line";
    begin
        Existing.SetRange("Journal Template Name", TemplateName);
        Existing.SetRange("Journal Batch Name", BatchName);
        if Existing.FindLast() then
            exit(Existing."Line No." + 10000);
        exit(10000);
    end;
}
