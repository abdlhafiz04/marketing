"""Customer segmentation page (RFM + K-Means)."""
from flask import Blueprint, flash, redirect, render_template, request, url_for

from app.i18n import translate
from app.services.customer_segmentation import DEFAULT_K, MAX_K, SEGMENT_RULES, elbow_table, run_segmentation
from app.services.rfm_analyzer import compute_rfm
from app.utils import charts
from app.utils.auth import require_customer
from app.utils.errors import DataError
from app.utils.helpers import clamp_int, format_money, get_active_data

bp = Blueprint("customers", __name__)


@bp.get("/customers")
@require_customer
def customer_segments():
    _dataset, df = get_active_data()
    if df is None:
        flash(translate("flash.upload_first"), "info")
        return redirect(url_for("upload.upload_page"))

    k = clamp_int(request.args.get("k"), DEFAULT_K, 2, MAX_K)
    try:
        rfm = compute_rfm(df)
        elbow = elbow_table(rfm)
        result = run_segmentation(rfm, k)
    except DataError as error:
        return render_template("customers.html", problem=str(error), k=k, max_k=MAX_K)

    summary = result["summary"]
    overall = result["overall"]

    # Build localized display fields for each cluster row.
    localized_summary = []
    cluster_labels = {}
    for row in summary.to_dict("records"):
        seg_name = translate(row["segment_key"]) if row.get("segment_key") else row["segment"]
        if row.get("similar_profile"):
            seg_display = f"{seg_name} {translate('segment.similar_suffix')}"
        else:
            seg_display = seg_name

        cluster_labels[row["cluster"]] = f"{translate('customers.col_group')} {row['cluster']}: {seg_display}"
        row["display_segment"] = seg_display
        row["display_meaning"] = translate(row["meaning_key"]) if row.get("meaning_key") else row["meaning"]
        row["display_advice"] = translate(row["advice_key"]) if row.get("advice_key") else row["advice"]
        row["display_reason"] = translate(
            "customers.reason_template",
            recency=f"{row['avg_recency']:.0f}",
            all_recency=f"{overall['recency']:.0f}",
            frequency=f"{row['avg_frequency']:.1f}",
            all_frequency=f"{overall['frequency']:.1f}",
            monetary=format_money(row["avg_monetary"]),
            all_monetary=format_money(overall["monetary"]),
        )
        localized_summary.append(row)

    chart_set = {
        "elbow": charts.elbow_chart(
            elbow,
            k,
            labels={
                "elbow_title": translate("chart.elbow_title"),
                "silhouette_title": translate("chart.silhouette_title"),
                "k_label": translate("chart.k_label"),
            },
        ),
        "scatter": charts.cluster_scatter(
            result["customers"],
            translate("customers.chart_scatter"),
            result["explained_variance"],
            labels={
                "comp1": translate("chart.comp1"),
                "comp2": translate("chart.comp2"),
                "pca_note": translate("chart.pca_note", explained=f"{result['explained_variance']:.0f}"),
                "cluster_labels": cluster_labels,
            },
        ),
        "sizes": charts.segment_bar(
            summary,
            translate("customers.chart_sizes"),
            xlabel=translate("chart.num_customers"),
            label_map=cluster_labels,
        ),
    }

    return render_template(
        "customers.html",
        problem=None,
        k=k,
        max_k=MAX_K,
        result=result,
        summary=localized_summary,
        charts=chart_set,
        rules=SEGMENT_RULES,
        customer_count=len(rfm),
    )
