# Greencom Autonomous ERP Suite

Greencom is an agentic operating layer for Dynamics 365 Business Central 28.0 (`BC280`). Business Central remains the system of record while six department agents read committed company data, produce an auditable plan, and stop at a maker-checker approval boundary before creating unposted documents.

The active company is `Greencom Enterprise Ltd`. The worker runs on `http://127.0.0.1:8040`; BC OData is `http://localhost:7048/BC280`.

## Capability matrix

| Module | Python agent | Primary BC records controlled or read | Compliance gates |
| --- | --- | --- | --- |
| Sales | `SalesModuleAgent` | Customer, Item, Sales Header, Sales Line | Blocked customer, credit availability, blocked item, stock shortfall |
| Inventory | `InventoryModuleAgent` | Item inventory and replenishment handover | Blocked item, positive quantity and cost |
| Procurement | `ProcurementModuleAgent` | Vendor, Purchase Header, Purchase Line | Vendor eligibility, three-vendor evidence, historical cost variance above 5.0% |
| Finance | `FinanceModuleAgent` | Purchase receipts, invoices, customer ledger, Gen. Journal Line | eTIMS CU format, PO/receipt/invoice match, customer identity, FIFO and unapplied overpayment |
| Service | `ServiceModuleAgent` | Customer, Resource, Item, Service Header, Service Item Line, Service Line | Customer and technician availability, blocked parts, spare-part stock |
| Executive | `ExecutiveCFOAgent` | Customer receivables, purchase commitments, invoices, inventory, jobs and G/L evidence | Decimal-backed snapshot, intervention visibility, human review |

## Cross-module domino effect

1. A Sales order enters `agentJobs` as a queued root. Sales validates customer credit, item availability, quantity, and negotiated price.
2. Approval creates an unposted Sales Order. If demand exceeds stock, the same transaction creates an Inventory child at depth 1.
3. Inventory recalculates replenishment quantity and approval creates a Procurement child at depth 2.
4. Procurement collects supplier evidence, applies the 5.0% variance gate, and approval creates an unposted Purchase Order.
5. Finance is the controlled follow-on for supplier invoices and Treasury statements. Its `/api/modules/finance/*` intake creates separate Finance jobs after receipts or invoices exist; it is not silently posted by the Sales chain.

Every child inherits the root correlation ID and immediate parent ID. The BC table enforces a maximum chain depth of five.

## Quickstart

1. Start BC280 and ensure the `Greencom Enterprise Ltd` company, the AL app, and the worker account's `Allow HttpClient Requests` permission are ready.
2. Open `al-extension/` in VS Code with the AL Language extension and press **F5** to publish/install `Greencom Autonomous ERP Core.app`.
3. From the repository root, seed master data and demo evidence, then launch the worker:

   ```powershell
   .\.venv\Scripts\python.exe -m worker.seed_greencom_enterprise
   .\.venv\Scripts\python.exe -m worker.main
   ```

4. Open [http://127.0.0.1:8040](http://127.0.0.1:8040). The portal displays live BC280 records, KPI cards, domino chains, Finance evidence, Field Service dispatch, and CFO review jobs.

For a safe preparation run, use `python -m worker.seed_greencom_enterprise --dry-run` first.

## Documentation index

- [AI coding-agent contract](AGENTS.md)
- [Architecture and domino blueprint](ARCHITECTURE.md)
- [Security, compliance, and governance](SECURITY.md)
- [Deployment and operations runbook](DEPLOYMENT.md)
- [API reference](API_REFERENCE.md)
- [Stage 5 final audit](STAGE-5-AUDIT.md)
