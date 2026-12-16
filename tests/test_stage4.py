"""Finance matching, Treasury FIFO allocation and document intake contracts."""

import unittest
from decimal import Decimal
from io import BytesIO
from unittest.mock import MagicMock, patch
from uuid import uuid4

import simplejson
from fastapi.testclient import TestClient
from openpyxl import Workbook

from worker.agents.finance_agent import FinanceModuleAgent, normalize_phone
from worker.core.finance_documents import extract_payment_statement, extract_supplier_invoice
from worker.main import AGENTS, app


class FinanceContracts(unittest.TestCase):
    def setUp(self):
        self.bc = MagicMock()
        self.vendor = {"no": "V1", "blocked": " ", "name": "Supplier"}
        self.customer = {"no": "C1", "name": "Alice", "phoneNo": "+254712345678", "blocked": False}
        self.bc.get_vendors.return_value = [self.vendor]
        self.bc.get_purchase_orders.return_value = [{"no": "PO1", "buyFromVendorNo": "V1"}]
        self.bc.get_purchase_lines.return_value = [{"no": "I1", "quantity": 10, "quantityReceived": 10,
                                                     "directUnitCost": Decimal("100.00")}]
        self.bc.get_purchase_receipt_lines.return_value = [{"no": "I1", "quantity": 10, "unitCostLcy": 100}]
        self.bc.get_customers.return_value = [self.customer]
        self.bc.get_customer_ledger_entries.side_effect = lambda no, open_only=False: [
            {"entryNo": 1, "customerNo": no, "documentNo": "INV-1", "postingDate": "2026-01-01",
             "remainingAmtLcy": Decimal("60"), "open": True},
            {"entryNo": 2, "customerNo": no, "documentNo": "INV-2", "postingDate": "2026-02-01",
             "remainingAmtLcy": Decimal("60"), "open": True},
        ]
        self.enterContext(patch("worker.agents.finance_agent.BCODataClient")).return_value.__enter__.return_value = self.bc

    def process(self, payload, note=""):
        return AGENTS["Finance"]().process_job({"inboundPayloadJson": simplejson.dumps(payload),
                                                "humanOverrideNote": note, "sourceReferenceNo": "PO1"})

    def test_missing_etims_is_intervention(self):
        result = self.process({"taskType": "Invoice3WayMatch", "vendorNo": "V1", "poNo": "PO1",
                               "vendorInvoiceNo": "INV-1", "lines": [{"itemNo": "I1", "quantity": 2, "unitCost": 100}]})
        self.assertEqual(result["status"], "InterventionRequired")
        self.assertTrue(result["requiresComplianceGate"])
        self.assertIn("eTIMS", result["agentReasoning"])

    def test_invoice_quantity_and_price_variance(self):
        result = self.process({"taskType": "Invoice3WayMatch", "vendorNo": "V1", "poNo": "PO1",
                               "vendorInvoiceNo": "INV-1", "etimsCuNo": "1234567890123456",
                               "lines": [{"itemNo": "I1", "quantity": 11, "unitCost": 101}]})
        self.assertEqual(result["status"], "InterventionRequired")
        self.assertEqual(len(simplejson.loads(result["agentAnalysisJson"])["lineMatches"]), 1)
        self.assertEqual(self.process({"taskType": "Invoice3WayMatch", "vendorNo": "V1", "poNo": "PO1",
                               "vendorInvoiceNo": "INV-1", "etimsCuNo": "1234567890123456",
                               "lines": [{"itemNo": "I1", "quantity": 2, "unitCost": 100}]} )["status"], "PendingReview")

    def test_treasury_phone_normalization_and_fifo_split(self):
        self.assertEqual(normalize_phone("0712345678"), normalize_phone("+254712345678"))
        result = self.process({"taskType": "TreasuryRecon", "payments": [
            {"transactionRef": "MPESA1", "payerPhone": "0712345678", "amountKes": "100"}]})
        self.assertEqual(result["status"], "PendingReview")
        plan = simplejson.loads(result["executionPlanJson"], use_decimal=True)
        self.assertEqual([line["appliesToDocNo"] for line in plan["journalLines"]], ["INV-1", "INV-2"])
        self.assertEqual([line["amount"] for line in plan["journalLines"]], [Decimal("-60"), Decimal("-40")])

    def test_treasury_unmatched_and_overpayment_gate(self):
        unmatched = self.process({"taskType": "TreasuryRecon", "payments": [
            {"transactionRef": "MISSING", "payerName": "Nobody", "amountKes": 5}]})
        self.assertEqual(unmatched["status"], "InterventionRequired")
        excess = self.process({"taskType": "TreasuryRecon", "payments": [
            {"transactionRef": "EXCESS", "customerNo": "C1", "amountKes": 200}]})
        self.assertEqual(excess["status"], "InterventionRequired")
        approved = self.process({"taskType": "TreasuryRecon", "payments": [
            {"transactionRef": "EXCESS", "customerNo": "C1", "amountKes": 200}]}, "Post surplus on account")
        self.assertEqual(approved["status"], "PendingReview")
        self.assertEqual(simplejson.loads(approved["executionPlanJson"])["journalLines"][-1]["appliesToDocNo"], "")

    def test_json_invoice_and_csv_statement_extractors(self):
        invoice, evidence = extract_supplier_invoice("invoice.json", simplejson.dumps({
            "vendorNo": "V1", "poNo": "PO1", "vendorInvoiceNo": "INV-1", "etimsCuNo": "1234567890123456",
            "lines": [{"itemNo": "I1", "quantity": "2", "unitCost": "100"}]}).encode())
        self.assertEqual((invoice["poNo"], evidence["extraction"]), ("PO1", "json"))
        rows, evidence = extract_payment_statement("statement.csv",
            b"transactionRef,payerPhone,amountKes\nMP1,0712345678,100.25\n")
        self.assertEqual((rows[0]["transactionRef"], rows[0]["amountKes"], evidence["extraction"]),
                         ("MP1", "100.25", "csv"))

    def test_xlsx_statement_and_finance_routes(self):
        book = Workbook()
        book.active.append(["transactionRef", "customerNo", "amountKes"])
        book.active.append(["MP2", "C1", 12.50])
        data = BytesIO()
        book.save(data)
        rows, _ = extract_payment_statement("statement.xlsx", data.getvalue())
        self.assertEqual(rows[0]["transactionRef"], "MP2")
        with patch("worker.finance_routes.BCODataClient") as factory, TestClient(app, base_url="http://127.0.0.1") as client:
            factory.return_value.__enter__.return_value = self.bc
            self.bc.create.return_value = {"id": str(uuid4())}
            response = client.post("/api/modules/finance/reconcile-payments", content=simplejson.dumps({
                "payments": [{"transactionRef": "MP3", "customerNo": "C1", "amountKes": "10"}]}),
                                  headers={"Content-Type": "application/json"})
            self.assertEqual(response.status_code, 201)
            self.assertEqual(self.bc.create.call_args.args[0]["module"], "Finance")

