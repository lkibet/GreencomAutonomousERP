"""Exercise Procurement decisions, real PDF/XLSX readers, and BC's transaction boundary offline."""

import unittest
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4
from zipfile import ZipFile

import simplejson
from fastapi.testclient import TestClient
from openpyxl import Workbook
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from worker.agents.procurement_agent import ProcurementModuleAgent
from worker.core.bc_client import BCODataClient, BCError
from worker.core.bid_documents import extract_quote_text, native_bids
from worker.main import AGENTS, app


def quote(vendor, cost, *, qty=2, freight=0, days=3, item="I1"):
    """Use the public intake shape, including literal price strings used by suppliers."""
    return {"vendorNo": vendor, "leadTimeDays": days, "freightKes": freight,
            "lines": [{"itemNo": item, "quantity": qty, "quotedUnitCost": cost}]}


def pdf_quote(lines):
    """Create a real PDF text stream so a mock cannot conceal a broken PDF reader."""
    writer = PdfWriter()
    page = writer.add_blank_page(width=600, height=800)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({
        NameObject("/F1"): writer._add_object(font)})})
    stream = DecodedStreamObject()
    stream.set_data(("BT /F1 10 Tf 40 760 Td 14 TL " + " T* ".join(f"({line}) Tj" for line in lines) + " ET").encode())
    page[NameObject("/Contents")] = writer._add_object(stream)
    data = BytesIO()
    writer.write(data)
    return data.getvalue()


def excel_quote():
    """Use an actual numeric OOXML literal whose last decimal would be lost if read through float."""
    book = Workbook()
    book.active.append(["vendorNo", "itemNo", "quantity", "quotedUnitCost", "leadTimeDays"])
    book.active.append(["V2", "I1", 2, 1234, 2])
    data = BytesIO()
    book.save(data)
    output = BytesIO()
    with ZipFile(BytesIO(data.getvalue())) as original, ZipFile(output, "w") as changed:
        for info in original.infolist():
            blob = original.read(info)
            if info.filename == "xl/worksheets/sheet1.xml":
                blob = blob.replace(b"<v>1234</v>", b"<v>1234567890123.12345</v>")
            changed.writestr(info, blob)
    return output.getvalue()


class ProcurementContracts(unittest.TestCase):
    """Use BC's exact decimal transport and the same agent registry and endpoints as the worker."""

    def setUp(self):
        self.bc = MagicMock()
        self.vendors = {no: {"no": no, "name": no, "blocked": "All" if no == "BLOCK" else "_x0020_"}
                        for no in ("V1", "V2", "V3", "BLOCK")}
        self.bc.get_vendors.side_effect = lambda no=None: (list(self.vendors.values()) if no is None
                                                           else [self.vendors[no]] if no in self.vendors else [])
        self.item = {"no": "I1", "blocked": False, "lastDirectCost": Decimal("100.00"), "description": "part",
                     "baseUnitOfMeasure": "PCS"}
        self.bc.get_items.side_effect = lambda no: [self.item] if no == "I1" else []
        for path in ("worker.agents.procurement_agent.BCODataClient", "worker.procurement_routes.BCODataClient"):
            self.enterContext(patch(path)).return_value.__enter__.return_value = self.bc
        self.client = self.enterContext(TestClient(app, base_url="http://127.0.0.1"))
        self.rfq = {"triggerOrderNo": "SO-17", "inventoryPlanNo": "INV-PLAN-2", "estimatedTotalCostKes": 200,
                    "replenishmentLines": [{"itemNo": "I1", "recommendedOrderQty": 2, "estimatedUnitCost": 100}]}
        self.url = "/api/modules/procurement/submit-bids"

    def assess(self, payload, reply=""):
        return AGENTS["Procurement"]().process_job({"inboundPayloadJson": simplejson.dumps(payload),
                                                   "sourceReferenceNo": "SO-17", "humanOverrideNote": reply})

    def test_open_rfq_reads_live_vendors_and_items(self):
        result = self.assess(self.rfq)
        self.assertEqual(result["status"], "InterventionRequired")
        self.assertTrue(result["requiresComplianceGate"])
        self.assertEqual(result["executionPlanJson"], "")
        rfq = simplejson.loads(result["agentAnalysisJson"])["openRfq"]
        self.assertEqual(rfq["lines"][0]["lastDirectCost"], 100)
        self.assertNotIn("BLOCK", [v["no"] for v in rfq["eligibleVendors"]])
        self.bc.get_vendors.assert_called_once_with()
        self.bc.get_items.assert_called_once_with("I1")

    def test_preferred_vendor_is_an_identified_estimate(self):
        for payload, reply in (({**self.rfq, "preferredVendorNo": "V1"}, ""), (self.rfq, "preferredVendorNo=V1")):
            result = self.assess(payload, reply)
            self.assertEqual(result["status"], "PendingReview")
            plan = simplejson.loads(result["executionPlanJson"])
            self.assertEqual((plan["winningVendorNo"], plan["yourReference"]), ("V1", "SO-17"))
            self.assertIn("estimate", simplejson.loads(result["agentAnalysisJson"])["pricingBasis"])
        self.assertEqual(self.assess(self.rfq, "please proceed")["status"], "InterventionRequired")

    def test_three_vendor_spike_and_acknowledgement(self):
        bids = {"vendorBids": [quote("V1", "98"), quote("V2", "111.02"), quote("V3", "100")]}
        result = self.assess(bids)
        self.assertEqual(result["status"], "InterventionRequired")
        self.assertTrue(result["requiresComplianceGate"])
        self.assertEqual(result["executionPlanJson"], "")
        for part in ("V2", "I1", "100.00", "111.02", "11.02"):
            self.assertIn(part, result["agentReasoning"])
        matrix = simplejson.loads(result["agentAnalysisJson"], use_decimal=True)["vendorComparisonMatrix"]
        self.assertEqual([v["vendorNo"] for v in matrix], ["V1", "V3", "V2"])
        self.assertEqual(matrix[-1]["lines"][0]["variancePercent"], Decimal("11.02"))
        approved = self.assess(bids, "Reviewed the V2 increase, award V1.")
        self.assertEqual(approved["status"], "PendingReview")
        self.assertEqual(simplejson.loads(approved["executionPlanJson"])["winningVendorNo"], "V1")

    def test_exact_five_percent_and_smallest_supported_excess(self):
        self.assertEqual(self.assess({"vendorBids": [quote("V1","105.00000")]})["status"], "PendingReview")
        self.assertEqual(self.assess({"vendorBids": [quote("V1","105.00001")]})["status"], "InterventionRequired")
        self.item["lastDirectCost"] = 0
        result = self.assess({"vendorBids": [quote("V1","105.00001")]})
        self.assertIsNone(simplejson.loads(result["agentAnalysisJson"])["vendorComparisonMatrix"][0]["lines"][0]["variancePercent"])

    def test_landed_ranking_excludes_ineligible_or_incomplete_bids(self):
        bids = [quote("V1","97",freight="10.99999"), quote("V2","99.12345"), quote("BLOCK",1), quote("GONE",2),
                quote("V3",3,qty=1)]
        result = self.assess({**self.rfq, "vendorBids": bids})
        self.assertEqual(result["status"], "PendingReview")
        matrix = simplejson.loads(result["agentAnalysisJson"], use_decimal=True)["vendorComparisonMatrix"]
        self.assertEqual((matrix[0]["vendorNo"], matrix[0]["landedTotalKes"]), ("V2",Decimal("198.24690")))
        self.assertTrue(all(row["exclusions"] for row in matrix[2:]))
        self.assertEqual(simplejson.loads(result["executionPlanJson"], use_decimal=True)["lines"][0]["directUnitCost"],
                         Decimal("99.12345"))
        self.assertEqual(self.assess({"vendorBids":[quote("V1",3), quote("V2",2,qty=1)]})["status"], "InterventionRequired")

    def test_unavailable_items_and_vendors_cannot_win_with_override(self):
        self.item["blocked"] = True
        for bid in [quote("V1",1), quote("V1",1,item="MISSING"), quote("BLOCK",1)]:
            self.assertEqual(self.assess({"vendorBids":[bid]}, "acknowledged")["status"], "InterventionRequired")

    def test_pdf_and_xlsx_native_extraction(self):
        pdf = pdf_quote(["vendorNo itemNo quantity quotedUnitCost", "V1 I1 2 100.00001"])
        self.assertEqual(native_bids(extract_quote_text("supplier.pdf", pdf))[0]["lines"][0]["quotedUnitCost"], "100.00001")
        rows = native_bids(extract_quote_text("supplier.xlsx", excel_quote()))
        self.assertEqual(rows[0]["lines"][0]["quotedUnitCost"], "1234567890123.12345")

    def test_native_multipart_root_includes_both_quotes_and_file_provenance(self):
        self.bc.create.return_value = {"id": str(uuid4())}
        pdf = pdf_quote(["vendorNo itemNo quantity quotedUnitCost", "V1 I1 2 100.00"])
        result = self.client.post(self.url, data={"referenceNo": "RFQ-1"}, files=[
            ("files", ("first.pdf", pdf, "application/pdf")),
            ("files", ("second.xlsx", excel_quote(), "application/octet-stream"))])
        self.assertEqual(result.status_code, 201, result.text)
        created = self.bc.create.call_args.args[0]
        self.assertEqual((created["module"], created["sourceReferenceNo"]), ("Procurement","RFQ-1"))
        payload = simplejson.loads(created["inboundPayloadJson"], use_decimal=True)
        self.assertEqual(payload["vendorBids"][1]["lines"][0]["quotedUnitCost"], Decimal("1234567890123.12345"))
        self.assertEqual(len(payload["documents"][0]["sha256"]), 64)

    def test_linked_json_preserves_handover_and_merges_suppliers(self):
        job_id, root, parent = (str(uuid4()) for _ in range(3))
        current = {**self.rfq, "vendorBids": [quote("V1", 99)]}
        job = {"id": job_id, "@odata.etag": 'W/"42"', "status": "InterventionRequired", "module": "Procurement",
               "rootCorrelationId": root, "parentJobId": parent, "chainDepth": 2, "inboundPayloadJson": simplejson.dumps(current)}
        self.bc.get.return_value = job
        res = self.client.post(self.url, json={"parentProcurementJobId":job_id,"vendorBids":[quote("V2",102)]})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual((res.json()["id"], res.json()["rootCorrelationId"], res.json()["parentJobId"], res.json()["chainDepth"]),
                         (job_id, root, parent, 2))
        target, inbound = self.bc.resume_procurement.call_args.args
        self.assertEqual(target, job)
        merged = simplejson.loads(inbound)
        self.assertEqual(merged["replenishmentLines"], current["replenishmentLines"])
        self.assertEqual([b["vendorNo"] for b in merged["vendorBids"]], ["V1","V2"])
        self.bc.create.assert_not_called()
        job["status"] = "Executed"
        self.assertEqual(self.client.post(self.url, json={"parentProcurementJobId":job_id,"vendorBids":[quote("V2",102)]}).status_code, 409)
        self.bc.resume_procurement.assert_called_once()

    def test_upload_validation_and_operator_override_boundary(self):
        for payload in ({"vendorBids":[quote("V1",-1)]}, {"humanOverrideNote":"approve", "vendorBids":[quote("V1",105)]}):
            self.assertEqual(self.client.post(self.url, json=payload).status_code, 422)
        self.assertEqual(self.client.post(self.url, files={"files":("bad.pdf",b"invalid")}).status_code, 422)
        self.bc.create.assert_not_called()

    def test_linked_multipart_combines_form_json_and_document(self):
        job_id = str(uuid4())
        self.bc.get.return_value = {"id": job_id, "module": "Procurement", "status": "InterventionRequired",
                                    "rootCorrelationId": str(uuid4()), "parentJobId": str(uuid4()), "chainDepth": 2,
                                    "inboundPayloadJson": simplejson.dumps(self.rfq), "@odata.etag": 'W/"8"'}
        doc = pdf_quote(["vendorNo itemNo quantity quotedUnitCost", "V2 I1 2 98.50"])
        response = self.client.post(self.url, data={"parentProcurementJobId": job_id, "referenceNo": "RFQ-7",
                                    "bidsJson": simplejson.dumps([quote("V1", 100)])},
                                    files={"files": ("v2.pdf", doc, "application/pdf")})
        self.assertEqual(response.status_code, 200, response.text)
        inbound = simplejson.loads(self.bc.resume_procurement.call_args.args[1], use_decimal=True)
        self.assertEqual([bid["vendorNo"] for bid in inbound["vendorBids"]], ["V1", "V2"])
        self.assertEqual((inbound["inventoryPlanNo"], inbound["yourReference"]), ("INV-PLAN-2", "RFQ-7"))
        self.assertEqual(self.assess(inbound)["status"], "PendingReview")

    def test_free_layout_pdf_uses_router_with_read_only_tools(self):
        doc = pdf_quote(["Vendor V1 quotation for I1: 2 units at KES 100 each, delivery in 3 days"])
        with patch("worker.procurement_routes.LLMRouter") as model:
            model.return_value.run.return_value = SimpleNamespace(content=simplejson.dumps({"vendorBids":[quote("V1",100)]}),
                                                                  input_tokens=19, output_tokens=7)
            self.bc.create.return_value = {"id":"test"}
            res = self.client.post(self.url, files={"files":("layout.pdf",doc)})
            self.assertEqual(res.status_code, 201, res.text)
            _, tools, handlers = model.return_value.run.call_args.args
            self.assertEqual({t["function"]["name"] for t in tools}, {"lookup_items","lookup_vendors","lookup_purchase_orders"})
            self.assertEqual(handlers["lookup_vendors"]("v1"), [{"no":"V1", "name":"V1"}])
            evidence = simplejson.loads(self.bc.create.call_args.args[0]["inboundPayloadJson"])["documents"][0]
            self.assertEqual(evidence["inputTokens"],19)

    def test_state_and_odata_helpers(self):
        self.bc.get_procurement_jobs.return_value = []
        self.bc.get_purchase_orders.return_value = []
        self.bc.get_purchase_lines.return_value = []
        self.assertEqual(set(self.client.get("/api/modules/procurement/state").json()), {"vendors","jobs","purchaseLines","purchaseOrders"})
        with BCODataClient() as client, patch.object(client, "_rows", return_value=[]) as get:
            client.get_vendors("V'1")
            get.assert_called_with("vendors", {"$filter":"no eq 'V''1'"})
            client.get_purchase_orders("V1")
            get.assert_called_with("purchaseOrders", {"$filter":"buyFromVendorNo eq 'V1'"})
            client.get_purchase_lines("PO'1")
            get.assert_called_with("purchaseLines", {"$filter":"documentNo eq 'PO''1'"})

    def test_human_intervention_calls_bound_action_separately(self):
        job_id = uuid4()
        with patch("worker.main.BCODataClient") as factory:
            bc = factory.return_value.__enter__.return_value
            bc.invoke.return_value = {}
            response = self.client.post(f"/api/jobs/{job_id}/intervene", json={"reply": "Reviewed the V2 variance"})
            self.assertEqual(response.status_code, 200)
            bc.invoke.assert_called_once_with(job_id, "SubmitInterventionReply", {"reply": "Reviewed the V2 variance"})

    def test_model_cannot_supply_an_unquoted_price(self):
        with patch("worker.procurement_routes.LLMRouter") as model:
            model.return_value.run.return_value = SimpleNamespace(content=simplejson.dumps({"vendorBids":[quote("V1",99)]}),
                                                                  input_tokens=8, output_tokens=5)
            doc = pdf_quote(["Vendor V1 offers 2 units of I1 at KES 100 each"])
            response = self.client.post(self.url, files={"files":("quote.pdf", doc)})
            self.assertEqual(response.status_code, 422)
            self.bc.create.assert_not_called()

    def test_linked_update_transaction_uses_etag_and_empty_reply(self):
        with BCODataClient() as client, patch.object(client, "_action_name", return_value="Microsoft.NAV.submitInterventionReply"):
            client._company_id = str(uuid4())
            job = {"id":str(uuid4()), "@odata.etag": 'W/"old"'}
            with patch.object(client, "_request", return_value={"responses":[{"id":"1","status":200},{"id":"2","status":204}]}) as send:
                client.resume_procurement(job, "{}")
                sent = send.call_args.kwargs
                self.assertEqual(sent["headers"], {"Isolation":"snapshot"})
                update, action = sent["json"]["requests"]
                self.assertEqual(update["headers"]["If-Match"], 'W/"old"')
                self.assertEqual(update["body"], {"inboundPayloadJson":"{}"})
                self.assertIn(job["id"], update["url"])
                self.assertEqual(action["url"], update["url"]+"/Microsoft.NAV.submitInterventionReply")
                self.assertEqual(action["body"], {"reply":""})
                self.assertEqual(action["dependsOn"], ["1"])
                send.return_value = {"responses":[{"id":"1","status":412}]}
                with self.assertRaises(BCError) as conflict:
                    client.resume_procurement(job, "{}")
                self.assertEqual(conflict.exception.status, 412)
                self.assertEqual(send.call_count, 2)
