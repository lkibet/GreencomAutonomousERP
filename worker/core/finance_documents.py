"""Deterministic Finance document readers with retained hashes and decimal literals."""

import csv
import hashlib
import re
from io import BytesIO, StringIO
from pathlib import Path

import simplejson
from openpyxl import load_workbook
from pypdf import PdfReader

MAX_FILE_BYTES = 10 * 1024 * 1024
CU_PATTERN = re.compile(r"(?:eTIMS\s*CU|CU(?:\s*No)?)[\s:#-]*([A-Za-z0-9-]{10,})", re.I)


def _evidence(filename: str, data: bytes, method: str) -> dict:
    return {"filename": Path(filename).name, "sha256": hashlib.sha256(data).hexdigest(), "extraction": method}


def _text(filename: str, data: bytes) -> tuple[str, dict]:
    if not data or len(data) > MAX_FILE_BYTES:
        raise ValueError("Each Finance document must be nonempty and at most 10 MiB.")
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        try:
            reader = PdfReader(BytesIO(data))
            if reader.is_encrypted or len(reader.pages) > 100:
                raise ValueError("Supply an unlocked PDF of at most 100 pages.")
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("Could not read the supplier PDF.") from exc
        return text.strip(), _evidence(filename, data, "pdf")
    if suffix == ".json":
        try:
            return data.decode("utf-8"), _evidence(filename, data, "json")
        except UnicodeDecodeError as exc:
            raise ValueError("JSON Finance documents must be UTF-8.") from exc
    if suffix in {".csv", ".xlsx"}:
        return _table_text(suffix, data), _evidence(filename, data, suffix[1:])
    raise ValueError("Finance uploads must be PDF, JSON, CSV or XLSX.")


def _table_text(suffix: str, data: bytes) -> str:
    if suffix == ".csv":
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("CSV statements must be UTF-8.") from exc
    try:
        book = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
        output = StringIO()
        writer = csv.writer(output, delimiter="\t", lineterminator="\n")
        for sheet in book.worksheets:
            if sheet.sheet_state != "visible":
                continue
            for row in sheet.iter_rows():
                values = ["" if cell.value is None else str(cell.value) for cell in row]
                while values and not values[-1]:
                    values.pop()
                if values:
                    writer.writerow(values)
        book.close()
        return output.getvalue()
    except Exception as exc:
        raise ValueError("Could not read the Finance workbook.") from exc


def _rows(text: str) -> list[dict[str, str]]:
    first = text.splitlines()[0] if text.splitlines() else ""
    if "\t" in first:
        return list(csv.DictReader(StringIO(text), delimiter="\t"))
    if "," in first:
        return list(csv.DictReader(StringIO(text)))
    return []


def extract_supplier_invoice(filename: str, data: bytes) -> tuple[dict, dict]:
    """Extract a supplier invoice and require a valid eTIMS CU token."""
    text, evidence = _text(filename, data)
    suffix = Path(filename).suffix.lower()
    if suffix == ".json":
        try:
            payload = simplejson.loads(text, use_decimal=True)
        except ValueError as exc:
            raise ValueError("Supplier invoice JSON is invalid.") from exc
        if not isinstance(payload, dict):
            raise ValueError("Supplier invoice JSON must be an object.")
        payload.setdefault("evidence", evidence)
        return payload, evidence
    cu = CU_PATTERN.search(text)
    if not cu:
        raise ValueError("KRA eTIMS CU number was not found in the supplier invoice.")
    fields = {}
    labels = {
        "vendorNo": r"(?:vendor|supplier)\s*(?:no|number)?",
        "poNo": r"(?:purchase\s*order|PO)\s*(?:no|number)?",
        "vendorInvoiceNo": r"(?:vendor\s*)?invoice\s*(?:no|number)?",
    }
    for key, label in labels.items():
        match = re.search(label + r"\s*[:#-]?\s*([A-Za-z0-9/-]+)", text, re.I)
        if match:
            fields[key] = match.group(1)
    fields["etimsCuNo"] = cu.group(1)
    rows = _rows(text)
    if rows:
        fields["lines"] = [{"itemNo": row.get("itemNo", ""), "quantity": row.get("quantity", ""),
                            "unitCost": row.get("unitCost", row.get("directUnitCost", ""))}
                           for row in rows if row.get("itemNo")]
    if not fields.get("vendorNo") or not fields.get("poNo") or not fields.get("vendorInvoiceNo") or not fields.get("lines"):
        raise ValueError("Supplier invoice needs vendorNo, poNo, vendorInvoiceNo and named item lines.")
    fields["evidence"] = evidence
    return fields, evidence


def extract_payment_statement(filename: str, data: bytes) -> tuple[list[dict], dict]:
    """Extract payment rows from JSON, CSV or XLSX while retaining exact amount strings."""
    text, evidence = _text(filename, data)
    suffix = Path(filename).suffix.lower()
    if suffix == ".json":
        try:
            payload = simplejson.loads(text, use_decimal=True)
        except ValueError as exc:
            raise ValueError("Payment statement JSON is invalid.") from exc
        rows = payload.get("payments", payload) if isinstance(payload, dict) else payload
        if not isinstance(rows, list):
            raise ValueError("Payment statement JSON must contain a payments list.")
        return rows, evidence
    rows = _rows(text)
    if not rows:
        raise ValueError("Payment statement requires named CSV/XLSX columns.")
    required = {"transactionRef", "amountKes"}
    if not required <= set(rows[0]):
        raise ValueError("Payment statement needs transactionRef and amountKes columns.")
    return rows, evidence
