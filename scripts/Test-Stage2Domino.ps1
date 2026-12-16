# Run after F5 against deliberately chosen acceptance records. This creates one
# real, unposted Sales Order, approves its Inventory plan, and leaves Procurement for Stage 3.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$CustomerNo,
    [Parameter(Mandatory)][string]$ItemNo,
    [Parameter(Mandatory)][ValidateRange(0, 999999999)][decimal]$UnitPrice
)
$ErrorActionPreference = 'Stop'
$worker = 'http://127.0.0.1:8040'
$health = Invoke-RestMethod "$worker/api/health"
if (!$health.bcConnected -or $health.companyName -ne 'Greencom Enterprise Ltd') {
    throw 'The worker must be connected to Greencom Enterprise Ltd before this acceptance run.'
}
$company = "http://localhost:7048/BC280/api/greencom/autonomousErp/v1.0/companies($($health.companyId))"

# Keep OData filter literals valid for real BC document numbers containing apostrophes.
function Read-Rows([string]$Entity, [string]$Filter) {
    $uri = "$company/$Entity" + '?$filter=' + [uri]::EscapeDataString($Filter)
    do {
        $page = Invoke-RestMethod -Uri $uri -UseDefaultCredentials
        $page.value
        $uri = $page.'@odata.nextLink'
    } while ($uri)
}

# Filter by the unique root on every poll so another operator's newer jobs cannot
# be mistaken for this chain. Include the BC reason when human input is required.
function Wait-Job([string]$Module, [string[]]$Statuses) {
    $deadline = (Get-Date).AddMinutes(3)
    do {
        $rows = @(Read-Rows 'agentJobs' "rootCorrelationId eq $rootId" | Where-Object module -eq $Module)
        if ($rows.Count -gt 1) { throw "Duplicate $Module jobs for root $rootId." }
        if ($rows.Count -eq 1) {
            $row = $rows[0]
            if ($row.status -in $Statuses) { return $row }
            if ($row.status -in @('Failed', 'Rejected', 'InterventionRequired')) {
                throw "$Module reached $($row.status). $($row.agentReasoning) $($row.errorMessage)"
            }
        }
        Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $deadline)
    throw "Timed out waiting for $Module under root $rootId. Inspect the BC Command Center."
}

$customerKey = $CustomerNo.Replace("'", "''")
$itemKey = $ItemNo.Replace("'", "''")
$customers = @(Read-Rows 'customers' "no eq '$customerKey'")
$items = @(Read-Rows 'items' "no eq '$itemKey'")
if ($customers.Count -ne 1 -or $items.Count -ne 1) { throw 'Select an existing acceptance customer and item.' }
$customer = $customers[0]
$item = $items[0]
if (([string]$customer.blocked).Trim() -notin @('', '_x0020_') -or $item.blocked) { throw 'Select unblocked acceptance records.' }
# One base unit above current stock exercises the Inventory branch yet needs no stock adjustment.
$qty = [Math]::Max([decimal]0, [decimal]$item.inventory) + 1
if ($customer.creditLimitLcy -gt 0 -and ($qty * $UnitPrice) -gt ([decimal]$customer.creditLimitLcy - [decimal]$customer.balanceLcy)) {
    throw 'The acceptance order would require a credit override. Select a suitable acceptance customer or item.'
}
$externalRef = 'ST2-' + ([guid]::NewGuid().ToString('N')).Substring(0, 20)
$body = @{
    customerNo = $CustomerNo
    externalDocumentNo = $externalRef
    lines = @(@{ itemNo = $ItemNo; quantity = $qty; unitPrice = $UnitPrice })
} | ConvertTo-Json -Depth 4
$created = Invoke-RestMethod "$worker/api/modules/sales/request" -Method Post -ContentType 'application/json' -Body $body
$rootId = ([guid]$created.id).ToString()
Write-Host "Sales acceptance root $rootId, external reference $externalRef"
$sales = Wait-Job 'Sales' @('PendingReview')
if ($sales.id -ne $rootId -or $sales.rootCorrelationId -ne $rootId -or $sales.chainDepth -ne 0) { throw 'Invalid Sales root.' }
Invoke-RestMethod "$worker/api/jobs/$rootId/approve" -Method Post | Out-Null
$sales = Wait-Job 'Sales' @('Executed')
$orderKey = $sales.createdBcDocumentNo.Replace("'", "''")
$order = @(Read-Rows 'salesOrders' "no eq '$orderKey'")
$lines = @(Read-Rows 'salesLines' "documentNo eq '$orderKey' and no eq '$itemKey'")
if ($order.Count -ne 1 -or $order[0].externalDocumentNo -ne $externalRef -or $lines.Count -ne 1 -or
    [decimal]$lines[0].unitPrice -ne $UnitPrice -or [decimal]$lines[0].quantity -ne $qty) {
    throw "Order $orderKey does not match the reviewed request."
}
$inventory = Wait-Job 'Inventory' @('PendingReview')
if ($inventory.parentJobId -ne $rootId -or $inventory.rootCorrelationId -ne $rootId -or
    $inventory.chainDepth -ne 1 -or $inventory.sourceReferenceNo -ne $sales.createdBcDocumentNo) { throw 'Invalid Inventory lineage.' }
Invoke-RestMethod "$worker/api/jobs/$($inventory.id)/approve" -Method Post | Out-Null
$inventory = Wait-Job 'Inventory' @('Executed')
if ($inventory.createdBcDocumentNo -ne "INV-PLAN-$($inventory.entryNo)") { throw 'Invalid Inventory plan reference.' }
$procurement = Wait-Job 'Procurement' @('Queued','Processing','PendingReview','InterventionRequired')
if ($procurement.parentJobId -ne $inventory.id -or $procurement.rootCorrelationId -ne $rootId -or
    $procurement.chainDepth -ne 2 -or $procurement.sourceReferenceNo -ne $sales.createdBcDocumentNo) { throw 'Invalid Procurement lineage.' }
$handover = $procurement.inboundPayloadJson | ConvertFrom-Json
if ($handover.inventoryPlanNo -ne $inventory.createdBcDocumentNo -or $handover.triggerOrderNo -ne $sales.createdBcDocumentNo -or
    $handover.replenishmentLines.Count -lt 1) { throw 'Incomplete Procurement handover.' }
@($sales, $inventory, $procurement) |
    Select-Object module, status, id, parentJobId, rootCorrelationId, chainDepth, createdBcDocumentNo |
    Format-Table -AutoSize
