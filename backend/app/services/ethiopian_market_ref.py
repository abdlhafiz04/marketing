"""Ethiopian Market-Price Reference Comparison Service (Unit- & Confidence-Aware).

STRICT HONESTY POLICY:
- Compares a supermarket's uploaded selling prices against *separate* public market-price
  reference CSVs (for example WFP Ethiopia Food Prices from HDX:
  https://data.humdata.org/dataset/wfp-food-prices-for-ethiopia).
- Normalizes compatible units (kg <-> g to 'kg'; l <-> ml to 'L') and NEVER compares
  incompatible unit families (e.g. mass vs volume or pack count).
- Applies a match-confidence score (0-100) and minimum threshold (60) so weak matches
  never produce misleading recommendations.
- Clearly distinguishes store selling price, public market reference price, and historical
  average price, displaying source and date.
- NEVER merges public macro/market statistics into customer POS transactions.
- NEVER invents live Ethiopian market prices when no reference file is loaded.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Tuple

import pandas as pd

REFERENCE_SOURCE_URL = "https://data.humdata.org/dataset/wfp-food-prices-for-ethiopia"
ESS_CPI_URL = "https://ess.gov.et/price/"
WORLD_BANK_RTFP_URL = "https://data.humdata.org/dataset/ethiopia-real-time-prices"
FAOSTAT_URL = "https://data.humdata.org/dataset/eth-faostat-food-prices"

MIN_MATCH_CONFIDENCE = 60

DEFAULT_REFERENCE_SOURCES = [
    {
        "name": "Ethiopian Statistical Service (ESS) — CPI",
        "url": ESS_CPI_URL,
        "licence": "Public official statistics",
        "coverage": "National & regional Ethiopia",
        "use": "Monthly general, food, and non-food inflation benchmarks.",
        "limitation": "Aggregate index only — not store-level POS prices or customer data.",
    },
    {
        "name": "WFP — Ethiopia Food Prices (HDX)",
        "url": REFERENCE_SOURCE_URL,
        "licence": "CC BY-IGO",
        "coverage": "Addis Ababa, Amhara, Dire Dawa, Tigray, and regional markets",
        "use": "Historical retail/wholesale staple food prices in ETB.",
        "limitation": "Market averages, not supermarket receipts. Download CSV directly from HDX.",
    },
    {
        "name": "World Bank — Ethiopia Real Time Prices (RTFP/RTFX)",
        "url": WORLD_BANK_RTFP_URL,
        "licence": "CC BY",
        "coverage": "Regional Ethiopian markets",
        "use": "Modeled monthly food price trends and exchange-rate estimates.",
        "limitation": "Modeled estimates only — never used as automatic live FX rates.",
    },
    {
        "name": "FAOSTAT — Ethiopia Food Prices",
        "url": FAOSTAT_URL,
        "licence": "CC BY-IGO",
        "coverage": "National Ethiopia",
        "use": "Annual/monthly macro food price indices and producer prices.",
        "limitation": "Macro national aggregates — not product-level supermarket transactions.",
    },
]

_STOP_WORDS = {
    "fresh", "white", "red", "natural", "powder", "mix", "flour", "grain",
    "table", "sliced", "loaf", "bottled", "pure", "local", "imported", "quality",
}

_AMHARIC_ALIASES = {
    "ጤፍ": "teff",
    "ስኳር": "sugar",
    "ዘይት": "oil",
    "ዱቄት": "flour",
    "ወተት": "milk",
    "እንቁላል": "egg",
    "ዳቦ": "bread",
    "ሩዝ": "rice",
    "ፓስታ": "pasta",
    "መኮረኒ": "macaroni",
    "ቡና": "coffee",
    "በርበሬ": "berbere",
    "ሽንኩርት": "onion",
    "ቲማቲም": "tomato",
    "ድንች": "potato",
    "ጨው": "salt",
    "ምስር": "lentil",
    "ባቄላ": "fava",
    "ሽምብራ": "chickpea",
    "ቦሎቄ": "haricot",
    "በቆሎ": "maize",
    "ስንዴ": "wheat",
    "ማር": "honey",
    "ቅቤ": "butter",
    "ውሃ": "water",
    "ሳሙና": "soap",
    "ሻይ": "tea",
}

_SPELLING_ALIASES = {
    "tef": "teff",
    "berberi": "berbere",
    "sukar": "sugar",
    "zeit": "oil",
    "kilo": "kg",
    "kilos": "kg",
    "kilograms": "kg",
    "liters": "l",
    "litres": "l",
    "liter": "l",
    "litre": "l",
    "packets": "pack",
    "packet": "pack",
    "pkt": "pack",
    "eggs": "egg",
    "lentils": "lentil",
    "onions": "onion",
    "tomatoes": "tomato",
    "potatoes": "potato",
}

_SIZE_RE = re.compile(
    r"(?P<qty>\d+(?:\.\d+)?)\s*(?P<unit>kg|kilogram|kilograms|kgs|kilo|kilos|g|gram|grams|l|litre|liter|litres|liters|ml|pcs|pc|pack|packet|packets|pkt|dozen)\b",
    re.IGNORECASE,
)


def extract_size_and_unit(text: str) -> Tuple[float, str, str]:
    """Extract normalized (quantity_in_base_unit, base_unit, dimension) from a product or unit string.

    Dimensions: 'mass' (kg), 'volume' (L), 'count' (pcs), or 'unknown'.
    Examples:
        'Magna Teff Flour 5kg' -> (5.0, 'kg', 'mass')
        'Berbere Spice 500g'   -> (0.5, 'kg', 'mass')
        'Shola Milk 1L'        -> (1.0, 'L', 'volume')
        'Water 500ml'          -> (0.5, 'L', 'volume')
        'Eggs 12 pcs'          -> (12.0, 'pcs', 'count')
    """
    raw_text = str(text or "").strip()
    m = _SIZE_RE.search(raw_text)
    if m:
        qty = float(m.group("qty"))
        raw_u = m.group("unit").lower()
    else:
        bare = re.fullmatch(r"(kg|kilogram|kilograms|kgs|kilo|kilos|g|gram|grams|l|litre|liter|litres|liters|ml|pcs|pc|pack|packet|packets|pkt|dozen)", raw_text, re.IGNORECASE)
        if not bare:
            return 1.0, "unit", "unknown"
        qty = 1.0
        raw_u = bare.group(1).lower()
    if qty <= 0:
        return 1.0, "unit", "unknown"
    if raw_u in ("kg", "kgs", "kilogram", "kilograms", "kilo", "kilos"):
        return qty, "kg", "mass"
    if raw_u in ("g", "gram", "grams"):
        return qty / 1000.0, "kg", "mass"
    if raw_u in ("l", "litre", "liter", "litres", "liters"):
        return qty, "L", "volume"
    if raw_u == "ml":
        return qty / 1000.0, "L", "volume"
    if raw_u == "dozen":
        return qty * 12.0, "pcs", "count"
    if raw_u in ("pcs", "pc", "pack", "packet", "packets", "pkt"):
        return qty, "pcs", "count"
    return 1.0, "unit", "unknown"


def normalize_product_name(name: str) -> str:
    """Normalize English/Amharic product names by translating aliases, stripping sizes, and removing noise words."""
    raw = str(name or "")
    for am, en in _AMHARIC_ALIASES.items():
        if am in raw:
            raw = raw.replace(am, f" {en} ")
    s = _SIZE_RE.sub(" ", raw.lower())
    s = re.sub(r"[^a-z\s]", " ", s)
    tokens = []
    for t in s.split():
        t = _SPELLING_ALIASES.get(t, t)
        if len(t) >= 3 and t not in _STOP_WORDS:
            tokens.append(t)
    return " ".join(tokens)


def _match_confidence(store_norm: str, ref_norm: str, store_dim: str, ref_dim: str) -> int:
    """Compute a transparent 0-100 match confidence score.

    Returns 0 immediately if dimensions are explicitly known and incompatible.
    """
    if store_dim != "unknown" and ref_dim != "unknown" and store_dim != ref_dim:
        return 0
    st = set(store_norm.split())
    rt = set(ref_norm.split())
    if not st or not rt:
        return 0
    if store_norm == ref_norm:
        base = 95
    else:
        overlap = len(st & rt)
        if overlap == 0:
            return 0
        # Weighted Dice/Jaccard blend favors strong commodity agreement
        dice = (2.0 * overlap) / (len(st) + len(rt))
        base = int(round(dice * 85))
    # Bonus when both sides confirm compatible physical dimension
    if store_dim != "unknown" and ref_dim != "unknown" and store_dim == ref_dim:
        base = min(100, base + 10)
    return base


def load_market_reference_csv(path: Path | str) -> dict:
    """Load an official WFP-style or custom Ethiopian market-price reference CSV."""
    p = Path(path)
    if not p.exists():
        return {"status": "missing", "rows": 0, "df": None, "warning": "No public market-price CSV is currently loaded."}

    df = pd.read_csv(p, dtype=str)
    if df.empty:
        return {"status": "empty", "rows": 0, "df": None, "warning": "The reference file is empty."}

    cols_low = {c.lower().strip(): c for c in df.columns}
    commodity_col = next((orig for cl, orig in cols_low.items() if cl in ("commodity", "product", "item")), None)
    price_col = next((orig for cl, orig in cols_low.items() if cl in ("price", "unit_price", "price_etb", "retail_price")), None)
    unit_col = next((orig for cl, orig in cols_low.items() if cl == "unit"), None)
    date_col = next((orig for cl, orig in cols_low.items() if cl in ("date", "month")), None)
    region_col = next((orig for cl, orig in cols_low.items() if cl in ("admin1", "region", "market", "location")), None)
    currency_col = next((orig for cl, orig in cols_low.items() if cl == "currency"), None)

    if not commodity_col or not price_col:
        return {
            "status": "invalid",
            "rows": 0,
            "df": None,
            "warning": "Reference CSV must include 'commodity' (or 'product') and 'price' columns.",
        }

    work = pd.DataFrame()
    work["commodity"] = df[commodity_col].astype(str).str.strip()
    work["price"] = pd.to_numeric(df[price_col].astype(str).str.replace(",", "", regex=False), errors="coerce")
    work["unit_raw"] = df[unit_col].astype(str).str.strip() if unit_col else ""
    work["date"] = pd.to_datetime(df[date_col], errors="coerce") if date_col else pd.NaT
    work["region"] = df[region_col].astype(str).str.strip() if region_col else "National"
    work["currency"] = df[currency_col].astype(str).str.strip().str.upper() if currency_col else "ETB"
    work = work.dropna(subset=["commodity", "price"])

    # Normalize ETB reference rows only (never silently mix currencies!)
    work_etb = work[work["currency"] == "ETB"].copy()
    dropped_non_etb = len(work) - len(work_etb)

    norm_qty, norm_unit, norm_dim, norm_price = [], [], [], []
    for _, row in work_etb.iterrows():
        q, u, dim = extract_size_and_unit(row["unit_raw"] or row["commodity"])
        norm_qty.append(q)
        norm_unit.append(u)
        norm_dim.append(dim)
        norm_price.append(float(row["price"]) / q if q > 0 else float(row["price"]))
    work_etb["base_unit"] = norm_unit
    work_etb["dimension"] = norm_dim
    work_etb["price_per_base_unit"] = norm_price

    latest_date = work_etb["date"].max() if work_etb["date"].notna().any() else None
    is_outdated = False
    days_old = None
    if latest_date is not None and pd.notna(latest_date):
        days_old = (datetime.now(timezone.utc).date() - latest_date.date()).days
        is_outdated = days_old > 90

    return {
        "status": "ok" if not work_etb.empty else "empty",
        "rows": len(work_etb),
        "dropped_non_etb": dropped_non_etb,
        "latest_date": str(latest_date.date()) if latest_date is not None and pd.notna(latest_date) else None,
        "days_old": days_old,
        "is_outdated": is_outdated,
        "regions": sorted(work_etb["region"].dropna().unique().tolist())[:25],
        "source_name": p.name,
        "df": work_etb,
    }


def compare_uploaded_prices_to_reference(
    sales_df: pd.DataFrame | None,
    ref_info: dict | None,
    region: Optional[str] = None,
    min_confidence: int = MIN_MATCH_CONFIDENCE,
) -> dict:
    """Compare uploaded store unit prices against normalized ETB market-reference prices.

    Enforces compatible physical units, regional filtering, date-period checks,
    and minimum match-confidence threshold.
    """
    if sales_df is None or sales_df.empty or "product" not in sales_df.columns or "unit_price" not in sales_df.columns:
        return {
            "status": "no_sales",
            "matches": [],
            "skipped_incompatible": 0,
            "regional_summary": [],
            "sources": DEFAULT_REFERENCE_SOURCES,
            "warning": "Upload a sales dataset with Product and Unit Price columns to compare against Ethiopian market references.",
        }

    if not ref_info or ref_info.get("status") != "ok" or ref_info.get("df") is None:
        return {
            "status": "no_reference",
            "matches": [],
            "skipped_incompatible": 0,
            "regional_summary": [],
            "sources": DEFAULT_REFERENCE_SOURCES,
            "warning": (
                "No official Ethiopian market-price CSV is currently loaded. "
                "Download the WFP Ethiopia Food Prices CSV from HDX and upload it here to compare your prices."
            ),
        }

    ref_df = ref_info["df"].copy()
    if region and region.lower() != "all" and "region" in ref_df.columns:
        filtered = ref_df[ref_df["region"].str.lower() == region.lower()]
        if not filtered.empty:
            ref_df = filtered

    # Historical average across all loaded rows vs latest period (compatible date check)
    sales_dates = pd.to_datetime(sales_df["date"], errors="coerce").dropna() if "date" in sales_df.columns else pd.Series([], dtype="datetime64[ns]")
    period_warning = None
    ref_dates = pd.to_datetime(ref_df["date"], errors="coerce") if "date" in ref_df.columns else pd.Series([], dtype="datetime64[ns]")
    if not sales_dates.empty and ref_dates.notna().any():
        s_min, s_max = sales_dates.min(), sales_dates.max()
        overlapping = ref_df[(ref_dates >= s_min - pd.Timedelta(days=60)) & (ref_dates <= s_max + pd.Timedelta(days=60))]
        if overlapping.empty:
            period_warning = (
                f"Reference dates (up to {ref_info.get('latest_date')}) do not overlap your sales dates "
                f"({s_min.strftime('%Y-%m-%d')} to {s_max.strftime('%Y-%m-%d')}). Treat comparisons as historical context only."
            )

    ref_agg = (
        ref_df.groupby(["commodity", "base_unit", "dimension"])["price_per_base_unit"]
        .agg(["mean", "min", "max", "count"])
        .reset_index()
    )
    ref_candidates = [
        (row["commodity"], normalize_product_name(row["commodity"]), row["base_unit"], row["dimension"], row)
        for _, row in ref_agg.iterrows()
    ]

    sales_prices = pd.to_numeric(sales_df["unit_price"], errors="coerce")
    valid_sales = sales_df.assign(_p=sales_prices).dropna(subset=["product", "_p"])
    store_agg = valid_sales.groupby("product")["_p"].mean().sort_values(ascending=False).head(60)

    matches = []
    skipped_incompatible = 0
    for prod_name, store_raw_avg in store_agg.items():
        s_qty, s_unit, s_dim = extract_size_and_unit(prod_name)
        s_norm = normalize_product_name(prod_name)
        store_per_base = float(store_raw_avg) / s_qty if s_qty > 0 else float(store_raw_avg)

        best = None
        best_conf = 0
        for cname, cnorm, r_unit, r_dim, row in ref_candidates:
            if s_dim != "unknown" and r_dim != "unknown" and s_dim != r_dim:
                skipped_incompatible += 1
                continue
            conf = _match_confidence(s_norm, cnorm, s_dim, r_dim)
            if conf > best_conf:
                best_conf = conf
                best = (cname, r_unit, r_dim, row)

        if best and best_conf >= min_confidence:
            cname, r_unit, r_dim, row = best
            ref_avg = float(row["mean"])
            diff_pct = ((store_per_base - ref_avg) / ref_avg * 100.0) if ref_avg > 0 else 0.0
            needs_unit_check = (s_dim == "unknown" and r_dim != "unknown")
            effective_conf = min(best_conf, 70) if needs_unit_check else best_conf
            if effective_conf >= 85 and not needs_unit_check:
                match_quality = "high"
            elif effective_conf >= 70 and not needs_unit_check:
                match_quality = "medium"
            else:
                match_quality = "uncertain"
            matches.append({
                "store_product": str(prod_name),
                "store_selling_price_etb": round(float(store_raw_avg), 2),
                "store_avg_etb": round(store_per_base, 2),
                "unit": s_unit if s_dim != "unknown" else r_unit,
                "ref_commodity": str(cname),
                "ref_avg_etb": round(ref_avg, 2),
                "ref_min_etb": round(float(row["min"]), 2),
                "ref_max_etb": round(float(row["max"]), 2),
                "historical_avg_etb": round(ref_avg, 2),
                "diff_pct": round(diff_pct, 1),
                "confidence": effective_conf,
                "match_quality": match_quality,
                "needs_unit_check": needs_unit_check,
                "recommendation_allowed": (match_quality in ("high", "medium") and not period_warning),
                "observations": int(row["count"]),
                "source": ref_info.get("source_name") or "Public reference CSV",
                "reference_date": ref_info.get("latest_date") or "Unknown",
            })

    regional_summary = []
    if "region" in ref_df.columns:
        rgrp = ref_df.groupby("region")["price_per_base_unit"].agg(["mean", "count"]).sort_values("count", ascending=False).head(15)
        for reg, r in rgrp.iterrows():
            regional_summary.append({
                "region": str(reg),
                "avg_price_etb": round(float(r["mean"]), 2),
                "records": int(r["count"]),
            })

    warnings = []
    if ref_info.get("is_outdated"):
        warnings.append(
            f"Reference data may be outdated (latest date: {ref_info.get('latest_date')}, "
            f"{ref_info.get('days_old')} days old). Check HDX for a newer monthly release."
        )
    if period_warning:
        warnings.append(period_warning)

    return {
        "status": "ok",
        "matches": matches,
        "skipped_incompatible": skipped_incompatible,
        "min_confidence": min_confidence,
        "regional_summary": regional_summary,
        "region_filter": region or "all",
        "latest_date": ref_info.get("latest_date"),
        "source_name": ref_info.get("source_name"),
        "is_outdated": bool(ref_info.get("is_outdated")),
        "rows_loaded": ref_info.get("rows", 0),
        "sources": DEFAULT_REFERENCE_SOURCES,
        "warning": " ".join(warnings) if warnings else None,
    }
