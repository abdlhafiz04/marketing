"""Dashboard, sales analytics and business insights pages."""
from flask import Blueprint, flash, redirect, render_template, request, url_for

from app.i18n import translate
from app.services.business_insights import generate_insights
from app.services.customer_segmentation import DEFAULT_K, run_segmentation
from app.services.rfm_analyzer import compute_rfm
from app.services.sales_analyzer import (
    apply_filters, compute_kpis, filter_options, orders_per_customer, revenue_by_period,
    top_items, transaction_values, weekday_revenue,
)
from app.utils import charts
from app.utils.auth import require_customer
from app.utils.errors import DataError
from app.utils.helpers import get_active_data, parse_filters

bp = Blueprint("analytics", __name__)


def _no_dataset():
    flash(translate("flash.upload_first"), "info")
    return redirect(url_for("upload.upload_page"))


@bp.get("/dashboard")
@require_customer
def dashboard():
    _dataset, df = get_active_data()
    if df is None:
        return _no_dataset()
    filters = parse_filters(request.args)
    filtered = apply_filters(df, **filters)
    context = {"filters": filters, "options": filter_options(df), "has_rows": not filtered.empty}
    if not filtered.empty:
        rev_label = translate("chart.revenue")
        context["kpis"] = compute_kpis(filtered)
        context["charts"] = {
            "monthly": charts.line_chart(
                revenue_by_period(filtered, "M"),
                translate("dashboard.chart_monthly"),
                ylabel=rev_label,
            )
        }
        products = top_items(filtered, "product", 8)
        categories = top_items(filtered, "category", 8)
        if len(products):
            context["charts"]["products"] = charts.bar_chart(
                products, translate("dashboard.chart_products"), xlabel=rev_label
            )
        if len(categories):
            context["charts"]["categories"] = charts.bar_chart(
                categories, translate("dashboard.chart_categories"), xlabel=rev_label
            )
    return render_template("dashboard.html", **context)


@bp.get("/analytics")
@require_customer
def sales_analytics():
    _dataset, df = get_active_data()
    if df is None:
        return _no_dataset()
    filters = parse_filters(request.args)
    filtered = apply_filters(df, **filters)
    context = {"filters": filters, "options": filter_options(df), "has_rows": not filtered.empty, "notes": []}
    if filtered.empty:
        return render_template("analytics.html", **context)

    rev_label = translate("chart.revenue")
    count_label = translate("chart.count")
    chart_set = {
        "daily": charts.line_chart(revenue_by_period(filtered, "D"), translate("analytics.chart_daily"), ylabel=rev_label),
        "weekly": charts.line_chart(revenue_by_period(filtered, "W"), translate("analytics.chart_weekly"), ylabel=rev_label),
        "monthly": charts.line_chart(revenue_by_period(filtered, "M"), translate("analytics.chart_monthly"), ylabel=rev_label),
        "weekday": charts.column_chart(weekday_revenue(filtered), translate("analytics.chart_weekday"), ylabel=rev_label),
        "distribution": charts.histogram_chart(
            transaction_values(filtered),
            translate("analytics.chart_distribution"),
            translate("chart.transaction_value"),
            ylabel=count_label,
        ),
    }

    if "quantity" in filtered:
        chart_set["best_selling"] = charts.bar_chart(
            top_items(filtered, "product", 10, "quantity"),
            translate("analytics.chart_best_selling_qty"),
            translate("chart.units_sold"),
        )
    elif "product" in filtered:
        chart_set["best_selling"] = charts.bar_chart(
            top_items(filtered, "product", 10),
            translate("analytics.chart_best_selling_rev"),
            xlabel=rev_label,
        )

    if "product" in filtered:
        chart_set["product_revenue"] = charts.bar_chart(
            top_items(filtered, "product", 10),
            translate("analytics.chart_product_rev"),
            xlabel=rev_label,
        )
    else:
        context["notes"].append(translate("analytics.note_no_product"))

    if "category" in filtered:
        chart_set["categories"] = charts.bar_chart(
            top_items(filtered, "category", 10),
            translate("analytics.chart_categories"),
            xlabel=rev_label,
        )
    else:
        context["notes"].append(translate("analytics.note_no_category"))

    orders = orders_per_customer(filtered)
    if len(orders):
        chart_set["patterns"] = charts.histogram_chart(
            orders,
            translate("analytics.chart_patterns"),
            translate("chart.transactions_per_customer"),
            ylabel=count_label,
        )
    else:
        context["notes"].append(translate("analytics.note_no_customer"))

    context["charts"] = chart_set
    return render_template("analytics.html", **context)


@bp.get("/insights")
@require_customer
def insights():
    _dataset, df = get_active_data()
    if df is None:
        return _no_dataset()
    segmentation = None
    if "customer_id" in df:
        try:
            segmentation = run_segmentation(compute_rfm(df), DEFAULT_K)
        except DataError:
            segmentation = None  # not enough customers; the other insights still work

    raw_items = generate_insights(df, segmentation)
    localized_items = []
    for item in raw_items:
        params = dict(item.get("text_params", {}))
        if "segment_key" in params and params["segment_key"]:
            params["segment"] = translate(params["segment_key"])
        localized_items.append({
            "title": translate(item["title_key"]) if item.get("title_key") else item["title"],
            "text": translate(item["text_key"], **params) if item.get("text_key") else item["text"],
            "how": translate(item["how_key"], **item.get("how_params", {})) if item.get("how_key") else item["how"],
        })

    return render_template("insights.html", items=localized_items)
