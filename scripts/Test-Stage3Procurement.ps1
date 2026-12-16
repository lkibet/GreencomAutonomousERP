# Creates one real unposted acceptance PO. Supply a designated vendor and either
# an item for a standalone RFQ or an existing Inventory-spawned Procurement job.
[CmdletBinding(DefaultParameterSetName = 'Standalone')]
param(
    [Parameter(Mandatory)][string]$VendorNo,
    [Parameter(Mandatory, ParameterSetName = 'Standalone')][string]$ItemNo,
    [Parameter(ParameterSetName = 'Standalone')][decimal]$Quantity = 1,
    [Parameter(Mandatory, ParameterSetName = 'Linked')][guid]$ProcurementJobId
)
$ErrorActionPreference = 'Stop'
$worker = 'http://127.0.0.1:8040'
$health = Invoke-RestMethod "$worker/api/health"
if (!$health.bcConnected -or $health.companyName -ne 'Greencom Enterprise Ltd') { throw 'Unexpected company or unavailable BC280.' }
$company = "http://localhost:7048/BC280/api/greencom/autonomousErp/v1.0/companies($($health.companyId))"
$intake = "$worker/api/modules/procurement/submit-bids"

function Read-SelectedRows([string]$entity, [string]$field, [string]$code) {
    # Quoted business numbers may contain apostrophes. Keep each literal in its OData filter.
    $filter = "$field eq '" + $code.Replace("'", "''") + "'"
    $uri = "$company/$entity" + '?$filter=' + [uri]::EscapeDataString($filter)
    do {
        $page = Invoke-RestMethod $uri -UseDefaultCredentials
        $page.value
        $uri = $page.'@odata.nextLink'
    } while ($uri)
}
function Read-ProcurementJob([guid]$id) {
    Invoke-RestMethod "$company/agentJobs($id)" -UseDefaultCredentials
}
function Wait-ProcurementStatus([guid]$id, [string]$expected) {
    $deadline = (Get-Date).AddMinutes(3)
    do {
        $job = Read-ProcurementJob $id
        if ($job.status -eq $expected) { return $job }
        if ($job.status -notin @('Queued', 'Processing')) {
            throw "Job $id reached $($job.status). $($job.agentReasoning) $($job.errorMessage)"
        }
        Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $deadline)
    throw "Timed out waiting for $id to reach $expected."
}

$vendors = @(Read-SelectedRows 'vendors' 'no' $VendorNo)
if ($vendors.Count -ne 1 -or ([string]$vendors[0].blocked).Trim() -notin @('', '_x0020_')) { throw 'Select an unblocked acceptance vendor.' }
$ref = 'S3-' + ([guid]::NewGuid().ToString('N')).Substring(0, 20)
if ($PSCmdlet.ParameterSetName -eq 'Standalone') {
    if ($Quantity -le 0) { throw 'Enter a positive base-unit quantity.' }
    $request = @{referenceNo=$ref; replenishmentLines=@(@{itemNo=$ItemNo; recommendedOrderQty=$Quantity})}
    $created = Invoke-RestMethod $intake -Method Post -ContentType 'application/json' -Body ($request | ConvertTo-Json -Depth 6)
    $ProcurementJobId = [guid]$created.id
}
Write-Host "Procurement acceptance job $ProcurementJobId"
$before = Wait-ProcurementStatus $ProcurementJobId 'InterventionRequired'
if ($before.module -ne 'Procurement') { throw 'Select a Procurement RFQ.' }
$inbound = $before.inboundPayloadJson | ConvertFrom-Json
if (@($inbound.vendorBids | Where-Object { $_ }).Count -gt 0 -or !$inbound.replenishmentLines) { throw 'Select an open, unquoted acceptance RFQ.' }
if ($PSCmdlet.ParameterSetName -eq 'Linked') {
    $parent = Read-ProcurementJob $before.parentJobId
    $root = Read-ProcurementJob $before.rootCorrelationId
    if ($before.chainDepth -ne 2 -or $parent.module -ne 'Inventory' -or $parent.chainDepth -ne 1 -or
        $root.module -ne 'Sales' -or $root.chainDepth -ne 0 -or $parent.parentJobId -ne $root.id -or
        $parent.rootCorrelationId -ne $root.id) { throw 'Unexpected Sales or Inventory ancestry.' }
} elseif ($before.chainDepth -ne 0 -or $before.rootCorrelationId -ne $before.id) { throw 'Unexpected standalone root.' }

# Deliberately quote 1% below the live historical rate. Seeing this rate on the PO
# checks that BC preserved the supplier cost through item and quantity validation.
$quoted = @(foreach ($demand in $inbound.replenishmentLines) {
    $items = @(Read-SelectedRows 'items' 'no' $demand.itemNo)
    if ($items.Count -ne 1 -or $items[0].blocked -or [decimal]$items[0].lastDirectCost -le 0) {
        throw "Item $($demand.itemNo) must exist, be unblocked, and have a positive historical cost for this test."
    }
    $cost = [Math]::Round(([decimal]$items[0].lastDirectCost * [decimal]'0.99'), 5)
    @{itemNo=$demand.itemNo; quantity=[decimal]$demand.recommendedOrderQty; quotedUnitCost=$cost}
})
$submission = @{parentProcurementJobId=$ProcurementJobId.ToString(); yourReference=$ref
                vendorBids=@(@{vendorNo=$VendorNo; leadTimeDays=3; lines=$quoted})}
$resumed = Invoke-RestMethod $intake -Method Post -ContentType 'application/json' -Body ($submission | ConvertTo-Json -Depth 8)
if ($resumed.id -ne $before.id) { throw 'Bid submission changed the job identity.' }
$review = Wait-ProcurementStatus $ProcurementJobId 'PendingReview'
$plan = $review.executionPlanJson | ConvertFrom-Json
if ($plan.winningVendorNo -ne $VendorNo -or $review.requiresComplianceGate -or $plan.lines.Count -ne $quoted.Count) {
    throw 'Review the vendor matrix in BC before approving.'
}
foreach ($line in $quoted) {
    $planned = @($plan.lines | Where-Object itemNo -eq $line.itemNo)
    if ($planned.Count -ne 1 -or [decimal]$planned[0].directUnitCost -ne $line.quotedUnitCost -or
        [decimal]$planned[0].quantity -ne $line.quantity) { throw 'Staged plan differs from the acceptance quote.' }
}
Invoke-RestMethod "$worker/api/jobs/$ProcurementJobId/approve" -Method Post | Out-Null
$done = Wait-ProcurementStatus $ProcurementJobId 'Executed'
if ($done.rootCorrelationId -ne $before.rootCorrelationId -or $done.parentJobId -ne $before.parentJobId -or
    $done.chainDepth -ne $before.chainDepth) { throw 'Procurement ancestry changed.' }
$headers = @(Read-SelectedRows 'purchaseOrders' 'no' $done.createdBcDocumentNo)
$lines = @(Read-SelectedRows 'purchaseLines' 'documentNo' $done.createdBcDocumentNo)
if ($headers.Count -ne 1 -or $headers[0].buyFromVendorNo -ne $VendorNo -or $headers[0].yourReference -ne $ref -or
    $lines.Count -ne $quoted.Count) { throw 'Purchase Order header or line count differs from the award.' }
foreach ($line in $quoted) {
    $saved = @($lines | Where-Object no -eq $line.itemNo)
    if ($saved.Count -ne 1 -or [decimal]$saved[0].directUnitCost -ne $line.quotedUnitCost -or
        [decimal]$saved[0].quantity -ne $line.quantity -or [decimal]$saved[0].quantityReceived -ne 0) {
        throw "Unexpected cost, quantity or receipt for $($line.itemNo)."
    }
}
$done | Select-Object id, status, createdBcDocumentNo, parentJobId, rootCorrelationId, chainDepth
