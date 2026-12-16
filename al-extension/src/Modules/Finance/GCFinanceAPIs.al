// SystemId gives each finance API one immutable OData v4 route. Receipt, invoice,
// ledger and journal business keys can be reused or composite without changing URLs.
page 50530 "GC ERP Purch Rcpt Header API"
{
    PageType = API;
    APIPublisher = 'greencom';
    APIGroup = 'autonomousErp';
    APIVersion = 'v1.0';
    EntityName = 'purchaseReceipt';
    EntitySetName = 'purchaseReceipts';
    SourceTable = "Purch. Rcpt. Header";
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
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(no; Rec."No.") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(buyFromVendorNo; Rec."Buy-from Vendor No.") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(buyFromVendorName; Rec."Buy-from Vendor Name") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(orderNo; Rec."Order No.") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(postingDate; Rec."Posting Date") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(vendorShipmentNo; Rec."Vendor Shipment No.") { }
            }
        }
    }

    trigger OnOpenPage()
    begin
        Rec.ReadIsolation := IsolationLevel::ReadCommitted;
    end;
}

// SystemId gives each finance API one immutable OData v4 route. Receipt, invoice,
// ledger and journal business keys can be reused or composite without changing URLs.
page 50531 "GC ERP Purch Rcpt Line API"
{
    PageType = API;
    APIPublisher = 'greencom';
    APIGroup = 'autonomousErp';
    APIVersion = 'v1.0';
    EntityName = 'purchaseReceiptLine';
    EntitySetName = 'purchaseReceiptLines';
    SourceTable = "Purch. Rcpt. Line";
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
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(documentNo; Rec."Document No.") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(lineNo; Rec."Line No.") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(orderNo; Rec."Order No.") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(orderLineNo; Rec."Order Line No.") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(type; Rec."Type") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(no; Rec."No.") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(description; Rec."Description") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(quantity; Rec."Quantity") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(unitCostLcy; Rec."Unit Cost (LCY)") { }
            }
        }
    }

    trigger OnOpenPage()
    begin
        Rec.ReadIsolation := IsolationLevel::ReadCommitted;
    end;
}

// SystemId gives each finance API one immutable OData v4 route. Receipt, invoice,
// ledger and journal business keys can be reused or composite without changing URLs.
page 50532 "GC ERP Purchase Invoice API"
{
    PageType = API;
    APIPublisher = 'greencom';
    APIGroup = 'autonomousErp';
    APIVersion = 'v1.0';
    EntityName = 'purchaseInvoice';
    EntitySetName = 'purchaseInvoices';
    SourceTable = "Purchase Header";
    SourceTableView = where("Document Type" = const(Invoice));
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
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(no; Rec."No.") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(buyFromVendorNo; Rec."Buy-from Vendor No.") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(buyFromVendorName; Rec."Buy-from Vendor Name") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(vendorInvoiceNo; Rec."Vendor Invoice No.") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(postingDate; Rec."Posting Date") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(status; Rec."Status") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(amountIncludingVat; Rec."Amount Including VAT") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(yourReference; Rec."Your Reference") { }
            }
        }
    }

    trigger OnOpenPage()
    begin
        Rec.ReadIsolation := IsolationLevel::ReadCommitted;
    end;
}

// SystemId gives each finance API one immutable OData v4 route. Receipt, invoice,
// ledger and journal business keys can be reused or composite without changing URLs.
page 50533 "GC ERP Cust Ledger API"
{
    PageType = API;
    APIPublisher = 'greencom';
    APIGroup = 'autonomousErp';
    APIVersion = 'v1.0';
    EntityName = 'customerLedgerEntry';
    EntitySetName = 'customerLedgerEntries';
    SourceTable = "Cust. Ledger Entry";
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
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(entryNo; Rec."Entry No.") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(customerNo; Rec."Customer No.") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(customerName; Rec."Customer Name") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(postingDate; Rec."Posting Date") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(documentType; Rec."Document Type") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(documentNo; Rec."Document No.") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(description; Rec."Description") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(amountLcy; Rec."Amount (LCY)") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(remainingAmtLcy; Rec."Remaining Amt. (LCY)") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(open; Rec."Open") { }
            }
        }
    }

    trigger OnOpenPage()
    begin
        Rec.ReadIsolation := IsolationLevel::ReadCommitted;
    end;
}

// SystemId gives each finance API one immutable OData v4 route. Receipt, invoice,
// ledger and journal business keys can be reused or composite without changing URLs.
page 50534 "GC ERP Gen Journal Line API"
{
    PageType = API;
    APIPublisher = 'greencom';
    APIGroup = 'autonomousErp';
    APIVersion = 'v1.0';
    EntityName = 'genJournalLine';
    EntitySetName = 'genJournalLines';
    SourceTable = "Gen. Journal Line";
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
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(journalTemplateName; Rec."Journal Template Name") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(journalBatchName; Rec."Journal Batch Name") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(lineNo; Rec."Line No.") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(postingDate; Rec."Posting Date") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(documentType; Rec."Document Type") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(accountType; Rec."Account Type") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(accountNo; Rec."Account No.") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(description; Rec."Description") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(amount; Rec."Amount") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(appliesToDocType; Rec."Applies-to Doc. Type") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(appliesToDocNo; Rec."Applies-to Doc. No.") { }
                // Expose the native BC field so finance comparisons use committed ledger values.
                field(externalDocumentNo; Rec."External Document No.") { }
            }
        }
    }

    trigger OnOpenPage()
    begin
        Rec.ReadIsolation := IsolationLevel::ReadCommitted;
    end;
}
