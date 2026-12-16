# Stage 4 live acceptance. This creates unposted Finance documents only.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$VendorNo,
    [Parameter(Mandatory)][string]$PurchaseOrderNo,
    [Parameter(Mandatory)][string]$ItemNo,
    [Parameter(Mandatory)][string]$CustomerNo,
    [Parameter(Mandatory)][string]$PaymentReference,
    [Parameter(Mandatory)][decimal]$PaymentAmountKes
)
$ErrorActionPreference = 'Stop'
$worker = 'http://127.0.0.1:8040'
$health = Invoke-RestMethod "$worker/api/health"
if (!$health.bcConnected -or $health.companyName -ne 'Greencom Enterprise Ltd') { throw 'Unexpected company or unavailable BC280.' }

# The invoice sample uses an explicit CU token. Replace the values below with a
# supplier invoice whose quantities and costs match posted receipts exactly.
$invoice = @{
    taskType = 'Invoice3WayMatch'
    vendorNo = $VendorNo
    poNo = $PurchaseOrderNo
    vendorInvoiceNo = 'S4-' + ([guid]::NewGuid().ToString('N')).Substring(0, 20)
    etimsCuNo = 'CU-' + ([guid]::NewGuid().ToString('N')).Substring(0, 16)
    lines = @(@{ itemNo = $ItemNo; quantity = 1; unitCost = 0 })
}
$po = Invoke-RestMethod "http://localhost:7048/BC280/api/greencom/autonomousErp/v1.0/companies($($health.companyId))/purchaseOrders?`$filter=no eq '$PurchaseOrderNo'" -UseDefaultCredentials
$poLine = Invoke-RestMethod "http://localhost:7048/BC280/api/greencom/autonomousErp/v1.0/companies($($health.companyId))/purchaseLines?`$filter=documentNo eq '$PurchaseOrderNo' and no eq '$ItemNo'" -UseDefaultCredentials
if (@($poLine.value).Count -ne 1) { throw 'The selected PO/item line was not found.' }
$invoice.lines[0].quantity = [decimal]$poLine.value[0].quantity
$invoice.lines[0].unitCost = [decimal]$poLine.value[0].directUnitCost
$invoiceJob = Invoke-RestMethod "$worker/api/modules/finance/submit-invoice" -Method Post -ContentType 'application/json' -Body ($invoice | ConvertTo-Json -Depth 8)
Write-Host "Finance invoice job $($invoiceJob.id)"

# The statement route is intentionally separate, so a reviewer can approve the
# invoice and Treasury journal independently.
$statement = @{ taskType = 'TreasuryRecon'; payments = @(@{
    transactionRef = $PaymentReference; customerNo = $CustomerNo; amountKes = $PaymentAmountKes; paymentDate = (Get-Date -Format 'yyyy-MM-dd')
}) } | ConvertTo-Json -Depth 8
$treasuryJob = Invoke-RestMethod "$worker/api/modules/finance/reconcile-payments" -Method Post -ContentType 'application/json' -Body $statement
Write-Host "Treasury job $($treasuryJob.id)"
Write-Host 'Both jobs are queued. Review eTIMS, 3-way match, FIFO allocations and journal balance in the Command Center before approving.'
