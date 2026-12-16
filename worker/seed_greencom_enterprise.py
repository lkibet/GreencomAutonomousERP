"""Idempotent Greencom demo master-data seeder and evidence-file generator.

The live path uses Windows SSPI and company-scoped OData. ``--dry-run`` never
opens a network connection, which keeps CI and presentation preparation safe.
"""

import argparse
import json
import os
import struct
import zlib
from pathlib import Path
from urllib.parse import quote

import requests
from requests_negotiate_sspi import HttpNegotiateAuth

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = ROOT / "sample_docs"
COMPANY = "Greencom Enterprise Ltd"

CUSTOMERS = [
    {"no": "C-KE001", "name": "Savannah Retail Group Ltd", "phoneNo": "+254712345678", "creditLimitLcy": 500000},
    {"no": "C-KE002", "name": "Kibo Logistics & Cold Chain", "phoneNo": "+254722987654", "creditLimitLcy": 750000},
    {"no": "C-KE003", "name": "Lakeview Hospitality Holdings", "phoneNo": "+254733456789", "creditLimitLcy": 400000},
    {"no": "C-KE004", "name": "Highland Agro-Processors Ltd", "phoneNo": "+254701112233", "creditLimitLcy": 300000},
]
VENDORS = [
    {"no": "V-KE001", "name": "Mfano Office & IT Supplies Ltd"},
    {"no": "V-KE002", "name": "Rift Valley Tech Solutions"},
    {"no": "V-KE003", "name": "Savannah Biometrics & Security"},
    {"no": "V-KE004", "name": "Nairobi Enterprise Hardware Ltd"},
]
ITEMS = [
    {"no": "ERP-POS01", "description": "Sunmi V2s Mobile POS Terminal", "unitPrice": 34000, "lastDirectCost": 24500, "reorderPoint": 5},
    {"no": "ERP-BIO01", "description": "Suprema BioStation 2 Access Terminal", "unitPrice": 78000, "lastDirectCost": 58000, "reorderPoint": 3},
    {"no": "ERP-SRV01", "description": "HPE ProLiant MicroServer Gen10 Plus", "unitPrice": 185000, "lastDirectCost": 145000, "reorderPoint": 2},
    {"no": "ERP-RTR01", "description": "MikroTik CCR2004 Enterprise Core Router", "unitPrice": 98000, "lastDirectCost": 76000, "reorderPoint": 3},
    {"no": "ERP-UPS01", "description": "APC Smart-UPS 2200VA Rackmount", "unitPrice": 68000, "lastDirectCost": 52000, "reorderPoint": 4},
]
RESOURCES = [
    {"no": "RES-001", "name": "Eng. David Kamau — Senior ERP & Network Engineer", "unitPrice": 6500},
    {"no": "RES-002", "name": "Eng. Faith Wanjiku — Biometrics & Security Specialist", "unitPrice": 6000},
    {"no": "RES-003", "name": "Tech. Brian Ochieng — Field Hardware Support", "unitPrice": 4500},
    {"no": "RES-004", "name": "Eng. Mercy Chepkoech — Cloud & Infrastructure Lead", "unitPrice": 7000},
]


class Seeder:
    def __init__(self, dry_run=False):
        self.dry_run = dry_run
        self.server = os.environ.get("BC_SERVER", "http://localhost:7048/BC280").rstrip("/")
        self.company_name = os.environ.get("BC_COMPANY_NAME", COMPANY)
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.auth = HttpNegotiateAuth()
        self.company_id = None

    def request(self, method, url, **kwargs):
        if self.dry_run:
            print(f"DRY-RUN {method} {url}")
            return {}
        response = self.session.request(method, url, timeout=(5, 30), allow_redirects=False, **kwargs)
        if not 200 <= response.status_code < 300:
            raise RuntimeError(f"BC seed request failed: {response.status_code} {method} {url}")
        return response.json() if response.content else {}

    def resolve_company(self):
        url = self.server + "/api/v2.0/companies"
        if self.dry_run:
            self.company_id = "DRY-RUN-COMPANY"
            return self.company_id
        escaped = self.company_name.replace("'", "''")
        rows = self.request("GET", url, params={"$filter": f"name eq '{escaped}'", "$select": "id,name"}).get("value", [])
        if not rows:
            raise RuntimeError(f"BC company {self.company_name!r} was not found.")
        self.company_id = rows[0]["id"]
        return self.company_id

    def upsert(self, entity, row):
        base = f"{self.server}/api/v2.0/companies({self.company_id})/{entity}"
        identity = row.get("no") or row.get("number")
        if self.dry_run:
            print(f"DRY-RUN UPSERT {entity}/{identity}")
            return
        escaped = identity.replace("'", "''")
        found = self.request("GET", base, params={"$filter": f"number eq '{escaped}'"}).get("value", [])
        if found:
            self.request("PATCH", f"{base}({found[0]['id']})", json=row,
                         headers={"If-Match": found[0].get("@odata.etag", "*")})
        else:
            self.request("POST", base, json=row)

    def upsert_custom(self, entity, row):
        """Upsert a row through a writable Greencom company-scoped API page."""
        base = f"{self.server}/api/greencom/autonomousErp/v1.0/companies({self.company_id})/{entity}"
        identity = row["no"]
        if self.dry_run:
            print(f"DRY-RUN UPSERT custom {entity}/{identity}")
            return
        escaped = identity.replace("'", "''")
        found = self.request("GET", base, params={"$filter": f"no eq '{escaped}'"}).get("value", [])
        body = dict(row)
        if found:
            self.request("PATCH", f"{base}({found[0]['id']})", json=body,
                         headers={"If-Match": found[0].get("@odata.etag", "*")})
        else:
            self.request("POST", base, json=body)

    def seed(self):
        self.resolve_company()
        for row in CUSTOMERS:
            self.upsert_custom("customers", {"no": row["no"], "name": row["name"],
                                              "phoneNo": row["phoneNo"], "creditLimitLcy": row["creditLimitLcy"]})
        for row in VENDORS:
            self.upsert_custom("vendors", {"no": row["no"], "name": row["name"]})
        for row in ITEMS:
            self.upsert_custom("items", {"no": row["no"], "description": row["description"],
                                          "baseUnitOfMeasure": "PCS", "unitPrice": row["unitPrice"],
                                          "lastDirectCost": row["lastDirectCost"], "reorderPoint": row["reorderPoint"]})
        for row in RESOURCES:
            self.upsert_custom("resources", {"no": row["no"], "name": row["name"],
                                              "baseUnitOfMeasure": "HOUR", "unitCost": row["unitPrice"],
                                              "unitPrice": row["unitPrice"], "blocked": False})
        print(f"Seed complete for {self.company_name} ({self.company_id}).")


def minimal_pdf(title, lines):
    """Produce a tiny valid PDF without requiring reportlab."""
    text = "BT /F1 12 Tf 48 760 Td " + " Tj 0 -18 Td ".join("(" + line.replace("(", "\\(").replace(")", "\\)") + ")" for line in [title, *lines]) + " ET"
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
               f"<< /Length {len(text.encode())} >>\nstream\n{text}\nendstream".encode(), b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out = bytearray(b"%PDF-1.4\n"); offsets = [0]
    for i, obj in enumerate(objects, 1): offsets.append(len(out)); out.extend(f"{i} 0 obj\n".encode()); out.extend(obj); out.extend(b"\nendobj\n")
    xref = len(out); out.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode()); out.extend(b"".join(f"{n:010d} 00000 n \n".encode() for n in offsets[1:])); out.extend(f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()); return bytes(out)


def generate_demo_files(directory=SAMPLE_DIR):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "Quote_Mfano_Competitive.pdf").write_bytes(minimal_pdf("Supplier Quote - Mfano", ["ERP-POS01 | 2 | KES 24500", "Freight KES 1200 | Valid 30 days"]))
    (directory / "Invoice_Mfano_eTIMS_Valid.pdf").write_bytes(minimal_pdf("Tax Invoice - Mfano", ["KRA PIN P051234567X", "eTIMS CU Invoice No. 004092817000018492", "ERP-POS01 | 2 | KES 24500"]))
    (directory / "Invoice_Missing_eTIMS.pdf").write_bytes(minimal_pdf("Tax Invoice - Missing CU", ["KRA PIN P051234567X", "ERP-POS01 | 2 | KES 24500"]))
    try:
        from openpyxl import Workbook
        book = Workbook(); sheet = book.active; sheet.append(["vendorNo", "itemNo", "quantity", "quotedUnitCost"]); sheet.append(["V-KE002", "ERP-POS01", 2, 24500 * 1.115]); book.save(directory / "Quote_RiftValley_PriceHike.xlsx")
    except Exception:
        (directory / "Quote_RiftValley_PriceHike.xlsx").write_text("vendorNo,itemNo,quantity,quotedUnitCost\nV-KE002,ERP-POS01,2,27317.50\n", encoding="utf-8")
    (directory / "MPesa_Statement_Batch.csv").write_text("transactionRef,payerName,payerPhone,amountKes,paymentDate\nMPESA-001,Savannah Retail Group Ltd,+254712345678,12500,2026-12-09\nMPESA-002,Kibo Logistics & Cold Chain,0722987654,18500,2026-12-09\n", encoding="utf-8")
    return sorted(p.name for p in directory.glob("*"))


def main():
    parser = argparse.ArgumentParser(description="Seed Greencom Enterprise Ltd demo data and documents.")
    parser.add_argument("--dry-run", action="store_true", help="Validate and print writes without connecting to BC.")
    args = parser.parse_args()
    files = generate_demo_files()
    print("Generated demo files:", ", ".join(files))
    Seeder(dry_run=args.dry_run).seed()


if __name__ == "__main__":
    main()
