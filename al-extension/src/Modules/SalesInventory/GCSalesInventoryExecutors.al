// The dispatcher locks the reviewed job first. Keep document creation, the audit
// revision and the scheduler's child insert within that same BC transaction.
codeunit 50510 "GC Sales Stage Executor"
{
    Access = Internal;

    [CommitBehavior(CommitBehavior::Error)]
    procedure ExecuteSalesJob(var JobRec: Record "GC Agent Job")
    var
        Header: Record "Sales Header";
        Customer: Record Customer;
        Plan, LinePlan, Handover: JsonObject;
        Lines, Shortfalls: JsonArray;
        LineToken: JsonToken;
        Demand: Dictionary of [Code[20], Decimal];
        OrderTotal, CreditShortfall: Decimal;
        LineNo: Integer;
        Payload: Text;
    begin
        JobRec.TestField(Module, JobRec.Module::Sales);
        JobRec.TestField(Status, JobRec.Status::PendingReview);
        JobRec.CalcFields("Execution Plan JSON");
        Plan.ReadFrom(JobRec.ReadBlobText(JobRec.FieldNo("Execution Plan JSON")));
        Lines := Plan.GetArray('lines');
        if Lines.Count() = 0 then
            Error('A sales plan requires at least one item line.');
        foreach LineToken in Lines do begin
            LinePlan := LineToken.AsObject();
            if (LinePlan.GetDecimal('quantity') <= 0) or (LinePlan.GetDecimal('unitPrice') < 0) then
                Error('Sales quantities must be positive and unit prices nonnegative.');
            OrderTotal += LinePlan.GetDecimal('quantity') * LinePlan.GetDecimal('unitPrice');
        end;

        // Credit may change between worker analysis and approval. Give the reviewer
        // a durable intervention and create no order if the live gate now applies.
        Customer.Get(Plan.GetText('customerNo'));
        Customer.CalcFields("Balance (LCY)");
        if Customer."Credit Limit (LCY)" > 0 then
            CreditShortfall := OrderTotal - (Customer."Credit Limit (LCY)" - Customer."Balance (LCY)");
        if CreditShortfall < 0 then
            CreditShortfall := 0;
        if (JobRec."Human Override Note".Trim() = '') and
           ((Customer.Blocked <> Customer.Blocked::" ") or (CreditShortfall > 0)) then begin
            JobRec."Requires Compliance Gate" := true;
            JobRec.Status := JobRec.Status::InterventionRequired;
            JobRec."Agent Reasoning" := CopyStr(StrSubstNo('Credit check at approval: customer block "%1", order %2 LCY, credit shortfall %3 LCY.',
                Customer.Blocked, OrderTotal, CreditShortfall), 1, MaxStrLen(JobRec."Agent Reasoning"));
            JobRec.Modify(true);
            exit;
        end;

        Header.Init();
        Header.SetHideValidationDialog(true);
        Header."Document Type" := Header."Document Type"::Order;
        Header.Insert(true);
        Header.Validate("Sell-to Customer No.", Customer."No.");
        // Stage 2 quotes in local currency and base units, matching the credit and stock lookups.
        if Header."Currency Code" <> '' then
            Header.Validate("Currency Code", '');
        Header.Validate("External Document No.", Plan.GetText('externalDocumentNo'));
        Header.Modify(true);

        foreach LineToken in Lines do begin
            LineNo += 10000;
            InsertItemLine(Header, LineNo, LineToken.AsObject(), Demand);
        end;
        CollectShortfalls(Demand, Shortfalls);
        JobRec."Created BC Document No." := Header."No.";
        JobRec.Status := JobRec.Status::Executed;
        JobRec.Modify(true);
        if Shortfalls.Count() = 0 then
            exit;

        Handover.Add('triggerOrderNo', Header."No.");
        Handover.Add('customerNo', Customer."No.");
        Handover.Add('shortfallLines', Shortfalls);
        Handover.WriteTo(Payload);
        // Insert(true) fires 50501 -> CreateTask. Once this approval commits, 50502
        // claims the child, commits Processing, then POSTs /webhook/erp-job. The
        // Inventory job points to the Sales SystemId and inherits its root in OnInsert.
        JobRec.CreateChildJob(Enum::"GC ERP Module"::Inventory, 'Auto-Replenishment for Sales Order ' + Header."No.", Header."No.", Payload);
    end;

    // Selecting the item loads BC defaults. Quantity can reprice volume breaks.
    // Validate the negotiated Unit Price last so neither trigger can overwrite it.
    local procedure InsertItemLine(Header: Record "Sales Header"; LineNo: Integer; Plan: JsonObject; var Demand: Dictionary of [Code[20], Decimal])
    var
        Line: Record "Sales Line";
        Item: Record Item;
        PreviousQty: Decimal;
    begin
        Item.Get(Plan.GetText('itemNo'));
        Item.TestField(Blocked, false);
        Line.Init();
        Line.SetHideValidationDialog(true);
        Line."Document Type" := Header."Document Type";
        Line."Document No." := Header."No.";
        Line."Line No." := LineNo;
        Line.Validate(Type, Line.Type::Item);
        Line.Validate("No.", Item."No.");
        if Line."Unit of Measure Code" <> Item."Base Unit of Measure" then
            Line.Validate("Unit of Measure Code", Item."Base Unit of Measure");
        Line.Validate(Quantity, Plan.GetDecimal('quantity'));
        Line.Validate("Unit Price", Plan.GetDecimal('unitPrice'));
        Line.Insert(true);
        // Keep individually negotiated lines in the order, but compare total base demand once per item.
        if not Demand.Get(Item."No.", PreviousQty) then
            PreviousQty := 0;
        Demand.Set(Item."No.", PreviousQty + Line."Quantity (Base)");
    end;

    // Compare against posted on-hand stock at approval time. Creating an unposted
    // sales order does not reduce the Inventory FlowField or reserve this quantity.
    local procedure CollectShortfalls(Demand: Dictionary of [Code[20], Decimal]; var Shortfalls: JsonArray)
    var
        Item: Record Item;
        ItemNo: Code[20];
        Qty: Decimal;
        Shortfall: JsonObject;
    begin
        foreach ItemNo in Demand.Keys() do begin
            Item.Get(ItemNo);
            Item.CalcFields(Inventory);
            Qty := Demand.Get(ItemNo);
            if Item.Inventory < Qty then begin
                Clear(Shortfall);
                Shortfall.Add('itemNo', ItemNo);
                Shortfall.Add('description', Item.Description);
                Shortfall.Add('orderedQty', Qty);
                Shortfall.Add('availableStock', Item.Inventory);
                Shortfall.Add('shortfallQty', Qty - Item.Inventory);
                Shortfalls.Add(Shortfall);
            end;
        end;
    end;
}

// Approval issues a planning reference. Vendor selection and RFQs belong to Procurement.
codeunit 50511 "GC Inventory Stage Executor"
{
    Access = Internal;

    // Validate the reviewed handover before making the Inventory revision Executed.
    // A child insertion error rolls back that revision, so retry cannot leave half a chain.
    [CommitBehavior(CommitBehavior::Error)]
    procedure ExecuteInventoryJob(var JobRec: Record "GC Agent Job")
    var
        Item: Record Item;
        Plan, Line: JsonObject;
        Lines: JsonArray;
        Token: JsonToken;
        OrderNo: Code[30];
        Payload: Text;
    begin
        JobRec.TestField(Module, JobRec.Module::Inventory);
        JobRec.TestField(Status, JobRec.Status::PendingReview);
        JobRec.CalcFields("Execution Plan JSON");
        Plan.ReadFrom(JobRec.ReadBlobText(JobRec.FieldNo("Execution Plan JSON")));
        OrderNo := Plan.GetText('triggerOrderNo');
        JobRec.TestField("Source Reference No.", OrderNo);
        Lines := Plan.GetArray('replenishmentLines');
        if (OrderNo = '') or (Lines.Count() = 0) then
            Error('Inventory approval requires an order reference and replenishment lines.');
        foreach Token in Lines do begin
            Line := Token.AsObject();
            if (Line.GetDecimal('recommendedOrderQty') <= 0) or (Line.GetDecimal('estimatedUnitCost') < 0) then
                Error('Invalid replenishment quantity or cost.');
            Item.Get(Line.GetText('itemNo'));
            if Item.Blocked then begin
                JobRec.Status := JobRec.Status::InterventionRequired;
                JobRec."Requires Compliance Gate" := true;
                JobRec."Agent Reasoning" := StrSubstNo('Item %1 was blocked before approval. Resolve the item block before sourcing.', Item."No.");
                JobRec.Modify(true);
                exit;
            end;
        end;

        JobRec."Created BC Document No." := 'INV-PLAN-' + Format(JobRec."Entry No.", 0, 9);
        JobRec.Status := JobRec.Status::Executed;
        JobRec.Modify(true);
        Plan.Add('inventoryPlanNo', JobRec."Created BC Document No.");
        Plan.WriteTo(Payload);
        JobRec.CreateChildJob(Enum::"GC ERP Module"::Procurement, 'Vendor RFQ & Sourcing for ' + OrderNo, OrderNo, Payload);
    end;
}
