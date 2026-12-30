from __future__ import annotations

import difflib
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Literal, Optional, Tuple


QUANT_6 = Decimal("0.000001")
QUANT_4 = Decimal("0.0001")

# Deterministic 3-tier header resolution dictionary for messy Indian plant Excel logs
CANONICAL_HEADER_ALIASES: dict[str, list[str]] = {
    "production_date": [
        "date", "prod date", "production date", "log date", "entry date", "dt", "bill date",
        "shipment date", "sb date",
    ],
    "net_output_tonnes": [
        "qty mt", "net qty mt", "net wt", "net wt kgs", "net weight", "net output",
        "output mt", "finished qty", "production mt", "saleable qty mt", "qty (mt)",
        "net wt (kgs)", "finished good qty mt", "total output mt",
    ],
    "saleable_scrap_tonnes": [
        "saleable scrap", "scrap mt", "scrap qty", "scrap wt kgs", "recovered scrap mt",
        "by product scrap", "runner riser scrap", "mill scrap mt",
    ],
    "process_loss_tonnes": [
        "process loss", "scale loss", "oxidation loss", "slag loss mt", "melting loss",
        "burning loss", "invisible loss mt",
    ],
    "metallic_input_tonnes": [
        "metallic input", "charge mix mt", "total metal input", "input metal mt",
        "raw charge mt", "furnace charge mt", "scrap input mt", "billet input mt",
    ],
    "indian_steam_coal": [
        "coal cons", "coal cons.", "indian coal", "steam coal", "thermal coal",
        "coal consumption", "coal qty mt", "coal (mt)", "coal mt",
    ],
    "imported_coking_coal": [
        "coking coal", "imp coking coal", "imported coking coal", "met coal",
    ],
    "pet_coke": [
        "pet coke", "petcoke", "petroleum coke", "cpc mt",
    ],
    "natural_gas": [
        "natural gas", "png", "ng cons", "ng scm", "gas nm3", "natural gas scm",
    ],
    "furnace_oil": [
        "furnace oil ltrs", "furnace oil", "fo ltrs", "fo litres", "hfo", "heavy fuel oil",
        "fo cons", "fo qty",
    ],
    "diesel": [
        "diesel", "hsd", "hsd ltrs", "diesel litres", "dg diesel",
    ],
    "limestone_flux": [
        "limestone", "limestone flux", "caco3", "flux mt", "limestone qty mt",
    ],
    "graphite_electrodes": [
        "graphite electrodes", "electrode cons", "eaf electrodes", "graphite mt", "electrode kg",
    ],
    "grid_electricity": [
        "grid power kwh", "grid power", "msedcl kwh", "electricity kwh", "power cons kwh",
        "grid electricity", "eb power kwh", "grid mwh", "grid power mwh", "discom kwh",
    ],
    "captive_solar_ppa": [
        "solar ppa kwh", "captive solar", "renewable ppa", "solar power kwh", "ppa mwh",
        "solar ppa mwh", "green power kwh",
    ],
    "cn_code": [
        "cn code", "eu cn code", "cn8", "combined nomenclature",
    ],
    "itc_hs_code": [
        "itc hs", "itc-hs", "hs code", "itc hs code", "indian hs",
    ],
    "buyer_name": [
        "buyer", "buyer name", "importer", "eu buyer", "consignee", "customer",
    ],
    "buyer_eori": [
        "eori", "buyer eori", "eori number", "importer eori",
    ],
    "shipping_bill_no": [
        "shipping bill", "sb no", "shipping bill no", "sb number", "export bill",
    ],
}

# Deterministic Indian ITC-HS (8-digit) -> EU CN (8-digit) mapping
ITCHS_TO_EU_CN_MAP: dict[str, str] = {
    "72011000": "72011000",
    "72031000": "72031000",
    "72071110": "72071100",
    "72071190": "72071100",
    "72071100": "72071100",
    "72081000": "72081000",
    "72081010": "72081000",
    "72081090": "72081000",
    "72131010": "72131000",
    "72131090": "72131000",
    "72131000": "72131000",
    "73181500": "73181500",
    "73181590": "73181500",
    "76011010": "76011000",
    "76011000": "76011000",
    "76042100": "76042100",
    "76042190": "76042100",
    "76061200": "76061200",
    "25232910": "25232900",
    "25232900": "25232900",
    "31021000": "31021010",
    "31021010": "31021010",
}

COVERED_CBAM_CN_PREFIXES = ("72", "73", "76", "2523", "3102", "28041000")

# Exact Decimal SI conversion factors to target SI units
MASS_TO_TONNE_FACTORS: dict[str, Decimal] = {
    "t": Decimal("1"),
    "mt": Decimal("1"),
    "m.t": Decimal("1"),
    "m.t.": Decimal("1"),
    "tonne": Decimal("1"),
    "tonnes": Decimal("1"),
    "metric ton": Decimal("1"),
    "metric tonne": Decimal("1"),
    "kg": Decimal("0.001"),
    "kgs": Decimal("0.001"),
    "kilogram": Decimal("0.001"),
    "kilograms": Decimal("0.001"),
    "g": Decimal("0.000001"),
    "gm": Decimal("0.000001"),
    "gram": Decimal("0.000001"),
    "qtl": Decimal("0.1"),
    "quintal": Decimal("0.1"),
    "quintals": Decimal("0.1"),
    "lakh kg": Decimal("100"),
}

ELEC_TO_MWH_FACTORS: dict[str, Decimal] = {
    "mwh": Decimal("1"),
    "kwh": Decimal("0.001"),
    "unit": Decimal("0.001"),
    "units": Decimal("0.001"),
    "gwh": Decimal("1000"),
}


def _clean_header_token(header: str) -> str:
    text = header.strip().lower()
    text = re.sub(r"[_\-./()\[\]]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def infer_unit_from_header(header: str) -> Optional[str]:
    """Tier-3 deterministic unit extraction from column header text."""
    h = header.lower()
    patterns = [
        (r"\b(kwh|kw-h|kw h)\b", "kWh"),
        (r"\b(mwh|mw-h)\b", "MWh"),
        (r"\b(gwh)\b", "GWh"),
        (r"\b(gj)\b", "GJ"),
        (r"\b(ltrs|ltr|litres|liters|litre|liter|l)\b", "L"),
        (r"\b(kl|kilolitre|kiloliter)\b", "kL"),
        (r"\b(nm3|scm|m3|cbm)\b", "m3"),
        (r"\b(kgs|kg|kilogram|kilograms)\b", "kg"),
        (r"\b(qtl|quintal|quintals)\b", "qtl"),
        (r"\b(mt|m\.t\.?|tonnes|tonne|t)\b", "t"),
    ]
    for pat, unit in patterns:
        if re.search(pat, h):
            return unit
    return None


def resolve_header_3tier(raw_header: str) -> Tuple[Optional[str], str, Optional[str]]:
    """Deterministic 3-tier header mapper.

    Returns (canonical_field, tier_used, inferred_unit).
    tier_used in {"TIER_1_EXACT", "TIER_2_FUZZY", "TIER_3_UNIT_TOKEN", "UNRESOLVED"}.
    """
    cleaned = _clean_header_token(raw_header)
    inferred_unit = infer_unit_from_header(raw_header)

    # Tier 1: Exact normalized match
    for canonical, aliases in CANONICAL_HEADER_ALIASES.items():
        if cleaned == _clean_header_token(canonical):
            return canonical, "TIER_1_EXACT", inferred_unit
        for alias in aliases:
            if cleaned == _clean_header_token(alias):
                return canonical, "TIER_1_EXACT", inferred_unit

    # Tier 2: Substring / deterministic SequenceMatcher fuzzy match (>= 0.72)
    best_field: Optional[str] = None
    best_score: float = 0.0
    for canonical, aliases in CANONICAL_HEADER_ALIASES.items():
        for alias in aliases:
            norm_alias = _clean_header_token(alias)
            if norm_alias and (norm_alias in cleaned or cleaned in norm_alias) and len(norm_alias) >= 4:
                score = 0.85 if norm_alias in cleaned else 0.76
                if score > best_score:
                    best_score = score
                    best_field = canonical
            ratio = difflib.SequenceMatcher(None, cleaned, norm_alias).ratio()
            if ratio > best_score:
                best_score = ratio
                best_field = canonical
    if best_field and best_score >= 0.72:
        return best_field, "TIER_2_FUZZY", inferred_unit

    # Tier 3: Keyword + unit-token fallback
    keyword_rules = [
        (("coal", "steam"), "indian_steam_coal"),
        (("coking",), "imported_coking_coal"),
        (("pet", "coke"), "pet_coke"),
        (("furnace", "fo", "hfo"), "furnace_oil"),
        (("diesel", "hsd"), "diesel"),
        (("solar", "ppa", "renewable"), "captive_solar_ppa"),
        (("grid", "power", "elec", "msedcl", "discom"), "grid_electricity"),
        (("limestone", "flux", "caco3"), "limestone_flux"),
        (("graphite", "electrode"), "graphite_electrodes"),
        (("scrap",), "saleable_scrap_tonnes"),
        (("loss", "slag", "scale"), "process_loss_tonnes"),
    ]
    for tokens, canonical in keyword_rules:
        if any(tok in cleaned for tok in tokens):
            return canonical, "TIER_3_UNIT_TOKEN", inferred_unit

    return None, "UNRESOLVED", inferred_unit


def parse_indian_decimal(value: object) -> Decimal:
    """Parse Indian lakh/crore comma numbers (e.g. '1,25,000.50') or Western strings into Decimal."""
    if isinstance(value, Decimal):
        return value
    if value is None:
        raise ValueError("Cannot parse None as Decimal")
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        # Convert strictly through string representation to avoid binary float artifacts
        return Decimal(str(value))

    raw = str(value).strip()
    if not raw or raw in {"-", "—", "NA", "N/A", "nil", "NIL"}:
        return Decimal("0")

    # Strip trailing unit words or currency symbols if present
    cleaned = re.sub(r"[₹€$,\s]+", "", raw)
    # Remove any non-numeric trailing characters like "MT", "kg", "kWh", "%"
    cleaned = re.sub(r"(?i)(mt|kgs?|tonnes?|kwh|mwh|ltrs?|litres?|gj|%)$", "", cleaned).strip()
    # Keep sign and digits/decimal point
    cleaned = cleaned.replace("(", "-").replace(")", "")

    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid numeric value for Indian decimal parsing: {raw!r}") from exc


def parse_indian_date(value: object) -> date:
    """Parse Indian DD/MM/YYYY dates or ISO YYYY-MM-DD deterministically."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value).strip()
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d.%m.%Y", "%Y/%m/%d", "%d-%b-%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Unsupported date format: {s!r}")


def map_itchs_to_eu_cn(itc_hs_code: str) -> Tuple[str, bool]:
    """Deterministically map 8-digit Indian ITC-HS code to 8-digit EU CN code.

    Returns (eu_cn_code, is_cbam_covered).
    """
    code = re.sub(r"\D+", "", str(itc_hs_code))
    if len(code) == 6:
        code = code + "00"
    if len(code) != 8:
        raise ValueError(f"ITC-HS/CN code must have 8 digits, got {itc_hs_code!r}")
    mapped = ITCHS_TO_EU_CN_MAP.get(code, code)
    is_covered = any(mapped.startswith(prefix) for prefix in COVERED_CBAM_CN_PREFIXES)
    return mapped, is_covered


def normalize_mass_to_tonnes(value: Decimal, unit: str) -> Decimal:
    key = unit.strip().lower()
    if key not in MASS_TO_TONNE_FACTORS:
        raise ValueError(f"Unsupported mass unit: {unit!r}")
    return (value * MASS_TO_TONNE_FACTORS[key]).quantize(QUANT_6, rounding=ROUND_HALF_UP)


def normalize_electricity_to_mwh(value: Decimal, unit: str) -> Decimal:
    key = unit.strip().lower()
    if key == "gj":
        return (value / Decimal("3.6")).quantize(QUANT_6, rounding=ROUND_HALF_UP)
    if key not in ELEC_TO_MWH_FACTORS:
        raise ValueError(f"Unsupported electricity unit: {unit!r}")
    return (value * ELEC_TO_MWH_FACTORS[key]).quantize(QUANT_6, rounding=ROUND_HALF_UP)


def normalize_volume_to_tonnes(
    value: Decimal,
    unit: str,
    density_t_per_1000l: Optional[Decimal] = None,
    density_t_per_m3: Optional[Decimal] = None,
) -> Decimal:
    key = unit.strip().lower()
    if key in MASS_TO_TONNE_FACTORS:
        return normalize_mass_to_tonnes(value, key)
    if key in {"l", "ltr", "ltrs", "litre", "litres", "liter", "liters"}:
        if density_t_per_1000l is None:
            raise ValueError("density_t_per_1000l required to convert litres to tonnes")
        return ((value / Decimal("1000")) * density_t_per_1000l).quantize(
            QUANT_6, rounding=ROUND_HALF_UP
        )
    if key in {"kl", "kilolitre", "kiloliter"}:
        if density_t_per_1000l is None:
            raise ValueError("density_t_per_1000l required to convert kL to tonnes")
        return (value * density_t_per_1000l).quantize(QUANT_6, rounding=ROUND_HALF_UP)
    if key in {"m3", "nm3", "scm", "cbm"}:
        if density_t_per_m3 is None:
            raise ValueError("density_t_per_m3 required to convert m3/SCM to tonnes")
        return (value * density_t_per_m3).quantize(QUANT_6, rounding=ROUND_HALF_UP)
    raise ValueError(f"Unsupported volume/mass unit: {unit!r}")


def fuel_to_gj_and_tco2(
    quantity_tonnes: Decimal,
    ncv_gj_per_tonne: Decimal,
    ef_tco2_per_gj: Decimal,
    oxidation_factor: Decimal = Decimal("1.0"),
) -> Tuple[Decimal, Decimal]:
    """Compute energy (GJ) and direct combustion emissions (tCO2) strictly in Decimal."""
    energy_gj = (quantity_tonnes * ncv_gj_per_tonne).quantize(QUANT_6, rounding=ROUND_HALF_UP)
    tco2 = (energy_gj * ef_tco2_per_gj * oxidation_factor).quantize(
        QUANT_6, rounding=ROUND_HALF_UP
    )
    return energy_gj, tco2


def process_material_to_tco2(
    quantity_tonnes: Decimal,
    process_ef_tco2_per_tonne: Decimal,
) -> Decimal:
    return (quantity_tonnes * process_ef_tco2_per_tonne).quantize(QUANT_6, rounding=ROUND_HALF_UP)


def electricity_to_tco2(
    mwh: Decimal,
    ef_tco2_per_mwh: Decimal,
    is_ppa_qualified: bool = False,
) -> Decimal:
    if is_ppa_qualified:
        return Decimal("0.000000")
    return (mwh * ef_tco2_per_mwh).quantize(QUANT_6, rounding=ROUND_HALF_UP)


def normalize_unit_value(
    value: Decimal,
    raw_unit: str,
    target_unit: Literal["t", "MWh", "GJ"],
    *,
    ncv_gj_per_tonne: Optional[Decimal] = None,
    density_t_per_1000l: Optional[Decimal] = None,
    density_t_per_m3: Optional[Decimal] = None,
) -> Decimal:
    if target_unit == "t":
        return normalize_volume_to_tonnes(
            value,
            raw_unit,
            density_t_per_1000l=density_t_per_1000l,
            density_t_per_m3=density_t_per_m3,
        )
    if target_unit == "MWh":
        return normalize_electricity_to_mwh(value, raw_unit)
    if target_unit == "GJ":
        if raw_unit.strip().lower() == "gj":
            return value.quantize(QUANT_6, rounding=ROUND_HALF_UP)
        if ncv_gj_per_tonne is None:
            raise ValueError("ncv_gj_per_tonne is required to convert fuel quantity to GJ")
        tonnes = normalize_volume_to_tonnes(
            value,
            raw_unit,
            density_t_per_1000l=density_t_per_1000l,
            density_t_per_m3=density_t_per_m3,
        )
        return (tonnes * ncv_gj_per_tonne).quantize(QUANT_6, rounding=ROUND_HALF_UP)
    raise ValueError(f"Unsupported target SI unit: {target_unit!r}")
