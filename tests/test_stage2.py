"""Stage 2 contracts exercise the real agent and HTTP boundaries with BC/model transports replaced."""

import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

import simplejson
from fastapi.testclient import TestClient

from worker import main
from worker.agents.inventory_agent import InventoryModuleAgent
from worker.agents.sales_agent import SalesModuleAgent
from worker.core.bc_client import BCODataClient


class CommercialContracts(unittest.TestCase):
    """Use the same BC field names, enum encoding and decimal bridge as the production API."""

    def setUp(self):
        self.customer = {"no": "C1", "name": "Example", "blocked": "_x0020_",
                         "creditLimitLcy": 100, "balanceLcy": 40}
        self.item = {"no": "I1", "description": "Example item", "baseUnitOfMeasure": "PCS",
                     "unitPrice": 12, "inventory": 3, "blocked": False, "lastDirectCost": Decimal("2.25"),
                     "reorderPoint": 10, "maximumInventory": 40}
        self.bc = MagicMock()
        self.bc.get_customers.return_value = [self.customer]
        self.bc.get_items.return_value = [self.item]
        for module in ("sales_agent", "inventory_agent"):
            factory = self.enterContext(patch(f"worker.agents.{module}.BCODataClient"))
            factory.return_value.__enter__.return_value = self.bc
        self.sales = {"customerNo": "c1", "externalDocumentNo": "PORTAL-1", "lines": [
            {"itemNo": "I1", "quantity": 4, "unitPrice": Decimal("15.125")},
            {"itemNo": "i1", "quantity": 1, "unitPrice": 0}]}
        self.shortfall = {"triggerOrderNo": "SO-1", "shortfallLines": [{"itemNo": "I1", "shortfallQty": 2}]}

    def process(self, agent, payload, note=""):
        """Call the actual Stage 1 agent interface with text-bridged JSON from a BC row."""
        return agent.process_job({"inboundPayloadJson": simplejson.dumps(payload), "humanOverrideNote": note})

    def test_credit_shortfall_and_reply(self):
        result = self.process(SalesModuleAgent(), self.sales)
        self.assertEqual(result["status"], "InterventionRequired")
        self.assertTrue(result["requiresComplianceGate"])
        self.assertEqual(result["executionPlanJson"], "")
        self.assertIn("credit shortfall 0.500 LCY", result["agentReasoning"])
        self.assertEqual(self.process(SalesModuleAgent(), self.sales, "Approved overage")["status"], "PendingReview")

    def test_review_preserves_line_prices_and_combines_demand(self):
        self.customer["creditLimitLcy"] = 0
        result = self.process(SalesModuleAgent(), self.sales)
        self.assertEqual(result["status"], "PendingReview")
        self.assertFalse(result["requiresComplianceGate"])
        plan = simplejson.loads(result["executionPlanJson"], use_decimal=True)
        self.assertEqual([r["unitPrice"] for r in plan["lines"]], [Decimal("15.125"), 0])
        shortages = simplejson.loads(result["agentAnalysisJson"])["shortfallLines"]
        self.assertEqual(shortages, [{"itemNo":"I1", "orderedQty":5, "availableStock":3, "shortfallQty":2}])
        self.bc.get_items.assert_called_once_with("I1")

    def test_credit_boundary_catalog_price_and_sufficient_stock(self):
        self.item["inventory"] = 10
        self.sales["lines"] = [{"itemNo":"I1", "quantity":5}]
        result = self.process(SalesModuleAgent(), self.sales)
        self.assertEqual(result["status"], "PendingReview")
        self.assertEqual(simplejson.loads(result["executionPlanJson"])["lines"][0]["unitPrice"], 12)
        self.assertEqual(simplejson.loads(result["agentAnalysisJson"])["shortfallLines"], [])

    def test_blocked_or_missing_customer(self):
        self.customer.update(blocked="All", creditLimitLcy=0)
        self.assertEqual(self.process(SalesModuleAgent(), self.sales)["status"], "InterventionRequired")
        self.assertEqual(self.process(SalesModuleAgent(), self.sales, "Reviewed")["status"], "PendingReview")
        self.bc.get_customers.return_value = []
        self.assertEqual(self.process(SalesModuleAgent(), self.sales, "Reviewed")["status"], "InterventionRequired")

    def test_inventory_recommendation_and_kes(self):
        result = self.process(InventoryModuleAgent(), self.shortfall)
        self.assertEqual(result["status"], "PendingReview")
        plan = simplejson.loads(result["executionPlanJson"], use_decimal=True)
        self.assertEqual(plan["triggerOrderNo"], "SO-1")
        self.assertEqual(plan["replenishmentLines"][0]["recommendedOrderQty"], 9)
        self.assertEqual(plan["replenishmentLines"][0]["maximumInventory"], 40)
        self.assertEqual(plan["estimatedTotalCostKes"], Decimal("20.25"))
        self.item["inventory"] = 20
        result = self.process(InventoryModuleAgent(), self.shortfall)
        self.assertEqual(simplejson.loads(result["executionPlanJson"])["replenishmentLines"][0]["recommendedOrderQty"], 2)

    def test_inventory_block_survives_override(self):
        self.item["blocked"] = True
        result = self.process(InventoryModuleAgent(), self.shortfall, "Reviewed")
        self.assertEqual(result["status"], "InterventionRequired")
        self.assertEqual(simplejson.loads(result["agentAnalysisJson"])["blockedItems"], ["I1"])
        self.assertEqual(result["executionPlanJson"], "")

    def test_inquiry_routes_tools_but_credit_is_checked_in_python(self):
        with patch("worker.agents.sales_agent.LLMRouter") as router:
            router.return_value.run.return_value = SimpleNamespace(content=simplejson.dumps(self.sales),
                                                                    input_tokens=16, output_tokens=9)
            result = self.process(SalesModuleAgent(), {"requestText":"Quote an item for C1"})
            _, tools, handlers = router.return_value.run.call_args.args
            self.assertEqual({t["function"]["name"] for t in tools}, set(handlers))
            self.assertEqual(handlers["lookup_customers"]("C1"), [{"no":"C1","name":"Example","blocked":"_x0020_"}])
            self.assertEqual(result["status"], "InterventionRequired")
            self.assertEqual((result["inputTokens"], result["outputTokens"]), (16, 9))

    def test_supervisor_dispatches_sales_with_original_etag(self):
        with patch("worker.main.BCODataClient") as factory:
            factory.return_value.__enter__.return_value = self.bc
            job_id = str(uuid4())
            main.supervise({"id":job_id, "module":"Sales", "@odata.etag":'W/"v7"',
                            "inboundPayloadJson":simplejson.dumps(self.sales)}, (job_id, str(uuid4())))
            self.assertEqual(self.bc.patch.call_args.kwargs, {"etag":'W/"v7"'})
            self.assertEqual(self.bc.patch.call_args.args[1]["status"], "InterventionRequired")
            self.assertIn("Executive", main.AGENTS)

    def test_convenience_endpoints_and_chain_grouping(self):
        with patch("worker.main.BCODataClient") as factory, TestClient(main.app, base_url="http://127.0.0.1") as client:
            factory.return_value.__enter__.return_value = self.bc
            self.bc.create.return_value = {"id":"root"}
            response = client.post("/api/modules/sales/request", content=simplejson.dumps(self.sales),
                                   headers={"Content-Type":"application/json"})
            self.assertEqual(response.status_code, 201)
            created = self.bc.create.call_args.args[0]
            self.assertEqual((created["module"], created["status"]), ("Sales", "Queued"))
            self.assertEqual(simplejson.loads(created["inboundPayloadJson"])["customerNo"], "C1")
            self.sales["lines"][0]["unitPrice"] = Decimal("1234567890123.12345")
            exact = client.post("/api/modules/sales/request", content=simplejson.dumps(self.sales),
                                headers={"Content-Type":"application/json"})
            self.assertEqual(exact.status_code, 201)
            saved = simplejson.loads(self.bc.create.call_args.args[0]["inboundPayloadJson"], use_decimal=True)
            self.assertEqual(saved["lines"][0]["unitPrice"], Decimal("1234567890123.12345"))
            self.assertEqual(client.post("/api/modules/sales/request", json={"customerNo":"C1","lines":[]}).status_code, 422)
            self.bc.get_sales_orders.return_value = []
            self.bc.get_sales_lines.return_value = []
            self.bc.get_chain_jobs.return_value = [
                {"rootCorrelationId":"r1","id":"r1"}, {"rootCorrelationId":"r2","id":"r2"},
                {"rootCorrelationId":"r1","id":"child","parentJobId":"r1"}]
            state = client.get("/api/modules/sales-inventory/state").json()
            self.assertEqual(len(state["jobChains"]["r1"]), 2)
            self.assertEqual(set(state), {"customers","items","salesOrders","salesLines","jobChains"})

    def test_filtered_odata_collections_follow_continuations(self):
        with BCODataClient() as bc:
            bc._company_id = str(uuid4())
            next_page = bc.company_url + "/salesLines?$skiptoken=x"
            with patch.object(bc, "_request", side_effect=[
                {"value":[{"lineNo":10000}], "@odata.nextLink":next_page}, {"value":[{"lineNo":20000}]}
            ]) as request:
                self.assertEqual(len(bc.get_sales_lines("SO'1")), 2)
                self.assertEqual(request.call_args_list[0].kwargs["params"], {"$filter":"documentNo eq 'SO''1'"})
                self.assertEqual(request.call_args_list[1].args[1], next_page)
