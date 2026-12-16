// Numeric ordinals persist in SQL. Append future values without renumbering existing rows.
enum 50500 "GC ERP Module"
{
    Extensible = false;
    value(0; Sales) { Caption = 'Sales'; }
    value(1; Inventory) { Caption = 'Inventory'; }
    value(2; Procurement) { Caption = 'Procurement'; }
    value(3; Finance) { Caption = 'Finance'; }
    value(4; Service) { Caption = 'Service'; }
    value(5; Executive) { Caption = 'Executive'; }
}

// One shared state vocabulary governs scheduler, worker and human review transitions.
enum 50501 "GC Agent Job Status"
{
    Extensible = false;
    value(0; Queued) { Caption = 'Queued'; }
    value(1; Processing) { Caption = 'Processing'; }
    value(2; InterventionRequired) { Caption = 'InterventionRequired'; }
    value(3; PendingReview) { Caption = 'PendingReview'; }
    value(4; Executed) { Caption = 'Executed'; }
    value(5; Rejected) { Caption = 'Rejected'; }
    value(6; Failed) { Caption = 'Failed'; }
}
