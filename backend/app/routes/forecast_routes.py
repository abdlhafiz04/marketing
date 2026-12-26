"""Sales forecasting page."""
from flask import Blueprint, flash, redirect, render_template, request, url_for

from app.i18n import translate
from app.services.sales_forecasting import SETTINGS, forecast_sales
from app.utils import charts
from app.utils.auth import require_customer
from app.utils.helpers import clamp_int, get_active_data

bp = Blueprint("forecast", __name__)


@bp.get("/forecasting")
@require_customer
def sales_forecast():
    _dataset, df = get_active_data()
    if df is None:
        flash(translate("flash.upload_first"), "info")
        return redirect(url_for("upload.upload_page"))

    frequency = request.args.get("frequency", "weekly")
    if frequency not in SETTINGS:
        frequency = "weekly"
    horizon = clamp_int(
        request.args.get("horizon"),
        SETTINGS[frequency]["default_horizon"],
        1,
        SETTINGS[frequency]["max_horizon"],
    )

    result = forecast_sales(df, frequency, horizon)
    chart = None
    if result["status"] == "ok":
        chart = charts.forecast_chart(
            result,
            labels={
                "title": translate("forecast.chart_title"),
                "actual_sales": translate("chart.actual_sales"),
                "model_test": translate("chart.model_test"),
                "forecast_line": translate("chart.forecast_line"),
                "rough_range": translate("chart.rough_range"),
                "revenue": translate("chart.revenue"),
            },
        )
    return render_template(
        "forecasting.html",
        result=result,
        chart=chart,
        frequency=frequency,
        horizon=horizon,
        settings=SETTINGS,
    )
