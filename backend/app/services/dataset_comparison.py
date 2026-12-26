"""Dataset Comparison service engine.

Compares two customer-owned ready datasets side-by-side with consistent metric definitions,
percentage/absolute deltas, monthly trends, customer behavior, product/category comparisons,
and compatibility/date-coverage warnings.
"""
import pandas as pd



def _norm_cols(df):
    """Ensure canonical alias columns exist without mutating the caller's DataFrame."""
    if df is None or df.empty:
        return df
    out = df
    if "revenue" not in out.columns and "total_amount" in out.columns:
        out = out.copy()
        out["revenue"] = out["total_amount"]
    if "invoice_id" not in out.columns and "transaction_id" in out.columns:
        if out is df:
            out = out.copy()
        out["invoice_id"] = out["transaction_id"]
    return out


def _metrics_for_df(df):
    df = _norm_cols(df)
    if df is None or df.empty:
        return {
            "revenue": 0.0,
            "transactions": 0,
            "avg_transaction": 0.0,
            "quantity": 0.0,
            "customers": 0,
            "repeat_customers": 0,
            "retention_pct": None,
            "avg_spend_per_customer": None,
            "profit": None,
            "margin_pct": None,
            "date_min": None,
            "date_max": None,
            "top_products": {},
            "top_categories": {},
            "monthly": {},
            "daily_avg_revenue": 0.0,
        }

    rev = float(df["revenue"].sum()) if "revenue" in df.columns else 0.0
    tx = int(len(df))
    aov = rev / tx if tx else 0.0
    qty = float(df["quantity"].sum()) if "quantity" in df.columns else 0.0

    cust = 0
    repeat_cust = 0
    retention_pct = None
    avg_spend_cust = None
    if "customer_id" in df.columns and df["customer_id"].notna().any():
        counts = df.dropna(subset=["customer_id"]).groupby("customer_id").size()
        cust = int(len(counts))
        repeat_cust = int((counts >= 2).sum())
        retention_pct = round(repeat_cust / max(1, cust) * 100.0, 1)
        avg_spend_cust = round(rev / max(1, cust), 2)

    profit, margin_pct = None, None
    if "unit_cost" in df.columns and "quantity" in df.columns and df["unit_cost"].notna().any():
        cost = float((df["unit_cost"].fillna(0) * df["quantity"].fillna(0)).sum())
        profit = rev - cost
        margin_pct = round((profit / rev * 100.0), 1) if rev > 0 else 0.0

    date_min, date_max, daily_avg, monthly = None, None, 0.0, {}
    if "date" in df.columns and df["date"].notna().any():
        dates = pd.to_datetime(df["date"], errors="coerce")
        valid = dates.dropna()
        if not valid.empty:
            date_min = valid.min().strftime("%Y-%m-%d")
            date_max = valid.max().strftime("%Y-%m-%d")
            span_days = max(1, (valid.max() - valid.min()).days + 1)
            daily_avg = rev / span_days
            tmp_m = df.assign(_m=dates.dt.to_period("M")).dropna(subset=["_m"])
            monthly = {str(k): round(float(v), 2) for k, v in tmp_m.groupby("_m")["revenue"].sum().sort_index().items()}

    top_prods = {}
    if "product" in df.columns and "revenue" in df.columns:
        top_prods = {str(k): round(float(v), 2) for k, v in df.groupby("product")["revenue"].sum().nlargest(10).items()}

    top_cats = {}
    if "category" in df.columns and "revenue" in df.columns:
        top_cats = {str(k): round(float(v), 2) for k, v in df.groupby("category")["revenue"].sum().nlargest(10).items()}

    return {
        "revenue": round(rev, 2),
        "transactions": tx,
        "avg_transaction": round(aov, 2),
        "quantity": round(qty, 2),
        "customers": cust,
        "repeat_customers": repeat_cust,
        "retention_pct": retention_pct,
        "avg_spend_per_customer": avg_spend_cust,
        "profit": round(profit, 2) if profit is not None else None,
        "margin_pct": margin_pct,
        "date_min": date_min,
        "date_max": date_max,
        "top_products": top_prods,
        "top_categories": top_cats,
        "monthly": monthly,
        "daily_avg_revenue": round(daily_avg, 2),
    }


def _delta(a, b):
    if a is None or b is None:
        return {"a": a, "b": b, "diff": None, "pct": None, "trend": "na"}
    diff = round(b - a, 2)
    pct = round((diff / abs(a)) * 100.0, 1) if a != 0 else None
    trend = "up" if diff > 0 else ("down" if diff < 0 else "flat")
    return {"a": a, "b": b, "diff": diff, "pct": pct, "trend": trend}


def compare_datasets(name_a, df_a, name_b, df_b, start=None, end=None):
    """Compare Dataset A (baseline) vs Dataset B (comparison)."""
    def _clip(df):
        if df is None or "date" not in df.columns:
            return df
        out = df.copy()
        out["date"] = pd.to_datetime(out["date"], errors="coerce")
        if start:
            out = out[out["date"] >= pd.to_datetime(start)]
        if end:
            out = out[out["date"] <= pd.to_datetime(end)]
        return out

    ca, cb = _clip(df_a), _clip(df_b)
    ma, mb = _metrics_for_df(ca), _metrics_for_df(cb)

    warnings = []
    if set(ca.columns) != set(cb.columns):
        only_a = sorted(set(ca.columns) - set(cb.columns))
        only_b = sorted(set(cb.columns) - set(ca.columns))
        if only_a or only_b:
            warnings.append("The two datasets have different columns; only shared metrics are directly comparable.")
    if ma["date_min"] and mb["date_min"] and (ma["date_min"] != mb["date_min"] or ma["date_max"] != mb["date_max"]):
        warnings.append(
            f"Date coverage differs: {name_a} spans {ma['date_min']} to {ma['date_max']}, while "
            f"{name_b} spans {mb['date_min']} to {mb['date_max']}. Use Daily Avg Revenue for fair pacing."
        )

    rows = [
        ("Total Revenue", _delta(ma["revenue"], mb["revenue"]), "money"),
        ("Daily Avg Revenue", _delta(ma["daily_avg_revenue"], mb["daily_avg_revenue"]), "money"),
        ("Total Transactions", _delta(ma["transactions"], mb["transactions"]), "num"),
        ("Avg Transaction Value", _delta(ma["avg_transaction"], mb["avg_transaction"]), "money"),
        ("Total Quantity Sold", _delta(ma["quantity"], mb["quantity"]), "num"),
        ("Unique Customers", _delta(ma["customers"], mb["customers"]), "num"),
    ]
    if ma["retention_pct"] is not None or mb["retention_pct"] is not None:
        rows.append(("Repeat Buyer Rate (%)", _delta(ma["retention_pct"], mb["retention_pct"]), "pct"))
    if ma["avg_spend_per_customer"] is not None or mb["avg_spend_per_customer"] is not None:
        rows.append(("Avg Spend per Customer", _delta(ma["avg_spend_per_customer"], mb["avg_spend_per_customer"]), "money"))
    if ma["profit"] is not None or mb["profit"] is not None:
        rows.append(("Estimated Gross Profit", _delta(ma["profit"], mb["profit"]), "money"))
    if ma["margin_pct"] is not None or mb["margin_pct"] is not None:
        rows.append(("Gross Margin (%)", _delta(ma["margin_pct"], mb["margin_pct"]), "pct"))

    all_cats = sorted(set(ma["top_categories"]) | set(mb["top_categories"]))
    cat_rows = [{"name": cat, **_delta(ma["top_categories"].get(cat, 0.0), mb["top_categories"].get(cat, 0.0))} for cat in all_cats]
    cat_rows.sort(key=lambda r: max(r["a"] or 0, r["b"] or 0), reverse=True)

    all_prods = sorted(set(ma["top_products"]) | set(mb["top_products"]))
    prod_rows = [{"name": prod, **_delta(ma["top_products"].get(prod, 0.0), mb["top_products"].get(prod, 0.0))} for prod in all_prods]
    prod_rows.sort(key=lambda r: max(r["a"] or 0, r["b"] or 0), reverse=True)

    all_months = sorted(set(ma["monthly"]) | set(mb["monthly"]))
    monthly_rows = [{"month": m, **_delta(ma["monthly"].get(m, 0.0), mb["monthly"].get(m, 0.0))} for m in all_months]

    rev_d = _delta(ma["revenue"], mb["revenue"])
    summary = (
        f"Compared to {name_a}, {name_b} shows a "
        + (f"{abs(rev_d['pct'])}% {'increase' if rev_d['diff'] >= 0 else 'decrease'} in total revenue."
           if rev_d["pct"] is not None else f"{rev_d['diff']:,.2f} change in total revenue.")
    )

    return {
        "name_a": name_a,
        "name_b": name_b,
        "metrics_a": ma,
        "metrics_b": mb,
        "comparison_rows": rows,
        "category_rows": cat_rows[:10],
        "product_rows": prod_rows[:10],
        "monthly_rows": monthly_rows,
        "warnings": warnings,
        "summary": summary,
    }
