"""Profitability analysis service.

Honesty rule: NEVER confuse revenue with profit.
Profit, profit margins, and revenue-vs-cost comparisons are computed ONLY
when the uploaded dataset contains a valid 'unit_cost' column.
"""
import pandas as pd


def analyze_profitability(df):
    """Return profitability metrics when unit_cost is present, otherwise explain what is missing."""
    if "unit_cost" not in df.columns or df["unit_cost"].dropna().empty:
        return {
            "status": "unavailable",
            "reason": (
                "No product cost column ('Unit Cost') was found in this dataset. "
                "MarketMind never treats revenue as profit. Upload a file with a cost column "
                "and map it to 'Unit Cost' to see profit margins and top-margin products."
            ),
        }

    data = df.dropna(subset=["unit_cost", "total_amount"]).copy()
    if data.empty:
        return {
            "status": "unavailable",
            "reason": "All rows have missing cost or total amount values.",
        }

    qty = pd.to_numeric(data["quantity"], errors="coerce").fillna(1.0) if "quantity" in data.columns else pd.Series(1.0, index=data.index)
    unit_cost = pd.to_numeric(data["unit_cost"], errors="coerce").fillna(0.0)
    data["_cost"] = unit_cost * qty
    data["_profit"] = data["total_amount"] - data["_cost"]

    total_revenue = float(data["total_amount"].sum())
    total_cost = float(data["_cost"].sum())
    total_profit = float(data["_profit"].sum())
    margin_pct = (total_profit / total_revenue * 100.0) if total_revenue > 0 else 0.0

    by_product = []
    if "product" in data.columns:
        grp = data.dropna(subset=["product"]).groupby("product", as_index=False).agg(
            revenue=("total_amount", "sum"),
            cost=("_cost", "sum"),
            profit=("_profit", "sum"),
        )
        grp["margin_pct"] = grp.apply(
            lambda r: round(float(r["profit"] / r["revenue"] * 100.0), 1) if r["revenue"] > 0 else 0.0,
            axis=1,
        )
        by_product = grp.sort_values("profit", ascending=False).head(15).to_dict("records")

    monthly_trend = None
    if "date" in data.columns and data["date"].notna().any():
        dt = pd.to_datetime(data["date"])
        trend_df = data.assign(_month=dt.dt.to_period("M")).groupby("_month", as_index=False).agg(
            revenue=("total_amount", "sum"),
            cost=("_cost", "sum"),
            profit=("_profit", "sum"),
        )
        trend_df["period"] = trend_df["_month"].astype(str)
        monthly_trend = trend_df[["period", "revenue", "cost", "profit"]].to_dict("records")

    return {
        "status": "ok",
        "rows_analyzed": len(data),
        "total_revenue": round(total_revenue, 2),
        "total_cost": round(total_cost, 2),
        "total_profit": round(total_profit, 2),
        "margin_pct": round(margin_pct, 2),
        "top_products": by_product,
        "monthly_trend": monthly_trend,
    }
