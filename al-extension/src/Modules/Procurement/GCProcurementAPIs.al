// The vendor projection uses SystemId so OData URLs survive renames and do not
// depend on composite document keys. The supplier portal reads the BC company record.
page 50520 "GC ERP Vendor API"
{
    PageType = API;
    APIPublisher = 'greencom';
    APIGroup = 'autonomousErp';
    APIVersion = 'v1.0';
    EntityName = 'vendor';
    EntitySetName = 'vendors';
    SourceTable = "Vendor";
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
                field(id; Rec.SystemId) { }
                field(no; Rec."No.") { }
                field(name; Rec."Name") { }
                field(address; Rec."Address") { }
                field(city; Rec."City") { }
                field(phoneNo; Rec."Phone No.") { }
                field(email; Rec."E-Mail") { }
                field(vatRegistrationNo; Rec."VAT Registration No.") { }
                field(paymentTermsCode; Rec."Payment Terms Code") { }
                field(balanceLcy; Rec."Balance (LCY)") { }
                field(blocked; Rec."Blocked") { }
            }
        }
    }

    // Read committed BC evidence when evaluating a supplier or verifying an approved PO.
    trigger OnOpenPage()
    begin
        Rec.ReadIsolation := IsolationLevel::ReadCommitted;
        Rec.SetAutoCalcFields("Balance (LCY)");
    end;
}

// The purchase order projection uses SystemId so OData URLs survive renames and do not
// depend on composite document keys. The supplier portal reads the BC company record.
page 50521 "GC ERP Purchase Order API"
{
    PageType = API;
    APIPublisher = 'greencom';
    APIGroup = 'autonomousErp';
    APIVersion = 'v1.0';
    EntityName = 'purchaseOrder';
    EntitySetName = 'purchaseOrders';
    SourceTable = "Purchase Header";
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
                field(id; Rec.SystemId) { }
                field(no; Rec."No.") { }
                field(buyFromVendorNo; Rec."Buy-from Vendor No.") { }
                field(buyFromVendorName; Rec."Buy-from Vendor Name") { }
                field(orderDate; Rec."Order Date") { }
                field(status; Rec."Status") { }
                field(amountIncludingVat; Rec."Amount Including VAT") { }
                field(yourReference; Rec."Your Reference") { }
            }
        }
    }

    // Read committed BC evidence when evaluating a supplier or verifying an approved PO.
    trigger OnOpenPage()
    begin
        Rec.ReadIsolation := IsolationLevel::ReadCommitted;
        Rec.SetAutoCalcFields("Amount Including VAT");
    end;
}

// The purchase line projection uses SystemId so OData URLs survive renames and do not
// depend on composite document keys. The supplier portal reads the BC company record.
page 50522 "GC ERP Purchase Line API"
{
    PageType = API;
    APIPublisher = 'greencom';
    APIGroup = 'autonomousErp';
    APIVersion = 'v1.0';
    EntityName = 'purchaseLine';
    EntitySetName = 'purchaseLines';
    SourceTable = "Purchase Line";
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
                field(id; Rec.SystemId) { }
                field(documentNo; Rec."Document No.") { }
                field(lineNo; Rec."Line No.") { }
                field(type; Rec."Type") { }
                field(no; Rec."No.") { }
                field(description; Rec."Description") { }
                field(quantity; Rec."Quantity") { }
                field(quantityReceived; Rec."Quantity Received") { }
                field(directUnitCost; Rec."Direct Unit Cost") { }
                field(lineAmount; Rec."Line Amount") { }
            }
        }
    }

    // Read committed BC evidence when evaluating a supplier or verifying an approved PO.
    trigger OnOpenPage()
    begin
        Rec.ReadIsolation := IsolationLevel::ReadCommitted;
    end;
}
