# Installation, Configuration, and Operations Runbook

## Prerequisites

- Windows Server or Windows 11 with the worker running under the Windows account that has BC permissions.
- Dynamics 365 Business Central 28.0 on-premises service tier, company `Greencom Enterprise Ltd`, and BC OData at `http://localhost:7048/BC280`.
- Python 3.11 or newer, PowerShell, and the VS Code AL Language extension.
- A BC development/publish endpoint on port `7049` where the environment uses that standard configuration. The BC Web Client is commonly exposed on port `8080`.

## Business Central setup

Create or clone a company with standard BC administration tooling, then initialize its accounting setup, posting groups, number series, currencies, payment terms, and a usable `CASHRCPT` journal template/batch policy. Example administration commands are environment-specific:

```powershell
New-NAVCompany -ServerInstance BC280 -CompanyName 'Greencom Enterprise Ltd'
# Or clone a prepared baseline:
Copy-NAVCompany -ServerInstance BC280 -SourceCompanyName 'CRONUS International Ltd.' -DestinationCompanyName 'Greencom Enterprise Ltd'
```

Open `al-extension/` in VS Code, select the BC280 launch configuration, and press **F5**. The build artifact is `Greencom Autonomous ERP Core.app`. A service-tier publication alternative is:

```powershell
Publish-NAVApp -ServerInstance BC280 -Path '.\Greencom Autonomous ERP Core.app' -SkipVerification
Install-NAVApp -ServerInstance BC280 -Name 'Greencom Autonomous ERP Core' -Version 1.4.0.0
```

Use the equivalent `Publish-NAVApp`/`Install-NAVApp` syntax for the target BC host if the service tier is remote. In the target company, enable **Allow HttpClient Requests** for the extension and ensure the worker identity can read the company and execute the required BC actions.

## Python worker and seeder

From the repository root:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r worker\requirements.txt
```

Configure `worker/.env`:

```dotenv
PORT=8040
BC_SERVER=http://localhost:7048/BC280
BC_COMPANY_NAME=Greencom Enterprise Ltd
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_API_KEY=<secret>
LLM_MODEL=qwen/qwen3.8-27b
```

For local Ollama/vLLM, replace the endpoint and model, for example:

```dotenv
LLM_BASE_URL=http://localhost:11434/v1
LLM_API_KEY=local
LLM_MODEL=<installed-local-model>
```

Generate evidence without contacting BC first:

```powershell
python -m worker.seed_greencom_enterprise --dry-run
```

Seed the company through Windows SSPI, then launch the worker:

```powershell
python -m worker.seed_greencom_enterprise
python -m worker.main
```

For production, run the worker under a dedicated Windows service identity using NSSM or a Windows Task Scheduler task. Preserve the same working directory, `.env`, SSPI identity, and loopback binding; do not expose port `8040` beyond the operator workstation or protected management network.

## Acceptance and smoke tests

Run the Python suite:

```powershell
$python = Join-Path (Get-Location) '.venv\Scripts\python.exe'
& $python -m unittest discover -s tests -v
```

After publishing and starting the worker, execute the acceptance scripts with real, unblocked company records:

```powershell
.\scripts\Test-Stage2Domino.ps1 -CustomerNo 'C-KE001' -ItemNo 'ERP-POS01' -UnitPrice 34000
.\scripts\Test-Stage3Procurement.ps1 -VendorNo 'V-KE001' -ItemNo 'ERP-POS01' -Quantity 1
.\scripts\Test-Stage4Finance.ps1 -VendorNo 'V-KE001' -PurchaseOrderNo '<PO-NO>' -ItemNo 'ERP-POS01' -CustomerNo 'C-KE001' -PaymentReference 'S4-TEST-001' -PaymentAmountKes 100
```

Stage 2 creates and approves the Sales and Inventory portions, leaving Procurement for the Stage 3 flow. Stage 3 creates an unposted Purchase Order after supplier evidence. Stage 4 queues invoice and Treasury jobs; review the Finance gates and approve them from the portal or Command Center. Stage 5's portal smoke checks are:

```powershell
Invoke-WebRequest http://127.0.0.1:8040/ -UseBasicParsing
Invoke-RestMethod http://127.0.0.1:8040/api/enterprise/command-center
```

Never treat a 202 webhook response as approval. Poll the BC `agentJobs` row, inspect lineage and analysis, and use the bound approval action only after a human review.
