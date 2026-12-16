// SystemId is the immutable OData v4 key. Service display numbers and G/L entry
// numbers remain human-facing fields while API URLs stay stable after edits.
page 50540 "GC ERP Service Order API"
{
    PageType = API;
    APIPublisher = 'greencom';
    APIGroup = 'autonomousErp';
    APIVersion = 'v1.0';
    EntityName = 'serviceOrder';
    EntitySetName = 'serviceOrders';
    SourceTable = "Service Header";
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
                field(customerNo; Rec."Customer No.") { }
                field(name; Rec.Name) { }
                field(description; Rec.Description) { }
                field(orderDate; Rec."Order Date") { }
                field(status; Rec.Status) { }
                field(priority; Rec.Priority) { }
            }
        }
    }

    trigger OnOpenPage()
    begin
        Rec.ReadIsolation := IsolationLevel::ReadCommitted;
    end;
}

// SystemId avoids exposing the composite document/line key in OData URLs.
page 50541 "GC ERP Service Line API"
{
    PageType = API;
    APIPublisher = 'greencom';
    APIGroup = 'autonomousErp';
    APIVersion = 'v1.0';
    EntityName = 'serviceLine';
    EntitySetName = 'serviceLines';
    SourceTable = "Service Line";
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
                field(type; Rec.Type) { }
                field(no; Rec."No.") { }
                field(description; Rec.Description) { }
                field(quantity; Rec.Quantity) { }
                field(unitPrice; Rec."Unit Price") { }
                field(lineAmount; Rec."Line Amount") { }
            }
        }
    }

    trigger OnOpenPage()
    begin
        Rec.ReadIsolation := IsolationLevel::ReadCommitted;
    end;
}

// SystemId keeps resource identity independent of the technician's editable code.
page 50542 "GC ERP Resource API"
{
    PageType = API;
    APIPublisher = 'greencom';
    APIGroup = 'autonomousErp';
    APIVersion = 'v1.0';
    EntityName = 'resource';
    EntitySetName = 'resources';
    SourceTable = Resource;
    ODataKeyFields = SystemId;
    DelayedInsert = true;

    layout
    {
        area(Content)
        {
            repeater(Rows)
            {
                field(id; Rec.SystemId) { }
                field(no; Rec."No.") { }
                field(name; Rec.Name) { }
                field(baseUnitOfMeasure; Rec."Base Unit of Measure") { }
                field(unitCost; Rec."Unit Cost") { }
                field(unitPrice; Rec."Unit Price") { }
                field(blocked; Rec.Blocked) { }
            }
        }
    }

    trigger OnOpenPage()
    begin
        Rec.ReadIsolation := IsolationLevel::ReadCommitted;
    end;
}

// SystemId gives every ledger entry a stable URL even when entry numbering is reseeded.
page 50543 "GC ERP GL Entry API"
{
    PageType = API;
    APIPublisher = 'greencom';
    APIGroup = 'autonomousErp';
    APIVersion = 'v1.0';
    EntityName = 'glEntry';
    EntitySetName = 'glEntries';
    SourceTable = "G/L Entry";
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
                field(entryNo; Rec."Entry No.") { }
                field(glAccountNo; Rec."G/L Account No.") { }
                field(glAccountName; Rec."G/L Account Name") { }
                field(postingDate; Rec."Posting Date") { }
                field(documentType; Rec."Document Type") { }
                field(documentNo; Rec."Document No.") { }
                field(description; Rec.Description) { }
                field(amount; Rec.Amount) { }
            }
        }
    }

    trigger OnOpenPage()
    begin
        Rec.ReadIsolation := IsolationLevel::ReadCommitted;
    end;
}
