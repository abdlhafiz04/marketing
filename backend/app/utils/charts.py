"""Draw charts with Matplotlib and Seaborn and return them as base64 PNG text.

We use the Figure class directly (not pyplot), because it is safe inside a web server.
Includes script-aware font selection for English, Amharic (Ethiopic), Arabic, and Afaan Oromoo.
Used by: all route files.
"""
import base64
import io

try:
    import seaborn as sns
    HAS_SEABORN = True
except ImportError:
    sns = None
    HAS_SEABORN = False
from matplotlib import font_manager, rcParams
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter

try:
    import arabic_reshaper
    from bidi.algorithm import get_display
    HAS_ARABIC_SHAPING = True
except ImportError:
    HAS_ARABIC_SHAPING = False

INK = "#F4F7FB"
BG_PANEL = "#192A47"
PRIMARY = "#52BEFF"
ACCENT = "#20C997"
SLATE = "#A2B6CF"
CORAL = "#F87171"
CLUSTER_COLORS = [
    "#52BEFF", "#20C997", "#FBBF24", "#F87171",
    "#A78BFA", "#38BDF8", "#34D399", "#FB923C",
]

AVAILABLE_FONTS = {f.name for f in font_manager.fontManager.ttflist}

rcParams["font.family"] = "sans-serif"
rcParams["font.sans-serif"] = [
    "Noto Sans",
    "Noto Sans Ethiopic",
    "Noto Sans Arabic",
    "DejaVu Sans",
    "Arial",
]

_DARK_RC = {
    "figure.facecolor": BG_PANEL,
    "axes.facecolor": BG_PANEL,
    "savefig.facecolor": BG_PANEL,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.edgecolor": "#314D7A",
    "grid.color": "#263D63",
    "axes.grid": True,
    "text.color": INK,
    "axes.labelcolor": SLATE,
    "axes.titlecolor": INK,
    "xtick.color": SLATE,
    "ytick.color": SLATE,
    "legend.facecolor": "#15233C",
    "legend.edgecolor": "#314D7A",
    "font.size": 9.5,
    "font.sans-serif": rcParams["font.sans-serif"],
}
rcParams.update(_DARK_RC)
if HAS_SEABORN:
    sns.set_theme(style="darkgrid", rc=_DARK_RC)


def _contains_arabic(text):
    """Return True if text contains Arabic characters."""
    return any("\u0600" <= ch <= "\u06FF" or "\u0750" <= ch <= "\u077F" for ch in str(text))


def _contains_ethiopic(text):
    """Return True if text contains Ethiopic (Amharic) characters."""
    return any("\u1200" <= ch <= "\u137F" for ch in str(text))


def _font_for(text):
    """Pick a font that supports the script in text if installed on the system."""
    if _contains_ethiopic(text) and "Noto Sans Ethiopic" in AVAILABLE_FONTS:
        return "Noto Sans Ethiopic"
    if _contains_arabic(text) and "Noto Sans Arabic" in AVAILABLE_FONTS:
        return "Noto Sans Arabic"
    return None


def _text_kwargs(text):
    font = _font_for(text)
    return {"fontname": font} if font else {}


def _shape_text(text):
    """Shape and reorder Arabic text for Matplotlib if reshaping libraries are available."""
    value = str(text)
    if HAS_ARABIC_SHAPING and _contains_arabic(value):
        return get_display(arabic_reshaper.reshape(value))
    return value


def _apply_tick_font(axis_ticks, sample_texts):
    joined = " ".join(str(t) for t in sample_texts)
    font = _font_for(joined)
    if font:
        for tick in axis_ticks:
            tick.set_fontname(font)


def _short(value, _position=None):
    """Format large axis numbers: 12500 -> 12.5K, 3000000 -> 3.0M."""
    for limit, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(value) >= limit:
            return f"{value / limit:.1f}{suffix}"
    return f"{value:.0f}"


def _figure(title, width=8.0, height=3.4):
    fig = Figure(figsize=(width, height))
    ax = fig.subplots()
    ax.set_title(_shape_text(title), loc="left", fontsize=11, fontweight="bold", color=INK, pad=10, **_text_kwargs(title))
    return fig, ax


def _encode(fig):
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=110, bbox_inches="tight")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def line_chart(series, title, ylabel="Revenue"):
    fig, ax = _figure(title)
    sns.lineplot(x=series.index, y=series.values, ax=ax, color=PRIMARY, linewidth=1.6)
    ax.fill_between(series.index, series.values, color=PRIMARY, alpha=0.08)
    ax.yaxis.set_major_formatter(FuncFormatter(_short))
    ax.set_xlabel("")
    ax.set_ylabel(_shape_text(ylabel), **_text_kwargs(ylabel))
    fig.autofmt_xdate()
    return _encode(fig)


def bar_chart(series, title, xlabel="Revenue"):
    """Horizontal bars, largest on top."""
    fig, ax = _figure(title, height=max(2.4, 0.38 * len(series) + 1))
    labels = [_shape_text(str(name)[:28]) for name in series.index]
    sns.barplot(x=series.values, y=labels, ax=ax, color=PRIMARY)
    ax.xaxis.set_major_formatter(FuncFormatter(_short))
    ax.set_xlabel(_shape_text(xlabel), **_text_kwargs(xlabel))
    ax.set_ylabel("")
    _apply_tick_font(ax.get_yticklabels(), labels)
    return _encode(fig)


def column_chart(series, title, ylabel="Revenue"):
    fig, ax = _figure(title)
    x_labels = [_shape_text(str(name)[:3]) for name in series.index]
    sns.barplot(x=x_labels, y=series.values, ax=ax, color=PRIMARY)
    ax.yaxis.set_major_formatter(FuncFormatter(_short))
    ax.set_xlabel("")
    ax.set_ylabel(_shape_text(ylabel), **_text_kwargs(ylabel))
    _apply_tick_font(ax.get_xticklabels(), x_labels)
    return _encode(fig)


def histogram_chart(values, title, xlabel, ylabel="Count"):
    fig, ax = _figure(title)
    sns.histplot(values, bins=30, ax=ax, color=PRIMARY, edgecolor="white")
    ax.set_xlabel(_shape_text(xlabel), **_text_kwargs(xlabel))
    ax.set_ylabel(_shape_text(ylabel), **_text_kwargs(ylabel))
    return _encode(fig)


def elbow_chart(table, selected_k, labels=None):
    labels = labels or {}
    elbow_title = labels.get("elbow_title", "Elbow Method (lower is tighter)")
    silhouette_title = labels.get("silhouette_title", "Silhouette score (higher is better)")
    k_label = labels.get("k_label", "Number of clusters (k)")

    fig = Figure(figsize=(8, 3.2))
    ax_inertia, ax_silhouette = fig.subplots(1, 2)
    ax_inertia.plot(table["k"], table["inertia"], marker="o", color=PRIMARY)
    ax_inertia.set_title(_shape_text(elbow_title), loc="left", fontsize=10, fontweight="bold", **_text_kwargs(elbow_title))
    ax_silhouette.plot(table["k"], table["silhouette"], marker="o", color=ACCENT)
    ax_silhouette.set_title(_shape_text(silhouette_title), loc="left", fontsize=10, fontweight="bold", **_text_kwargs(silhouette_title))

    for ax in (ax_inertia, ax_silhouette):
        ax.axvline(selected_k, color=CORAL, linestyle="--", linewidth=1)
        ax.set_xlabel(_shape_text(k_label), **_text_kwargs(k_label))
    fig.tight_layout()
    return _encode(fig)


def cluster_scatter(customers, title, explained, labels=None):
    labels = labels or {}
    comp1 = labels.get("comp1", "Component 1")
    comp2 = labels.get("comp2", "Component 2")
    pca_note = labels.get(
        "pca_note",
        f"The 2D view keeps {explained:.0f}% of the information in the three RFM values.",
    )
    label_map = labels.get("cluster_labels")

    plot_df = customers.copy()
    if label_map:
        plot_df["display_label"] = plot_df["cluster"].map(label_map).map(_shape_text)
    else:
        plot_df["display_label"] = plot_df["cluster_label"].map(_shape_text)

    fig, ax = _figure(title, height=4.2)
    order = sorted(plot_df["display_label"].unique())
    sns.scatterplot(
        data=plot_df,
        x="pc1",
        y="pc2",
        hue="display_label",
        hue_order=order,
        palette=CLUSTER_COLORS[: len(order)],
        ax=ax,
        s=28,
        alpha=0.8,
        edgecolor="white",
        linewidth=0.3,
    )
    ax.set_xlabel(_shape_text(comp1), **_text_kwargs(comp1))
    ax.set_ylabel(_shape_text(comp2), **_text_kwargs(comp2))
    legend = ax.legend(title=None, fontsize=8, frameon=False, loc="center left", bbox_to_anchor=(1.01, 0.5))
    if legend:
        legend_font = _font_for(" ".join(order))
        if legend_font:
            for txt in legend.get_texts():
                txt.set_fontname(legend_font)
    ax.text(0, -0.2, _shape_text(pca_note), transform=ax.transAxes, fontsize=8, color=SLATE, **_text_kwargs(pca_note))
    return _encode(fig)


def segment_bar(summary, title, xlabel="Number of customers", label_map=None):
    fig, ax = _figure(title, height=max(2.4, 0.5 * len(summary) + 1))
    if label_map:
        labels = [_shape_text(label_map[c]) for c in summary["cluster"]]
    else:
        labels = [_shape_text(f"Cluster {c}: {s}") for c, s in zip(summary["cluster"], summary["segment"])]

    sns.barplot(
        x=summary["customers"].values,
        y=labels,
        ax=ax,
        hue=labels,
        palette=CLUSTER_COLORS[: len(summary)],
        legend=False,
    )
    ax.set_xlabel(_shape_text(xlabel), **_text_kwargs(xlabel))
    ax.set_ylabel("")
    _apply_tick_font(ax.get_yticklabels(), labels)
    return _encode(fig)


def forecast_chart(result, labels=None):
    labels = labels or {}
    title = labels.get("title", f"Revenue per {result['period_name']}: history and forecast")
    actual_lbl = labels.get("actual_sales", "Actual sales")
    test_lbl = labels.get("model_test", "Model on test period")
    forecast_lbl = labels.get("forecast_line", "Forecast")
    range_lbl = labels.get("rough_range", "Rough range")
    ylabel = labels.get("revenue", "Revenue")

    fig, ax = _figure(title, height=3.8)
    history = result["history"]
    forecast = result["forecast"]
    ax.plot(history.index, history.values, color=PRIMARY, linewidth=1.5, label=_shape_text(actual_lbl))
    ax.plot(
        result["test_prediction"].index,
        result["test_prediction"].values,
        color=SLATE,
        linestyle="--",
        linewidth=1.3,
        label=_shape_text(test_lbl),
    )
    ax.plot(
        forecast["period_start"],
        forecast["forecast"],
        color=ACCENT,
        linewidth=2,
        marker="o",
        markersize=3,
        label=_shape_text(forecast_lbl),
    )
    ax.fill_between(
        forecast["period_start"],
        forecast["lower"],
        forecast["upper"],
        color=ACCENT,
        alpha=0.2,
        label=_shape_text(range_lbl),
    )
    ax.axvline(history.index[-1], color="#B8C2CA", linewidth=1)
    ax.yaxis.set_major_formatter(FuncFormatter(_short))
    ax.set_xlabel("")
    ax.set_ylabel(_shape_text(ylabel), **_text_kwargs(ylabel))
    legend = ax.legend(frameon=False, fontsize=8, loc="upper left")
    if legend:
        legend_font = _font_for(actual_lbl)
        if legend_font:
            for txt in legend.get_texts():
                txt.set_fontname(legend_font)
    fig.autofmt_xdate()
    return _encode(fig)
