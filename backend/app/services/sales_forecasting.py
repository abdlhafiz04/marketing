"""Sales forecasting comparing Linear Regression, Random Forest, and Gradient Boosting.

Steps:
1. Aggregate sales into complete weeks (min 40) or complete months (min 18).
2. Build time-trend + sine/cosine yearly seasonality features.
3. Split strictly in time order: the last 20% of periods (min 4) are the test set.
4. Train and evaluate candidate models (Linear Regression, Random Forest, Gradient Boosting)
   using MAE, RMSE, and MAPE.
5. Select the winning model purely by LOWEST test MAE (never by complexity).
6. Compare against a naive baseline (repeat the last known training period).
7. Refit the winning model on 100% of history and forecast future periods.
"""
import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import LinearRegression

from app.services.sales_analyzer import complete_period_revenue

SETTINGS = {
    "weekly": {"period": "W", "name": "week", "min_periods": 40, "default_horizon": 8, "max_horizon": 26},
    "monthly": {"period": "M", "name": "month", "min_periods": 18, "default_horizon": 3, "max_horizon": 12},
}


def _features(period_index, first_position):
    """Model inputs: time trend + sine and cosine of the day of year (yearly season)."""
    positions = np.arange(first_position, first_position + len(period_index))
    angle = 2 * np.pi * period_index.start_time.dayofyear.to_numpy() / 365.25
    return np.column_stack([positions, np.sin(angle), np.cos(angle)])


def _metrics(actual, predicted):
    actual = np.asarray(actual, dtype=float)
    predicted = np.asarray(predicted, dtype=float)
    error = actual - predicted
    mape = None
    if (actual > 0).all():
        mape = float(np.mean(np.abs(error / actual)) * 100)
    return {
        "mae": float(np.mean(np.abs(error))),
        "rmse": float(np.sqrt(np.mean(error**2))),
        "mape": mape,
    }




def _expanding_window_cv_mae(sales, factory, min_train_ratio=0.5, max_folds=4):
    """Honest expanding-window time-series validation MAE across unseen future blocks."""
    n = len(sales)
    min_train = max(8, int(n * min_train_ratio))
    remaining = n - min_train
    if remaining < 4:
        return None
    step = max(2, remaining // max_folds)
    fold_maes = []
    pos = min_train
    while pos + step <= n:
        tr = sales.iloc[:pos]
        te = sales.iloc[pos:pos + step]
        model = factory().fit(_features(tr.index, 0), tr.values)
        pred = np.clip(model.predict(_features(te.index, len(tr))), 0, None)
        fold_maes.append(float(np.mean(np.abs(te.values - pred))))
        pos += step
    return float(np.mean(fold_maes)) if fold_maes else None


def _build_models():
    """Return candidate forecasting models with repeatable random_state."""
    return {
        "Linear Regression": lambda: LinearRegression(),
        "Random Forest": lambda: RandomForestRegressor(n_estimators=100, random_state=42, max_depth=6),
        "Gradient Boosting": lambda: GradientBoostingRegressor(n_estimators=80, random_state=42, max_depth=3, learning_rate=0.08),
    }


def forecast_sales(df, frequency="weekly", horizon=None):
    """Return a dictionary. result['status'] is 'ok' or 'insufficient'."""
    if frequency not in SETTINGS:
        frequency = "weekly"
    settings = SETTINGS[frequency]
    horizon = max(1, min(horizon or settings["default_horizon"], settings["max_horizon"]))
    sales = complete_period_revenue(df, settings["period"])
    available = len(sales)
    required = settings["min_periods"]

    if available < required:
        return {
            "status": "insufficient",
            "frequency": frequency,
            "period_name": settings["name"],
            "available": available,
            "required": required,
            "message": (
                f"There isn't enough sales history to estimate future sales yet. "
                f"We found {available} complete {settings['name']}s and we need at least {required}. "
                "Upload more sales records and try again."
            ),
        }

    test_size = max(4, round(available * 0.2))
    train = sales.iloc[:-test_size]
    test = sales.iloc[-test_size:]

    x_train = _features(train.index, 0)
    x_test = _features(test.index, len(train))
    baseline = _metrics(test.values, np.full(len(test), train.values[-1]))

    # Evaluate every candidate honestly on the chronological hold-out test set
    candidates = _build_models()
    model_comparison = []
    best_name = "Linear Regression"
    best_metrics = None
    best_test_pred = None

    for name, factory in candidates.items():
        model = factory().fit(x_train, train.values)
        pred = np.clip(model.predict(x_test), 0, None)
        m = _metrics(test.values, pred)
        model_comparison.append({
            "model": name,
            "mae": m["mae"],
            "rmse": m["rmse"],
            "mape": m["mape"],
            "tscv_mae": _expanding_window_cv_mae(sales, factory),
            "selected": False,
        })
        if best_metrics is None or m["mae"] < best_metrics["mae"]:
            best_name = name
            best_metrics = m
            best_test_pred = pred

    for row in model_comparison:
        row["selected"] = row["model"] == best_name
    model_comparison.sort(key=lambda r: r["mae"])

    # Refit the winning model on all complete history
    final_model = candidates[best_name]().fit(_features(sales.index, 0), sales.values)
    future_index = pd.period_range(sales.index[-1] + 1, periods=horizon, freq=settings["period"])
    prediction = np.clip(final_model.predict(_features(future_index, available)), 0, None)
    margin = 1.96 * best_metrics["rmse"]

    forecast = pd.DataFrame(
        {
            "period_start": future_index.start_time,
            "forecast": prediction,
            "lower": np.clip(prediction - margin, 0, None),
            "upper": prediction + margin,
        }
    )
    history = pd.Series(sales.values, index=sales.index.start_time)
    test_series = pd.Series(best_test_pred, index=test.index.start_time)

    notes = []
    note_keys = []
    worse_mape = best_metrics["mape"] is not None and baseline["mape"] is not None and best_metrics["mape"] >= baseline["mape"]
    if best_metrics["mae"] >= baseline["mae"] or worse_mape:
        notes.append(
            "The estimate was not clearly better than repeating the last period on past test data. "
            "Treat these numbers as a rough guide only."
        )
        note_keys.append("forecast.note_not_better")
    if best_metrics["mape"] is None:
        notes.append("Percent error is hidden because some test periods had zero sales.")
        note_keys.append("forecast.note_no_mape")

    return {
        "status": "ok",
        "frequency": frequency,
        "period_name": settings["name"],
        "selected_model": best_name,
        "model_comparison": model_comparison,
        "history": history,
        "test_prediction": test_series,
        "forecast": forecast,
        "metrics": best_metrics,
        "baseline_metrics": baseline,
        "periods_total": available,
        "periods_train": len(train),
        "periods_test": len(test),
        "horizon": horizon,
        "max_horizon": settings["max_horizon"],
        "notes": notes,
        "note_keys": note_keys,
        "validation_method": "Chronological hold-out test split (last 20%) + expanding-window time-series cross-validation. No training/test leakage.",
    }
