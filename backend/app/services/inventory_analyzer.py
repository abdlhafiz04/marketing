"""Inventory management analytics with product-level inventory integration.

Honesty rule: NEVER invent stock balances from sales transactions.
Current stock balances, low-stock warnings, days until stockout, and reorder
suggestions are calculated ONLY when real stock data is available — either:
  1. A 'stock_qty' column mapped inside the uploaded sales dataset, OR
  2. A separate product-level inventory dataset (such as data/sample_inventory.csv)
     matched to sales records by normalized product identifier.

When no stock data is available, only sales-velocity movement classes
(fast/slow moving) are shown along with clear warnings.
"""
from pathlib import Path
import re

import pandas as pd

DEFAULT_LOW_STOCK = 15
DEFAULT_TARGET_DAYS = 30

_PRODUCT_SYNONYMS = ("productname", "product", "item", "itemname", "productid", "sku", "stockcode")
_STOCK_SYNONYMS = ("stockquantity", "stockqty", "stock", "inventory", "onhand", "qtyonhand", "availableqty")
_REORDER_SYNONYMS = ("reorderlevel", "reorderpoint", "minstock", "threshold")
_CATEGORY_SYNONYMS = ("category", "productcategory", "department", "itemcategory")


def _norm_col(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def _norm_product_key(series):
    """Normalize product identifiers for reliable matching (trim, collapse spaces, lowercase)."""
    return (
        series.astype("object")
        .where(series.notna(), "")
        .astype(str)
        .str.strip()
        .str.replace(r"\s+", " ", regex=True)
        .str.lower()
    )


def _find_column(columns, synonyms):
    norm_map = {_norm_col(c): c for c in columns}
    for syn in synonyms:
        if syn in norm_map:
            return norm_map[syn]
    return None


def load_inventory_file(path):
    """Load and validate a product-level inventory CSV or Excel file.

    Returns (inv_df, warnings) where inv_df has standardized columns:
      ['product', 'stock_qty', optional 'category', optional 'reorder_level'].
    Returns (None, [warning_message]) if the file is missing or invalid.
    """
    file_path = Path(path)
    if not file_path.exists():
        return None, [f"Inventory file not found: {file_path.name}."]

    try:
        if file_path.suffix.lower() == ".xlsx":
            raw = pd.read_excel(file_path, engine="openpyxl", dtype=str)
        else:
            raw = pd.read_csv(file_path, dtype=str, encoding="utf-8-sig")
    except Exception as exc:
        return None, [f"Could not read inventory file '{file_path.name}': {exc}"]

    if raw.empty or len(raw.columns) == 0:
        return None, [f"Inventory file '{file_path.name}' is empty."]

    raw.columns = [str(c).strip() for c in raw.columns]
    prod_col = _find_column(raw.columns, _PRODUCT_SYNONYMS)
    stock_col = _find_column(raw.columns, _STOCK_SYNONYMS)
    reorder_col = _find_column(raw.columns, _REORDER_SYNONYMS)
    cat_col = _find_column(raw.columns, _CATEGORY_SYNONYMS)

    if not prod_col or not stock_col:
        return None, [
            f"Inventory file '{file_path.name}' must contain a product identifier column "
            "and a stock quantity column."
        ]

    warnings = []
    out = pd.DataFrame()
    out["product"] = (
        raw[prod_col]
        .astype("object")
        .where(raw[prod_col].notna(), "")
        .astype(str)
        .str.strip()
        .str.replace(r"\s+", " ", regex=True)
    )
    out = out[out["product"] != ""].copy()
    if out.empty:
        return None, [f"Inventory file '{file_path.name}' has no valid product identifiers."]

    out["stock_qty"] = pd.to_numeric(
        raw.loc[out.index, stock_col].astype(str).str.replace(",", "", regex=False),
        errors="coerce",
    )
    bad_stock = int(out["stock_qty"].isna().sum())
    if bad_stock:
        warnings.append(f"Ignored {bad_stock} inventory row(s) with invalid stock quantities.")
        out = out.dropna(subset=["stock_qty"]).copy()

    neg_stock = int((out["stock_qty"] < 0).sum())
    if neg_stock:
        warnings.append(f"Found {neg_stock} inventory row(s) with negative stock balances; kept as reported.")

    if cat_col:
        out["category"] = raw.loc[out.index, cat_col].astype(str).str.strip()
    if reorder_col:
        out["reorder_level"] = pd.to_numeric(
            raw.loc[out.index, reorder_col].astype(str).str.replace(",", "", regex=False),
            errors="coerce",
        )

    # Deduplicate by normalized product identifier (keep latest row, warn if duplicates exist)
    out["_key"] = _norm_product_key(out["product"])
    dup_count = int(out.duplicated(subset=["_key"], keep="last").sum())
    if dup_count:
        warnings.append(
            f"Found {dup_count} duplicate product identifier(s) in '{file_path.name}'; kept the latest entry for each."
        )
        out = out.drop_duplicates(subset=["_key"], keep="last").copy()

    out = out.drop(columns=["_key"]).reset_index(drop=True)
    return out, warnings


def analyze_inventory(
    df,
    low_stock_threshold=DEFAULT_LOW_STOCK,
    target_days=DEFAULT_TARGET_DAYS,
    inventory_df=None,
    inventory_source=None,
    use_custom_threshold=False,
):
    """Return a product-level inventory analysis dictionary.

    Parameters
    ----------
    df : DataFrame
        Cleaned sales DataFrame.
    low_stock_threshold : int
        Low-stock threshold (units).
    target_days : int
        Desired days of stock coverage for reorder suggestions.
    inventory_df : DataFrame | None
        Optional separate product-level inventory DataFrame with
        ['product', 'stock_qty', optional 'reorder_level', optional 'category'].
    inventory_source : str | None
        Human-readable label for where stock data came from.
    use_custom_threshold : bool
        When True, overrides per-product reorder_level from inventory_df with low_stock_threshold.
    """
    if df is None or "product" not in df.columns or df["product"].dropna().empty:
        return {
            "status": "unavailable",
            "reason": "Inventory analysis needs a Product column. Map a product column and try again.",
        }

    warnings = []
    data = df.dropna(subset=["product"]).copy()
    data["product"] = (
        data["product"].astype(str).str.strip().str.replace(r"\s+", " ", regex=True)
    )
    data = data[data["product"] != ""].copy()
    if data.empty:
        return {
            "status": "unavailable",
            "reason": "All rows have empty product identifiers.",
        }

    data["_key"] = _norm_product_key(data["product"])
    has_qty = "quantity" in data.columns and data["quantity"].notna().any()

    # Calculate active date span in days (minimum 1 to prevent divide-by-zero)
    span_days = 1
    if "date" in data.columns and data["date"].notna().any():
        d_min = pd.to_datetime(data["date"]).min()
        d_max = pd.to_datetime(data["date"]).max()
        span_days = max(1, int((d_max - d_min).days) + 1)

    qty_series = data["quantity"].fillna(1.0) if has_qty else pd.Series(1.0, index=data.index)
    raw_units = pd.to_numeric(qty_series, errors="coerce").fillna(0.0)
    data["_sold_units"] = raw_units.where(raw_units > 0, 0.0)
    data["_refund_units"] = (-raw_units).where(raw_units < 0, 0.0)
    data["_net_units"] = raw_units

    grouped = data.groupby("_key", as_index=False).agg(
        product=("product", "first"),
        units_sold=("_sold_units", "sum"),
        units_refunded=("_refund_units", "sum"),
        net_units_sold=("_net_units", "sum"),
        revenue=("total_amount", "sum"),
    )
    grouped["daily_velocity"] = (grouped["units_sold"] / span_days).round(3)

    # Determine stock source: explicit inventory_df takes precedence over inline stock_qty
    has_inline_stock = bool("stock_qty" in data.columns and data["stock_qty"].notna().any())
    has_stock = False
    source_type = "none"
    source_label = inventory_source or "None"
    matched_count = 0
    unmatched_sales = 0
    unmatched_inv = 0

    if inventory_df is not None and not inventory_df.empty and "product" in inventory_df.columns and "stock_qty" in inventory_df.columns:
        inv = inventory_df.dropna(subset=["product", "stock_qty"]).copy()
        inv["product"] = inv["product"].astype(str).str.strip().str.replace(r"\s+", " ", regex=True)
        inv["stock_qty"] = pd.to_numeric(inv["stock_qty"], errors="coerce")
        inv = inv.dropna(subset=["stock_qty"]).copy()
        if not inv.empty:
            inv["_key"] = _norm_product_key(inv["product"])
            inv = inv.drop_duplicates(subset=["_key"], keep="last")
            inv_cols = ["_key", "product", "stock_qty"]
            if "reorder_level" in inv.columns:
                inv_cols.append("reorder_level")
            merged = grouped.merge(
                inv[inv_cols].rename(columns={"product": "_inv_product"}),
                on="_key",
                how="outer",
                indicator=True,
            )
            matched_count = int((merged["_merge"] == "both").sum())
            unmatched_sales = int((merged["_merge"] == "left_only").sum())
            unmatched_inv = int((merged["_merge"] == "right_only").sum())

            merged["product"] = merged["product"].fillna(merged["_inv_product"])
            for col in ("units_sold", "units_refunded", "net_units_sold", "revenue", "daily_velocity"):
                merged[col] = merged[col].fillna(0.0)
            merged = merged.drop(columns=["_inv_product", "_merge"])
            grouped = merged
            has_stock = True
            source_type = "external_inventory"
            source_label = inventory_source or "Product-level inventory dataset"

            if unmatched_sales:
                warnings.append(
                    f"{unmatched_sales} product(s) from sales data have no matching record in the inventory dataset."
                )
            if unmatched_inv:
                warnings.append(
                    f"{unmatched_inv} product(s) in the inventory dataset had no sales in the selected period."
                )
    elif has_inline_stock:
        stock_src = data.dropna(subset=["stock_qty"]).copy()
        if "date" in stock_src.columns:
            stock_src = stock_src.sort_values("date")
        latest_stock = stock_src.groupby("_key", as_index=False)["stock_qty"].last()
        grouped = grouped.merge(latest_stock, on="_key", how="left")
        grouped["stock_qty"] = pd.to_numeric(grouped["stock_qty"], errors="coerce")
        matched_count = int(grouped["stock_qty"].notna().sum())
        unmatched_sales = int(grouped["stock_qty"].isna().sum())
        has_stock = True
        source_type = "dataset_column"
        source_label = inventory_source or "Stock Quantity column in sales dataset"
        if unmatched_sales:
            warnings.append(f"{unmatched_sales} product(s) are missing Stock Quantity values.")
    else:
        warnings.append(
            "No stock quantity data is connected to this dataset. "
            "Stock balances, low-stock warnings, days to stockout, and reorder quantities are disabled "
            "because MarketMind never invents stock levels from sales transactions."
        )

    # Classify movement relative to median velocity among products with sales
    active_vel = grouped.loc[grouped["daily_velocity"] > 0, "daily_velocity"]
    median_vel = float(active_vel.median()) if not active_vel.empty else 0.0

    def _movement(v):
        if v <= 0:
            return "No sales"
        return "Fast-moving" if v >= median_vel else "Slow-moving"

    grouped["movement"] = grouped["daily_velocity"].apply(_movement)

    if has_stock:
        def _effective_threshold(row):
            if use_custom_threshold:
                return float(low_stock_threshold)
            rl = row.get("reorder_level") if "reorder_level" in grouped.columns else None
            if rl is not None and pd.notna(rl):
                return float(rl)
            return float(low_stock_threshold)

        def _days_left(row):
            s = row["stock_qty"]
            v = row["daily_velocity"]
            if pd.isna(s) or v <= 0:
                return None
            return round(float(s) / float(v), 1)

        def _reorder(row):
            s = row["stock_qty"]
            v = row["daily_velocity"]
            if pd.isna(s):
                return None
            if v <= 0:
                return 0
            needed = max(0, round(v * target_days - float(s)))
            return int(needed)

        grouped["effective_threshold"] = grouped.apply(_effective_threshold, axis=1)
        grouped["days_to_stockout"] = grouped.apply(_days_left, axis=1)
        grouped["reorder_qty"] = grouped.apply(_reorder, axis=1)
        grouped["low_stock"] = grouped.apply(
            lambda r: bool(pd.notna(r["stock_qty"]) and float(r["stock_qty"]) <= float(r["effective_threshold"])),
            axis=1,
        )
        low_stock_items = grouped[grouped["low_stock"]].sort_values("stock_qty").to_dict("records")
        total_stock_units = int(grouped["stock_qty"].dropna().sum())
    else:
        grouped["stock_qty"] = None
        grouped["effective_threshold"] = None
        grouped["days_to_stockout"] = None
        grouped["reorder_qty"] = None
        grouped["low_stock"] = False
        low_stock_items = []
        total_stock_units = None

    grouped = grouped.drop(columns=["_key"])
    fast_moving = (
        grouped[grouped["movement"] == "Fast-moving"]
        .sort_values("units_sold", ascending=False)
        .head(10)
        .to_dict("records")
    )
    slow_moving = (
        grouped[grouped["movement"] == "Slow-moving"]
        .sort_values("units_sold", ascending=True)
        .head(10)
        .to_dict("records")
    )
    all_rows = grouped.sort_values("units_sold", ascending=False).to_dict("records")

    # Convert NaN to None for clean Jinja/JSON rendering
    for row in all_rows:
        for k, v in list(row.items()):
            if pd.isna(v):
                row[k] = None

    return {
        "status": "ok",
        "has_stock_data": has_stock,
        "inventory_source_type": source_type,
        "inventory_source": source_label,
        "span_days": span_days,
        "low_stock_threshold": low_stock_threshold,
        "target_days": target_days,
        "total_products": len(grouped),
        "matched_products": matched_count,
        "unmatched_sales_products": unmatched_sales,
        "unmatched_inventory_products": unmatched_inv,
        "total_stock_units": total_stock_units,
        "low_stock_count": len(low_stock_items),
        "low_stock_items": low_stock_items,
        "fast_moving": fast_moving,
        "slow_moving": slow_moving,
        "products": all_rows,
        "warnings": warnings,
    }
