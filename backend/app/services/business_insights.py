"""Turn real calculations into plain-language business advice.

Every insight has a title, a short explanation, and a "how we checked this" note.
We also include i18n keys and parameters so the web interface can display
every insight in English, Amharic, Arabic, or Afaan Oromoo.
"""
from app.services.rfm_analyzer import compute_rfm
from app.services.sales_analyzer import complete_period_revenue, top_items, weekday_revenue
from app.utils.errors import DataError

INACTIVE_DAYS = 90


def _insight(title, text, how, title_key=None, text_key=None, text_params=None, how_key=None, how_params=None):
    return {
        "title": title,
        "text": text,
        "how": how,
        "title_key": title_key,
        "text_key": text_key,
        "text_params": text_params or {},
        "how_key": how_key,
        "how_params": how_params or {},
    }


def generate_insights(df, segmentation=None, inactive_days=INACTIVE_DAYS):
    """Compute data-backed business insights from the active sales DataFrame."""
    insights = []
    total = float(df["total_amount"].sum())
    if total <= 0:
        return insights

    products = top_items(df, "product", n=1)
    if len(products):
        product_name = str(products.index[0])
        product_rev = float(products.iloc[0])
        share = product_rev / total * 100
        insights.append(_insight(
            "Top-Earning Product",
            f"{product_name} earned the most money: {product_rev:,.2f} ({share:.1f}% of all sales).",
            "We added up the total sales amount for every product and picked the highest.",
            title_key="insight.best_product.title",
            text_key="insight.best_product.text",
            text_params={"name": product_name, "amount": f"{product_rev:,.2f}", "share": f"{share:.1f}"},
            how_key="insight.best_product.how",
        ))

    categories = top_items(df, "category", n=1)
    if len(categories):
        cat_name = str(categories.index[0])
        cat_rev = float(categories.iloc[0])
        share = cat_rev / total * 100
        insights.append(_insight(
            "Top-Earning Category",
            f"The {cat_name} category brings {share:.1f}% of your total sales ({cat_rev:,.2f}).",
            "We added up sales for each category and divided by total sales.",
            title_key="insight.best_category.title",
            text_key="insight.best_category.text",
            text_params={"name": cat_name, "share": f"{share:.1f}", "amount": f"{cat_rev:,.2f}"},
            how_key="insight.best_category.how",
        ))

    months = complete_period_revenue(df, "M")
    if len(months) >= 2 and months.iloc[-2] > 0:
        last_val = float(months.iloc[-1])
        prev_val = float(months.iloc[-2])
        last_month = str(months.index[-1])
        prev_month = str(months.index[-2])
        change = (last_val - prev_val) / prev_val * 100
        direction = "higher" if change >= 0 else "lower"
        text_key = "insight.monthly_change.text_up" if change >= 0 else "insight.monthly_change.text_down"
        insights.append(_insight(
            "Recent Monthly Change",
            f"Sales in {last_month} were {abs(change):.1f}% {direction} than in {prev_month} ({last_val:,.2f} vs {prev_val:,.2f}).",
            "We compared the last two complete months (partial months at the start or end are excluded).",
            title_key="insight.monthly_change.title",
            text_key=text_key,
            text_params={
                "last_month": last_month,
                "prev_month": prev_month,
                "pct": f"{abs(change):.1f}",
                "last_val": f"{last_val:,.2f}",
                "prev_val": f"{prev_val:,.2f}",
            },
            how_key="insight.monthly_change.how",
        ))

    by_weekday = weekday_revenue(df)
    if by_weekday.sum() > 0:
        best_day = str(by_weekday.idxmax())
        share = float(by_weekday.max() / by_weekday.sum() * 100)
        insights.append(_insight(
            "Busiest Day of the Week",
            f"{best_day} brings the most sales of any day ({share:.1f}% of total).",
            "We added up sales for each day of the week and compared the seven totals.",
            title_key="insight.best_weekday.title",
            text_key="insight.best_weekday.text",
            text_params={"day": best_day, "share": f"{share:.1f}"},
            how_key="insight.best_weekday.how",
        ))

    if "customer_id" in df:
        try:
            rfm = compute_rfm(df)
            inactive = rfm[rfm["recency"] > inactive_days]
            inactive_count = len(inactive)
            total_customers = len(rfm)
            share = inactive_count / total_customers * 100
            insights.append(_insight(
                "Customers Who Haven't Visited Recently",
                f"{inactive_count} of {total_customers} customers ({share:.1f}%) have not bought anything in the last {inactive_days} days of your data.",
                f"We counted customers whose last purchase was more than {inactive_days} days before the end of your dataset.",
                title_key="insight.inactive_customers.title",
                text_key="insight.inactive_customers.text",
                text_params={"count": inactive_count, "total": total_customers, "share": f"{share:.1f}", "days": inactive_days},
                how_key="insight.inactive_customers.how",
                how_params={"days": inactive_days},
            ))
        except DataError:
            pass

    if segmentation:
        top = segmentation["summary"].sort_values("revenue_share", ascending=False).iloc[0]
        insights.append(_insight(
            "Most Valuable Customer Group",
            f"Cluster {top['cluster']} ({top['segment']}) has {top['customers']} customers ({top['customer_share']:.1f}%) and brings {top['revenue_share']:.1f}% of customer revenue.",
            f"From grouping your customers into {segmentation['k']} groups using RFM and K-Means, then summing each group's spending.",
            title_key="insight.top_segment.title",
            text_key="insight.top_segment.text",
            text_params={
                "segment_key": top.get("segment_key"),
                "segment": top["segment"],
                "count": int(top["customers"]),
                "cust_share": f"{top['customer_share']:.1f}",
                "rev_share": f"{top['revenue_share']:.1f}",
            },
            how_key="insight.top_segment.how",
            how_params={"k": segmentation["k"]},
        ))

    return insights
