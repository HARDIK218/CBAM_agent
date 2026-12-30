from __future__ import annotations

import base64
import csv
import io
import json
import re
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Optional

import httpx
import openpyxl
from pypdf import PdfReader

from backend.app.config import get_settings
from backend.app.engines.unit_normalizer import (
    infer_unit_from_header,
    map_itchs_to_eu_cn,
    parse_indian_date,
    parse_indian_decimal,
    resolve_header_3tier,
)


@dataclass
class ExtractedField:
    name: str
    value: Any
    unit: Optional[str] = None
    confidence: float = 0.99
    source_page: int = 1
    extraction_method: str = "DIGITAL_NATIVE"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class OCRCrossCheckResult:
    check_name: str
    passed: bool
    severity: str  # BLOCKER | WARNING
    message: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ParsedProductionRow:
    production_date: Optional[date]
    raw_fields: dict[str, str]
    canonical_values: dict[str, tuple[Decimal, str, str]]  # field -> (value, raw_unit, raw_header)
    header_resolution_tiers: dict[str, str] = field(default_factory=dict)


@dataclass
class ParsedProductionWorkbook:
    filename: str
    sheet_name: str
    metadata: dict[str, str]
    rows: list[ParsedProductionRow]
    header_map: dict[str, dict[str, Optional[str]]]


@dataclass
class ParsedShippingBill:
    shipping_bill_no: str
    shipment_date: date
    buyer_name: str
    buyer_eori: str
    buyer_country: str
    buyer_email: str
    itc_hs_code: str
    eu_cn_code: str
    is_cbam_covered: bool
    quantity_tonnes: Decimal
    production_route: str


@dataclass
class ParsedEvidenceDocument:
    filename: str
    doc_kind: str
    extracted_text: str
    extracted_fields: dict[str, Any]
    extraction_mode: str = "DIGITAL_NATIVE"
    structured_fields: list[ExtractedField] = field(default_factory=list)
    cross_checks: list[OCRCrossCheckResult] = field(default_factory=list)
    needs_ocr_review: bool = False


@dataclass
class ParsedSupplierSEESheet:
    filename: str
    supplier_name: str
    supplier_un_locode: str
    precursor_cn_code: str
    reporting_period: str
    actual_direct_see: Decimal
    actual_indirect_see: Decimal
    verifier_ref: str


def _quarter_date_bounds(reporting_period: Optional[str]) -> Optional[tuple[date, date]]:
    if not reporting_period:
        return None
    m = re.match(r"^(20\d{2})-Q([1-4])$", reporting_period.strip().upper())
    if not m:
        return None
    year = int(m.group(1))
    q = int(m.group(2))
    start_month = (q - 1) * 3 + 1
    if q == 1:
        return date(year, 1, 1), date(year, 3, 31)
    if q == 2:
        return date(year, 4, 1), date(year, 6, 30)
    if q == 3:
        return date(year, 7, 1), date(year, 9, 30)
    return date(year, 10, 1), date(year, 12, 31)


def run_post_extraction_crosschecks(
    extracted_fields: dict[str, Any],
    structured_fields: list[ExtractedField],
    reporting_period: Optional[str] = None,
) -> list[OCRCrossCheckResult]:
    """Deterministic post-extraction validation checks on OCR/PDF extracted fields."""
    checks: list[OCRCrossCheckResult] = []

    # 1. Confidence gate (< 0.85 triggers human review WARNING)
    low_conf = [f for f in structured_fields if f.confidence < 0.85]
    if low_conf:
        names = ", ".join(f"{f.name} ({f.confidence:.2f})" for f in low_conf)
        checks.append(
            OCRCrossCheckResult(
                check_name="OCR_CONFIDENCE_THRESHOLD",
                passed=False,
                severity="WARNING",
                message=f"Low extraction confidence (<0.85) on field(s): {names}. Human verification required.",
            )
        )

    # 2. Meter math: closing_reading - opening_reading == consumption_kwh
    if (
        extracted_fields.get("opening_reading") is not None
        and extracted_fields.get("closing_reading") is not None
        and extracted_fields.get("consumption_kwh") is not None
    ):
        try:
            op_r = parse_indian_decimal(extracted_fields["opening_reading"])
            cl_r = parse_indian_decimal(extracted_fields["closing_reading"])
            billed = parse_indian_decimal(extracted_fields["consumption_kwh"])
            expected = cl_r - op_r
            passed = abs(expected - billed) <= Decimal("1")
            checks.append(
                OCRCrossCheckResult(
                    check_name="METER_READING_RECONCILIATION",
                    passed=passed,
                    severity="BLOCKER",
                    message=(
                        f"Meter reconciliation OK: {cl_r} - {op_r} = {expected} kWh (billed {billed} kWh)."
                        if passed
                        else f"Meter reconciliation FAILED: {cl_r} - {op_r} = {expected} kWh != billed {billed} kWh."
                    ),
                )
            )
        except ValueError as exc:
            checks.append(
                OCRCrossCheckResult(
                    check_name="METER_READING_RECONCILIATION",
                    passed=False,
                    severity="BLOCKER",
                    message=f"Invalid meter reading values: {exc}",
                )
            )

    # 3. Positive non-zero check on numeric energy/mass/NCV fields
    for key in ("consumption_kwh", "tested_ncv_gj_per_tonne", "quarterly_generation_mwh"):
        if key in extracted_fields and extracted_fields[key] is not None:
            try:
                val = parse_indian_decimal(extracted_fields[key])
                if val <= Decimal("0"):
                    checks.append(
                        OCRCrossCheckResult(
                            check_name=f"POSITIVE_NONZERO_{key.upper()}",
                            passed=False,
                            severity="BLOCKER",
                            message=f"Extracted {key} ({val}) must be strictly positive and non-zero.",
                        )
                    )
            except ValueError:
                checks.append(
                    OCRCrossCheckResult(
                        check_name=f"NUMERIC_FORMAT_{key.upper()}",
                        passed=False,
                        severity="BLOCKER",
                        message=f"Extracted {key} ({extracted_fields[key]!r}) is not a valid number.",
                    )
                )

    # 4. Bill date within reporting quarter
    bounds = _quarter_date_bounds(reporting_period)
    if bounds and extracted_fields.get("bill_date"):
        try:
            bd = parse_indian_date(extracted_fields["bill_date"])
            in_q = bounds[0] <= bd <= bounds[1]
            if not in_q:
                checks.append(
                    OCRCrossCheckResult(
                        check_name="BILL_DATE_IN_QUARTER",
                        passed=False,
                        severity="WARNING",
                        message=f"Extracted bill date {bd.isoformat()} lies outside reporting quarter {reporting_period} ({bounds[0]} to {bounds[1]}).",
                    )
                )
        except ValueError:
            checks.append(
                OCRCrossCheckResult(
                    check_name="BILL_DATE_FORMAT",
                    passed=False,
                    severity="WARNING",
                    message=f"Could not parse extracted bill date '{extracted_fields['bill_date']}'.",
                )
            )

    # 5. Meter / CN format sanity
    if extracted_fields.get("meter_id"):
        mid = str(extracted_fields["meter_id"]).strip()
        if not re.match(r"^[A-Z0-9\-/]{4,32}$", mid, re.I):
            checks.append(
                OCRCrossCheckResult(
                    check_name="METER_ID_FORMAT",
                    passed=False,
                    severity="WARNING",
                    message=f"Meter ID '{mid}' does not match standard alphanumeric format.",
                )
            )

    return checks


class DocumentParserProvider(ABC):
    @abstractmethod
    def parse_production_log(self, file_bytes: bytes, filename: str) -> ParsedProductionWorkbook:
        """Extract raw rows and apply 3-tier deterministic header mapping."""

    @abstractmethod
    def parse_shipping_bills(self, file_bytes: bytes, filename: str) -> list[ParsedShippingBill]:
        """Parse export shipping bills CSV and map Indian ITC-HS -> EU CN."""

    @abstractmethod
    def parse_evidence_pdf(
        self,
        file_bytes: bytes,
        filename: str,
        reporting_period: Optional[str] = None,
    ) -> ParsedEvidenceDocument:
        """Extract structured verifiable fields from evidence PDFs or scanned images."""

    @abstractmethod
    def parse_supplier_see_sheet(self, file_bytes: bytes, filename: str) -> ParsedSupplierSEESheet:
        """Extract Tier-2 supplier verified SEE data from Excel sheet."""


class DeterministicLocalParser(DocumentParserProvider):
    """Offline-safe deterministic parser for real Excel, CSV, and digital ReportLab PDFs."""

    def parse_production_log(self, file_bytes: bytes, filename: str) -> ParsedProductionWorkbook:
        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
        ws = wb.active
        metadata: dict[str, str] = {}
        header_row_idx = 1

        all_rows = list(ws.iter_rows(values_only=True))
        for idx, row in enumerate(all_rows[:12], start=1):
            non_empty = [str(c).strip() for c in row if c is not None and str(c).strip()]
            if len(non_empty) == 2 and non_empty[0].endswith(":"):
                metadata[non_empty[0].rstrip(":").strip().lower()] = non_empty[1]
            elif len(non_empty) >= 4:
                header_row_idx = idx
                break

        raw_headers = [
            str(c).strip() if c is not None else ""
            for c in all_rows[header_row_idx - 1]
        ]

        header_map: dict[str, dict[str, Optional[str]]] = {}
        col_resolution: list[tuple[int, str, Optional[str], str, Optional[str]]] = []
        for col_idx, raw_h in enumerate(raw_headers):
            if not raw_h:
                continue
            canonical, tier, inferred_unit = resolve_header_3tier(raw_h)
            header_map[raw_h] = {
                "canonical": canonical,
                "tier": tier,
                "inferred_unit": inferred_unit,
            }
            col_resolution.append((col_idx, raw_h, canonical, tier, inferred_unit))

        parsed_rows: list[ParsedProductionRow] = []
        for row in all_rows[header_row_idx:]:
            if not any(c is not None and str(c).strip() != "" for c in row):
                continue
            first_cell = str(row[0]).strip().lower() if row and row[0] is not None else ""
            if first_cell in {"total", "totals", "sum", "grand total"}:
                continue

            prod_date: Optional[date] = None
            raw_fields: dict[str, str] = {}
            canonical_values: dict[str, tuple[Decimal, str, str]] = {}
            tiers: dict[str, str] = {}

            for col_idx, raw_h, canonical, tier, inferred_unit in col_resolution:
                if col_idx >= len(row):
                    continue
                val = row[col_idx]
                if val is None or str(val).strip() == "":
                    continue
                raw_fields[raw_h] = str(val).strip()
                if not canonical:
                    continue
                tiers[canonical] = tier
                if canonical == "production_date":
                    try:
                        prod_date = parse_indian_date(val)
                    except ValueError:
                        prod_date = None
                elif canonical in {"cn_code", "itc_hs_code", "buyer_name", "buyer_eori", "shipping_bill_no"}:
                    continue
                else:
                    dec_val = parse_indian_decimal(val)
                    unit = inferred_unit or infer_unit_from_header(str(val)) or "t"
                    if canonical not in canonical_values:
                        canonical_values[canonical] = (dec_val, unit, raw_h)
                    elif canonical_values[canonical][1].lower() != "t" and unit.lower() == "t":
                        canonical_values[canonical] = (dec_val, unit, raw_h)

            if canonical_values:
                parsed_rows.append(
                    ParsedProductionRow(
                        production_date=prod_date,
                        raw_fields=raw_fields,
                        canonical_values=canonical_values,
                        header_resolution_tiers=tiers,
                    )
                )

        return ParsedProductionWorkbook(
            filename=filename,
            sheet_name=ws.title,
            metadata=metadata,
            rows=parsed_rows,
            header_map=header_map,
        )

    def parse_shipping_bills(self, file_bytes: bytes, filename: str) -> list[ParsedShippingBill]:
        text = file_bytes.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        bills: list[ParsedShippingBill] = []
        for row in reader:
            if not row.get("shipping_bill_no"):
                continue
            itc_hs = str(row["itc_hs_code"]).strip()
            eu_cn, covered = map_itchs_to_eu_cn(itc_hs)
            qty = parse_indian_decimal(row.get("quantity_mt") or row.get("quantity_tonnes"))
            bills.append(
                ParsedShippingBill(
                    shipping_bill_no=str(row["shipping_bill_no"]).strip(),
                    shipment_date=parse_indian_date(row["shipment_date"]),
                    buyer_name=str(row["buyer_name"]).strip(),
                    buyer_eori=str(row["buyer_eori"]).strip(),
                    buyer_country=str(row.get("buyer_country", "DE")).strip(),
                    buyer_email=str(row.get("buyer_email", "")).strip(),
                    itc_hs_code=itc_hs,
                    eu_cn_code=eu_cn,
                    is_cbam_covered=covered,
                    quantity_tonnes=qty,
                    production_route=str(row.get("production_route", "DRI-EAF")).strip(),
                )
            )
        return bills

    def _extract_from_text(
        self,
        text: str,
        filename: str,
        extraction_mode: str = "DIGITAL_NATIVE",
        base_confidence: float = 0.96,
        reporting_period: Optional[str] = None,
    ) -> ParsedEvidenceDocument:
        fields: dict[str, Any] = {}
        structured: list[ExtractedField] = []
        name_lower = filename.lower()

        def add_f(name: str, val: Any, unit: Optional[str] = None, conf: float = base_confidence) -> None:
            fields[name] = val
            structured.append(
                ExtractedField(
                    name=name,
                    value=val,
                    unit=unit,
                    confidence=round(conf, 2),
                    source_page=1,
                    extraction_method=extraction_mode,
                )
            )

        # Common bill date extraction
        bd_match = re.search(r"Bill\s*Date(?:\s*:\s*|\s+)([0-9]{2}[/\-][0-9]{2}[/\-][0-9]{4}|[0-9]{4}-[0-9]{2}-[0-9]{2})", text, re.I)
        if bd_match:
            add_f("bill_date", bd_match.group(1), "date", base_confidence)

        if "electricity" in name_lower or "msedcl" in name_lower or "discom" in name_lower:
            doc_kind = "UTILITY_BILL"
            meter = re.search(r"Meter\s*ID(?:\s*:\s*|\s+)([A-Z0-9\-]+)", text, re.I)
            opening = re.search(r"Opening\s*Reading(?:\s*:\s*|\s+)([0-9,]+\.?[0-9]*)", text, re.I)
            closing = re.search(r"Closing\s*Reading(?:\s*:\s*|\s+)([0-9,]+\.?[0-9]*)", text, re.I)
            kwh = re.search(r"Consumption(?:\s*:\s*|\s+)([0-9,]+\.?[0-9]*)\s*kWh", text, re.I)
            if meter:
                add_f("meter_id", meter.group(1), None, base_confidence)
            if opening:
                add_f("opening_reading", str(parse_indian_decimal(opening.group(1))), "kWh", base_confidence)
            if closing:
                add_f("closing_reading", str(parse_indian_decimal(closing.group(1))), "kWh", base_confidence)
            if kwh:
                add_f("consumption_kwh", str(parse_indian_decimal(kwh.group(1))), "kWh", base_confidence)
        elif "ncv" in name_lower or "sgs" in name_lower or "lab" in name_lower:
            doc_kind = "NCV_LAB_CERT"
            ncv = re.search(r"Tested\s*NCV(?:\s*:\s*|\s+)([0-9.]+)\s*GJ/t", text, re.I)
            carbon = re.search(r"Carbon\s*Content(?:\s*:\s*|\s+)([0-9.]+)\s*%", text, re.I)
            cert = re.search(r"Certificate\s*No(?:\s*:\s*|\s+)([A-Z0-9\-/]+)", text, re.I)
            if ncv:
                add_f("tested_ncv_gj_per_tonne", ncv.group(1), "GJ/t", base_confidence)
            if carbon:
                add_f("carbon_content_pct", carbon.group(1), "%", base_confidence)
            if cert:
                add_f("certificate_no", cert.group(1), None, base_confidence)
        elif "scrap" in name_lower or "weighbridge" in name_lower:
            doc_kind = "WEIGHBRIDGE_LOG"
            scrap = re.search(r"Saleable\s*Scrap(?:\s*:\s*|\s+)([0-9,.]+)\s*MT", text, re.I)
            loss = re.search(r"Process\s*Loss(?:\s*:\s*|\s+)([0-9,.]+)\s*MT", text, re.I)
            if scrap:
                add_f("saleable_scrap_mt", str(parse_indian_decimal(scrap.group(1))), "t", base_confidence)
            if loss:
                add_f("process_loss_mt", str(parse_indian_decimal(loss.group(1))), "t", base_confidence)
        elif "ppa" in name_lower or "solar" in name_lower:
            doc_kind = "PPA_CONTRACT"
            cap = re.search(r"Contracted\s*Capacity(?:\s*:\s*|\s+)([0-9.]+)\s*MW", text, re.I)
            mwh = re.search(r"Quarterly\s*Generation(?:\s*:\s*|\s+)([0-9,.]+)\s*MWh", text, re.I)
            add_f("physical_direct_link", "direct-line" in text.lower() or "captive" in text.lower(), None, base_confidence)
            add_f("no_double_counting_irec", "no double-counting" in text.lower(), None, base_confidence)
            if cap:
                add_f("contracted_capacity_mw", cap.group(1), "MW", base_confidence)
            if mwh:
                add_f("quarterly_generation_mwh", str(parse_indian_decimal(mwh.group(1))), "MWh", base_confidence)
        else:
            doc_kind = "OTHER"

        cross_checks = run_post_extraction_crosschecks(
            fields, structured, reporting_period=reporting_period
        )
        needs_review = any(not c.passed for c in cross_checks) or any(
            f.confidence < 0.85 for f in structured
        )
        return ParsedEvidenceDocument(
            filename=filename,
            doc_kind=doc_kind,
            extracted_text=text,
            extracted_fields=fields,
            extraction_mode=extraction_mode,
            structured_fields=structured,
            cross_checks=cross_checks,
            needs_ocr_review=needs_review,
        )

    def parse_evidence_pdf(
        self,
        file_bytes: bytes,
        filename: str,
        reporting_period: Optional[str] = None,
    ) -> ParsedEvidenceDocument:
        lower = filename.lower()
        # Handle plain text evidence files cleanly
        if lower.endswith(".txt"):
            text = file_bytes.decode("utf-8", errors="ignore")
            return self._extract_from_text(text, filename, "DIGITAL_NATIVE", 0.94, reporting_period)
        # Image uploads have no digital text layer -> honest offline fallback with low confidence
        if lower.endswith((".png", ".jpg", ".jpeg")):
            return self._extract_from_text(
                "",
                filename,
                extraction_mode="OFFLINE_IMAGE_FALLBACK",
                base_confidence=0.62,
                reporting_period=reporting_period,
            ) if False else ParsedEvidenceDocument(
                filename=filename,
                doc_kind="SCANNED_IMAGE",
                extracted_text="",
                extracted_fields={"note": "Image requires Vision/OCR API key (OPENAI_API_KEY or LLAMA_CLOUD_API_KEY) or manual review."},
                extraction_mode="OFFLINE_IMAGE_FALLBACK",
                structured_fields=[
                    ExtractedField(
                        name="manual_ocr_required",
                        value="IMAGE_NOT_OCR_PARSED_OFFLINE",
                        unit=None,
                        confidence=0.55,
                        source_page=1,
                        extraction_method="OFFLINE_IMAGE_FALLBACK",
                    )
                ],
                cross_checks=[
                    OCRCrossCheckResult(
                        check_name="OCR_CONFIDENCE_THRESHOLD",
                        passed=False,
                        severity="WARNING",
                        message="Scanned image uploaded in offline mode without Vision API key. Verify values manually before sign-off.",
                    )
                ],
                needs_ocr_review=True,
            )

        reader = PdfReader(io.BytesIO(file_bytes))
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
        if len(text.strip()) < 25:
            return ParsedEvidenceDocument(
                filename=filename,
                doc_kind="SCANNED_PDF",
                extracted_text=text,
                extracted_fields={"note": "PDF text layer empty/scanned; routed for OCR review."},
                extraction_mode="OFFLINE_IMAGE_FALLBACK",
                structured_fields=[
                    ExtractedField(
                        name="scanned_pdf_layer",
                        value="EMPTY_TEXT_LAYER",
                        unit=None,
                        confidence=0.50,
                        source_page=1,
                        extraction_method="OFFLINE_IMAGE_FALLBACK",
                    )
                ],
                cross_checks=[
                    OCRCrossCheckResult(
                        check_name="OCR_CONFIDENCE_THRESHOLD",
                        passed=False,
                        severity="WARNING",
                        message="PDF appears scanned (empty digital text layer). Configure Vision/LlamaParse key or enter figures manually.",
                    )
                ],
                needs_ocr_review=True,
            )
        return self._extract_from_text(text, filename, "DIGITAL_NATIVE", 0.96, reporting_period)

    def parse_supplier_see_sheet(self, file_bytes: bytes, filename: str) -> ParsedSupplierSEESheet:
        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
        ws = wb.active
        kv: dict[str, str] = {}
        for row in ws.iter_rows(values_only=True):
            if row and row[0] is not None and len(row) > 1 and row[1] is not None:
                kv[str(row[0]).strip().lower().rstrip(":")] = str(row[1]).strip()

        return ParsedSupplierSEESheet(
            filename=filename,
            supplier_name=kv.get("supplier legal name", "Unknown Supplier"),
            supplier_un_locode=kv.get("un/locode", "INPNQ"),
            precursor_cn_code=kv.get("cbam cn code", "72011000"),
            reporting_period=kv.get("reporting period", "2026-Q4"),
            actual_direct_see=parse_indian_decimal(kv.get("actual direct see (tco2/t)", "0")),
            actual_indirect_see=parse_indian_decimal(kv.get("actual indirect see (tco2/t)", "0")),
            verifier_ref=kv.get("verifier / internal ref", "PENDING_AUDIT"),
        )


class MultimodalDocumentParser(DocumentParserProvider):
    """Production multimodal parser: lossless digital first, then OpenAI Vision or LlamaParse REST.

    Cleanly degrades to DeterministicLocalParser offline with explicit extraction_mode metadata
    and confidence < 0.85 review gating whenever scanned images lack live API credentials.
    """

    def __init__(self, openai_api_key: str = "", llama_cloud_api_key: str = "") -> None:
        self.openai_api_key = openai_api_key
        self.llama_cloud_api_key = llama_cloud_api_key
        self._digital = DeterministicLocalParser()

    def parse_production_log(self, file_bytes: bytes, filename: str) -> ParsedProductionWorkbook:
        return self._digital.parse_production_log(file_bytes, filename)

    def parse_shipping_bills(self, file_bytes: bytes, filename: str) -> list[ParsedShippingBill]:
        return self._digital.parse_shipping_bills(file_bytes, filename)

    def parse_supplier_see_sheet(self, file_bytes: bytes, filename: str) -> ParsedSupplierSEESheet:
        return self._digital.parse_supplier_see_sheet(file_bytes, filename)

    def _call_openai_vision(self, file_bytes: bytes, filename: str, reporting_period: Optional[str]) -> Optional[ParsedEvidenceDocument]:
        if not self.openai_api_key:
            return None
        lower = filename.lower()
        mime = "image/png" if lower.endswith(".png") else "image/jpeg"
        b64 = base64.b64encode(file_bytes).decode("ascii")
        try:
            resp = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {self.openai_api_key}", "Content-Type": "application/json"},
                json={
                    "model": "gpt-4o-mini",
                    "temperature": 0,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                "Extract ONLY visibly printed fields from this Indian factory bill/lab certificate "
                                "as JSON: {\"doc_kind\": \"UTILITY_BILL|NCV_LAB_CERT|WEIGHBRIDGE_LOG|PPA_CONTRACT|OTHER\", "
                                "\"fields\": [{\"name\": \"...\", \"value\": \"...\", \"unit\": \"...\", \"confidence\": 0.0-1.0}]}. "
                                "Never compute emissions or invent missing values."
                            ),
                        },
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": f"Extract fields from {filename}."},
                                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                            ],
                        },
                    ],
                },
                timeout=30.0,
            )
            resp.raise_for_status()
            parsed = json.loads(resp.json()["choices"][0]["message"]["content"])
            structured = [
                ExtractedField(
                    name=str(f["name"]),
                    value=f["value"],
                    unit=f.get("unit"),
                    confidence=float(f.get("confidence", 0.80)),
                    source_page=1,
                    extraction_method="OPENAI_VISION",
                )
                for f in parsed.get("fields", [])
            ]
            fields = {f.name: f.value for f in structured}
            checks = run_post_extraction_crosschecks(fields, structured, reporting_period)
            return ParsedEvidenceDocument(
                filename=filename,
                doc_kind=parsed.get("doc_kind", "OTHER"),
                extracted_text=json.dumps(parsed),
                extracted_fields=fields,
                extraction_mode="OPENAI_VISION",
                structured_fields=structured,
                cross_checks=checks,
                needs_ocr_review=any(not c.passed for c in checks) or any(f.confidence < 0.85 for f in structured),
            )
        except Exception:
            return None

    def _call_llamaparse_rest(self, file_bytes: bytes, filename: str, reporting_period: Optional[str]) -> Optional[ParsedEvidenceDocument]:
        if not self.llama_cloud_api_key:
            return None
        try:
            up = httpx.post(
                "https://api.cloud.llamaindex.ai/api/v1/parsing/upload",
                headers={"Authorization": f"Bearer {self.llama_cloud_api_key}"},
                files={"file": (filename, file_bytes, "application/pdf")},
                timeout=30.0,
            )
            up.raise_for_status()
            job_id = up.json().get("id")
            if not job_id:
                return None
            # Single status check (production Celery worker polls longer jobs)
            res = httpx.get(
                f"https://api.cloud.llamaindex.ai/api/v1/parsing/job/{job_id}/result/text",
                headers={"Authorization": f"Bearer {self.llama_cloud_api_key}"},
                timeout=20.0,
            )
            if res.status_code != 200:
                return None
            return self._digital._extract_from_text(
                res.json().get("text", ""),
                filename,
                extraction_mode="LLAMAPARSE_API",
                base_confidence=0.88,
                reporting_period=reporting_period,
            )
        except Exception:
            return None

    def parse_evidence_pdf(
        self,
        file_bytes: bytes,
        filename: str,
        reporting_period: Optional[str] = None,
    ) -> ParsedEvidenceDocument:
        lower = filename.lower()
        # Step 1: Digital-native lossless path first
        if lower.endswith((".pdf", ".txt")):
            digital = self._digital.parse_evidence_pdf(file_bytes, filename, reporting_period=reporting_period)
            if digital.extraction_mode == "DIGITAL_NATIVE":
                return digital
            # Scanned PDF -> try LlamaParse REST API if configured
            if self.llama_cloud_api_key:
                lp = self._call_llamaparse_rest(file_bytes, filename, reporting_period)
                if lp:
                    return lp
            return digital

        # Step 2: Raster image -> OpenAI Vision if configured
        if lower.endswith((".png", ".jpg", ".jpeg")) and self.openai_api_key:
            vis = self._call_openai_vision(file_bytes, filename, reporting_period)
            if vis:
                return vis
        return self._digital.parse_evidence_pdf(file_bytes, filename, reporting_period=reporting_period)


# Backward-compatible alias
class LlamaParseVisionParser(MultimodalDocumentParser):
    def __init__(self, api_key: str) -> None:
        super().__init__(llama_cloud_api_key=api_key)


def get_parser_provider() -> DocumentParserProvider:
    settings = get_settings()
    if settings.openai_api_key or (settings.parser_provider == "llamaparse" and settings.llama_cloud_api_key):
        return MultimodalDocumentParser(
            openai_api_key=settings.openai_api_key,
            llama_cloud_api_key=settings.llama_cloud_api_key,
        )
    return DeterministicLocalParser()
