// Company-scoped, read-only customer projection. SystemId makes the OData v4
// URL independent of mutable business numbers and compound document/line keys.
page 50510 "GC ERP Customer API"
{
    PageType = API;
    APIPublisher = 'greencom';
    APIGroup = 'autonomousErp';
    APIVersion = 'v1.0';
    EntityName = 'customer';
    EntitySetName = 'customers';
    SourceTable = "Customer";
    ODataKeyFields = SystemId;
    DelayedInsert = true;
    Editable = true;
    InsertAllowed = true;
    ModifyAllowed = true;
    DeleteAllowed = false;

    layout
    {
        area(Content)
        {
            repeater(Rows)
            {
                // The immutable company-scoped API key also survives a business-key rename.
                field(id; Rec.SystemId) { }
                // Business key accepted by the order plan.
                field(no; Rec."No.") { }
                // Distinguishes customers during lookup.
                field(name; Rec."Name") { }
                // Supplies the customer address for operator lookup.
                field(address; Rec."Address") { }
                // Disambiguates customers with similar names.
                field(city; Rec."City") { }
                // BC owns the customer contact details.
                field(phoneNo; Rec."Phone No.") { }
                // Read the active contact address from the customer card.
                field(email; Rec."E-Mail") { }
                // A positive limit enables the LCY credit gate.
                field(creditLimitLcy; Rec."Credit Limit (LCY)") { }
                // Calculate the outstanding LCY balance from ledger entries.
                field(balanceLcy; Rec."Balance (LCY)") { }
                // Expose the native block level for compliance review.
                field(blocked; Rec."Blocked") { }
                // BC supplies the terms used when a header validates the customer.
                field(paymentTermsCode; Rec."Payment Terms Code") { }
            }
        }
    }

    // Agent decisions must be based on committed operational data. BC calculates the selected FlowFields from their ledger or line sources.
    trigger OnOpenPage()
    begin
        Rec.ReadIsolation := IsolationLevel::ReadCommitted;
        Rec.SetAutoCalcFields("Balance (LCY)");
    end;
}

// Company-scoped, read-only item projection. SystemId makes the OData v4
// URL independent of mutable business numbers and compound document/line keys.
page 50511 "GC ERP Item API"
{
    PageType = API;
    APIPublisher = 'greencom';
    APIGroup = 'autonomousErp';
    APIVersion = 'v1.0';
    EntityName = 'item';
    EntitySetName = 'items';
    SourceTable = "Item";
    ODataKeyFields = SystemId;
    DelayedInsert = true;
    Editable = true;
    InsertAllowed = true;
    ModifyAllowed = true;
    DeleteAllowed = false;

    layout
    {
        area(Content)
        {
            repeater(Rows)
            {
                // The immutable company-scoped API key also survives a business-key rename.
                field(id; Rec.SystemId) { }
                // Order and replenishment plans reference the item code.
                field(no; Rec."No.") { }
                // Include the item name with shortfall lines.
                field(description; Rec."Description") { }
                // Demand and inventory are compared in base units.
                field(baseUnitOfMeasure; Rec."Base Unit of Measure") { }
                // Catalog pricing is the reference for negotiated quotes.
                field(unitPrice; Rec."Unit Price") { }
                // Cost planning uses the latest item-card cost in LCY.
                field(lastDirectCost; Rec."Last Direct Cost") { }
                // The ledger FlowField supplies company-wide on-hand quantity.
                field(inventory; Rec."Inventory") { }
                // Used when rebuilding stock after a shortfall.
                field(reorderPoint; Rec."Reorder Point") { }
                // Record the planning maximum alongside the recommendation.
                field(maximumInventory; Rec."Maximum Inventory") { }
                // Blocked stock requires intervention before sourcing.
                field(blocked; Rec."Blocked") { }
            }
        }
    }

    // Agent decisions must be based on committed operational data. BC calculates the selected FlowFields from their ledger or line sources.
    trigger OnOpenPage()
    begin
        Rec.ReadIsolation := IsolationLevel::ReadCommitted;
        Rec.SetAutoCalcFields(Inventory);
    end;
}

// Company-scoped, read-only sales order projection. SystemId makes the OData v4
// URL independent of mutable business numbers and compound document/line keys.
page 50512 "GC ERP Sales Order API"
{
    PageType = API;
    APIPublisher = 'greencom';
    APIGroup = 'autonomousErp';
    APIVersion = 'v1.0';
    EntityName = 'salesOrder';
    EntitySetName = 'salesOrders';
    SourceTable = "Sales Header";
    SourceTableView = where("Document Type" = const(Order));
    ODataKeyFields = SystemId;
    DelayedInsert = true;
    Editable = false;
    InsertAllowed = false;
    ModifyAllowed = false;
    DeleteAllowed = false;

    layout
    {
        area(Content)
        {
            repeater(Rows)
            {
                // The immutable company-scoped API key also survives a business-key rename.
                field(id; Rec.SystemId) { }
                // The BC number links the order to its originating job.
                field(no; Rec."No.") { }
                // Allows the Sales agent to look up a customer's orders.
                field(sellToCustomerNo; Rec."Sell-to Customer No.") { }
                // Preserve the customer name as recorded on the order.
                field(sellToCustomerName; Rec."Sell-to Customer Name") { }
                // Reports BC's effective order date.
                field(orderDate; Rec."Order Date") { }
                // Shows the native order lifecycle separately from agent status.
                field(status; Rec."Status") { }
                // Expose the amount calculated by BC from its lines.
                field(amountIncludingVat; Rec."Amount Including VAT") { }
                // Correlates the portal reference with the BC order.
                field(externalDocumentNo; Rec."External Document No.") { }
            }
        }
    }

    // Agent decisions must be based on committed operational data. BC calculates the selected FlowFields from their ledger or line sources.
    trigger OnOpenPage()
    begin
        Rec.ReadIsolation := IsolationLevel::ReadCommitted;
        Rec.SetAutoCalcFields("Amount Including VAT");
    end;
}

// Company-scoped, read-only sales line projection. SystemId makes the OData v4
// URL independent of mutable business numbers and compound document/line keys.
page 50513 "GC ERP Sales Line API"
{
    PageType = API;
    APIPublisher = 'greencom';
    APIGroup = 'autonomousErp';
    APIVersion = 'v1.0';
    EntityName = 'salesLine';
    EntitySetName = 'salesLines';
    SourceTable = "Sales Line";
    SourceTableView = where("Document Type" = const(Order));
    ODataKeyFields = SystemId;
    DelayedInsert = true;
    Editable = false;
    InsertAllowed = false;
    ModifyAllowed = false;
    DeleteAllowed = false;

    layout
    {
        area(Content)
        {
            repeater(Rows)
            {
                // The immutable company-scoped API key also survives a business-key rename.
                field(id; Rec.SystemId) { }
                // Use an OData filter to retrieve lines for one order.
                field(documentNo; Rec."Document No.") { }
                // Preserve native ordering inside the document.
                field(lineNo; Rec."Line No.") { }
                // Distinguishes item demand from other sales line types.
                field(type; Rec."Type") { }
                // Identifies the item or account selected on this line.
                field(no; Rec."No.") { }
                // Show the order-specific description.
                field(description; Rec."Description") { }
                // Reports the validated BC quantity.
                field(quantity; Rec."Quantity") { }
                // Allows verification of the final negotiated unit price.
                field(unitPrice; Rec."Unit Price") { }
                // BC calculates the amount after its native discount rules.
                field(lineAmount; Rec."Line Amount") { }
            }
        }
    }

    // Agent decisions must be based on committed operational data.
    trigger OnOpenPage()
    begin
        Rec.ReadIsolation := IsolationLevel::ReadCommitted;
    end;
}
