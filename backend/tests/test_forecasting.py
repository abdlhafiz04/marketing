"""Tests for sales forecasting."""
from app.services.sales_forecasting import SETTINGS, forecast_sales


def test_weekly_forecast_has_requested_length_and_valid_metrics(sample_df):
    result = forecast_sales(sample_df, "weekly", horizon=6)
    assert result["status"] == "ok"
    assert len(result["forecast"]) == 6
    assert result["metrics"]["mae"] >= 0 and result["metrics"]["rmse"] >= result["metrics"]["mae"]
    assert (result["forecast"]["forecast"] >= 0).all()
    assert (result["forecast"]["lower"] <= result["forecast"]["upper"]).all()


def test_monthly_forecast_works(sample_df):
    result = forecast_sales(sample_df, "monthly", horizon=3)
    assert result["status"] == "ok" and len(result["forecast"]) == 3


def test_split_is_in_time_order(sample_df):
    result = forecast_sales(sample_df, "weekly")
    history = result["history"]
    assert result["periods_train"] + result["periods_test"] == result["periods_total"]
    # The test predictions must be exactly the LAST periods, never random ones
    assert list(result["test_prediction"].index) == list(history.index[-result["periods_test"]:])
    # The forecast starts after the last historical period
    assert result["forecast"]["period_start"].min() > history.index.max()


def test_not_enough_history_gives_a_clear_message(sample_df):
    short = sample_df[sample_df["date"] < "2024-03-01"]
    result = forecast_sales(short, "weekly")
    assert result["status"] == "insufficient"
    assert "There isn't enough sales history" in result["message"]
    assert "forecast" not in result


def test_horizon_is_limited_to_the_maximum(sample_df):
    result = forecast_sales(sample_df, "monthly", horizon=1000)
    assert result["horizon"] == SETTINGS["monthly"]["max_horizon"]


def test_unknown_frequency_falls_back_to_weekly(sample_df):
    assert forecast_sales(sample_df, "yearly")["frequency"] == "weekly"
