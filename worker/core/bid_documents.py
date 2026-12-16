"""Extract supplier evidence locally. Structured quotation tables do not require a model."""

import csv
from io import BytesIO, StringIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import simplejson
from openpyxl import load_workbook
from pypdf import PdfReader

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_TEXT = 160_000


def extract_quote_text(filename: str, data: bytes) -> str:
    """Read PDF text or workbook cell values without executing formulas or opening external links."""
    if not data or len(data) > MAX_FILE_BYTES:
        raise ValueError("Each quotation must be nonempty and at most 10 MiB.")
    suffix = Path(filename).suffix.lower()
    if suffix not in {".pdf", ".xlsx"}:
        raise ValueError("Quotation files must be PDF or XLSX.")
    try:
        if suffix == ".pdf":
            pdf = PdfReader(BytesIO(data))
            if pdf.is_encrypted or len(pdf.pages) > 100:
                raise ValueError("Supply an unlocked quotation PDF of at most 100 pages.")
            output = StringIO()
            for page in pdf.pages:
                output.write(page.extract_text() or "")
                output.write("\n")
                if output.tell() > MAX_TEXT:
                    raise ValueError("Quotation text is too large.")
            text = output.getvalue()
        else:
            text = workbook_text(data)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Could not read the {suffix} quotation.") from exc
    if not text.strip() or len(text) > MAX_TEXT:
        raise ValueError("Supply selectable quotation text or a smaller workbook. Image-only scans need OCR first.")
    return text.strip()


def workbook_text(data: bytes) -> str:
    """Use openpyxl for workbook types and strings, and original numeric XML literals for prices.

    Excel stores decimal tokens in worksheet XML. openpyxl normally materializes
    fractional cells as floats. Reading their stored tokens preserves the supplier's precision.
    """
    output = StringIO()
    writer = csv.writer(output, delimiter="\t", lineterminator="\n")
    with ZipFile(BytesIO(data)) as archive:
        if sum(info.file_size for info in archive.infolist()) > 40 * 1024 * 1024:
            raise ValueError("The expanded quotation workbook exceeds 40 MiB.")
        book = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
        try:
            for sheet in book.worksheets:
                if sheet.sheet_state != "visible":
                    continue
                # ReadOnlyWorksheet retains the actual relationship-resolved part path,
                # including workbooks whose sheet parts are not numbered sequentially.
                part = ElementTree.fromstring(archive.read(sheet._worksheet_path))
                numeric = {cell.get("r"): cell.findtext("{*}v") for cell in part.iterfind(".//{*}c")
                           if cell.get("t", "n") == "n"}
                if (sheet.max_row or 0) > 10000 or (sheet.max_column or 0) > 100:
                    raise ValueError("Quotation sheets support up to 10,000 rows and 100 columns.")
                for row in sheet.iter_rows():
                    values = []
                    for cell in row:
                        if cell.data_type in {"n", "f"}:
                            value = numeric.get(getattr(cell, "coordinate", None))
                            if cell.data_type == "f" and value in (None, ""):
                                raise ValueError("Save calculated numeric formula results or export the final values.")
                        else:
                            value = cell.value
                        values.append("" if value is None else str(value))
                    while values and not values[-1]:
                        values.pop()
                    if values:
                        writer.writerow(values)
                    if output.tell() > MAX_TEXT:
                        raise ValueError("Quotation text is too large.")
        finally:
            book.close()
    return output.getvalue()


def native_bids(text: str) -> list[dict] | None:
    """Recognize embedded bid JSON and named quote columns in Excel, CSV-like or whitespace PDF tables."""
    if text.lstrip().startswith(("{", "[")):
        value = simplejson.loads(text, use_decimal=True)
        if isinstance(value, list):
            return value
        return value.get("vendorBids", [value])
    first = text.splitlines()[0]
    if "\t" in first or "," in first:
        rows = list(csv.reader(StringIO(text), delimiter="\t" if "\t" in first else ","))
    else:
        rows = [line.split() for line in text.splitlines()]
    header = [field.strip() for field in rows[0]]
    if not {"vendorNo", "itemNo", "quantity", "quotedUnitCost"} <= set(header):
        return None
    supported = {"vendorNo", "itemNo", "quantity", "quotedUnitCost", "leadTimeDays", "freightKes", "currency"}
    if len(set(header)) != len(header):
        raise ValueError("The bid table contains duplicate headings.")
    if set(header) - supported:
        return None
    bids = {}
    for cells in rows[1:]:
        if not cells or cells == header:
            continue
        if any(value.strip() for value in cells[len(header):]):
            raise ValueError("A quoted row has values outside the table headings.")
        fields = {key: val.strip() for key, val in zip(header, cells) if val.strip()}
        if not {"vendorNo", "itemNo", "quantity", "quotedUnitCost"} <= fields.keys():
            raise ValueError("A quote row is missing its vendor, item, quantity or cost.")
        vendor = fields["vendorNo"].upper()
        bid = bids.setdefault(vendor, {"vendorNo": vendor, "lines": []})
        for key in ("leadTimeDays", "freightKes", "currency"):
            if key in fields:
                if key in bid and bid[key] != fields[key]:
                    raise ValueError(f"Inconsistent {key} for supplier {vendor}.")
                bid[key] = fields[key]
        bid["lines"].append({key: fields[key] for key in ("itemNo", "quantity", "quotedUnitCost")})
    return list(bids.values())
