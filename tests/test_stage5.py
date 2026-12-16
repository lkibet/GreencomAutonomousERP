"""Final-stage contracts for Service, CFO aggregation, portal and seeder."""

import os
import tempfile
import unittest
from decimal import Decimal
from unittest.mock import MagicMock, patch

import simplejson
from fastapi.testclient import TestClient

from worker.agents.cfo_agent import ExecutiveCFOAgent
from worker.agents.service_agent import ServiceModuleAgent
from worker.main import AGENTS, app
from worker.seed_greencom_enterprise import generate_demo_files


class Stage5Contracts(unittest.TestCase):
    def setUp(self):
        self.bc = MagicMock()
        self.bc.get_customers.return_value = [{"no": "C1", "name": "Client", "blocked": False, "balanceLcy": Decimal("1200")}]
        self.bc.get_resources.return_value = [
            {"no": "R1", "name": "Tech", "blocked": False, "unitPrice": Decimal("5000")},
            {"no": "R2", "name": "Blocked", "blocked": True, "unitPrice": Decimal("6000")},
        ]
        self.bc.get_items.side_effect = lambda no=None: [{"no": no, "description": "Part", "blocked": False,
                                                          "inventory": Decimal("2"), "unitPrice": Decimal("100")}]
        self.bc.get_service_orders.return_value = []
        self.bc.get_customer_ledger_entries.return_value = [{"remainingAmtLcy": Decimal("300")}]
        self.bc.get_purchase_orders.return_value = [{"status": "Open", "amountIncludingVat": Decimal("900")}]
        self.bc.get_purchase_invoices.return_value = [{"amountIncludingVat": Decimal("100")}]
        self.bc.get_chain_jobs.return_value = [{"status": "Executed", "inputTokens": 4, "outputTokens": 6,
                                                "latencyMs": 20, "rootCorrelationId": "r1"}]
        self.enterContext(patch("worker.agents.service_agent.BCODataClient")).return_value.__enter__.return_value = self.bc

    def test_service_auto_technician_and_stock_gate(self):
        job = {"inboundPayloadJson": simplejson.dumps({"customerNo": "C1", "description": "Repair",
                 "hours": "2", "spareParts": [{"itemNo": "I1", "quantity": "3"}]}), "humanOverrideNote": ""}
        result = AGENTS["Service"]().process_job(job)
        self.assertEqual(result["status"], "InterventionRequired")
        analysis = simplejson.loads(result["agentAnalysisJson"])
        self.assertEqual(analysis["resourceNo"], "R1")
        self.assertEqual(analysis["sparePartShortfalls"][0]["shortfallQty"], 1)

    def test_service_plan_with_override(self):
        self.bc.get_items.side_effect = lambda no=None: [{"no": no, "blocked": False, "inventory": Decimal("2"), "unitPrice": Decimal("100")}]
        result = AGENTS["Service"]().process_job({"inboundPayloadJson": simplejson.dumps({"customerNo": "C1", "description": "Repair", "spareParts": [{"itemNo": "I1", "quantity": 3}]}), "humanOverrideNote": "Use backorder"})
        self.assertEqual(result["status"], "PendingReview")
        self.assertEqual(simplejson.loads(result["executionPlanJson"]) ["lines"][0]["lineType"], "Resource")

    def test_cfo_decimal_aggregation(self):
        snapshot = ExecutiveCFOAgent().snapshot(self.bc)
        self.assertEqual(snapshot["totalCustomerReceivablesKes"], Decimal("1200"))
        self.assertEqual(snapshot["totalOpenPurchaseOrderCommitmentsKes"], Decimal("900"))
        self.assertEqual(snapshot["stagedUnpostedPurchaseInvoicesKes"], Decimal("100"))
        self.assertEqual(snapshot["automationTelemetry"]["totalTokens"], 10)

    def test_portal_and_command_center_schema(self):
        with patch("worker.service_executive_routes.BCODataClient") as factory:
            factory.return_value.__enter__.return_value = self.bc
            self.bc.company_name = "Greencom Enterprise Ltd"
            self.bc.company_id = "company"
            self.bc.get_gen_journal_lines.return_value = []
            self.bc.get_sales_orders.return_value = []
            with TestClient(app, base_url="http://127.0.0.1") as client:
                self.assertEqual(client.get("/").status_code, 200)
                result = client.get("/api/enterprise/command-center")
                self.assertEqual(result.status_code, 200)
                self.assertIn("kpis", result.json())

    def test_demo_files_and_registry(self):
        with tempfile.TemporaryDirectory() as directory:
            files = generate_demo_files(directory)
            self.assertEqual(len(files), 5)
            self.assertIn("MPesa_Statement_Batch.csv", files)
        self.assertIn("Service", AGENTS)
        self.assertIn("Executive", AGENTS)


if __name__ == "__main__":
    unittest.main()
