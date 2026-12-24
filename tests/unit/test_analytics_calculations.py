from datetime import date
from decimal import Decimal

from shared.analytics.calculations import advance, ratio
from shared.analytics.contracts import ForecastRequest, SeriesPoint
from shared.analytics.forecasting import evaluate


def points(count, value=lambda i: i):
    return [SeriesPoint(period=advance(date(2024, 1, 1), i), value=value(i)) for i in range(count)]


def test_decimal_percentage_and_absent_denominator():
    assert ratio(Decimal("12.30"), Decimal("55.75")) == Decimal("22.06")
    assert ratio(1, 0) is None


def test_forecast_backtest_uses_only_prior_inputs():
    original = points(27)
    modified = original[:-3] + [
        item.model_copy(update={"value": Decimal(10000)}) for item in original[-3:]
    ]
    request = ForecastRequest(horizon=3, algorithm="naive")
    one = evaluate(original, request)
    two = evaluate(modified, request)
    assert one.training_end < one.validation_start
    assert one.forecast[0].period > one.validation_end
    assert one.evaluations[0].validation_predictions == two.evaluations[0].validation_predictions
    assert one.evaluations[0].mae != two.evaluations[0].mae
    assert len(one.evaluations) == 4 and len(one.forecast) == 3


def test_zero_series_disables_mape_and_mase():
    result = evaluate(points(24, lambda i: 0), ForecastRequest())
    assert result.selected_model == "naive"
    assert all(
        item.mae == 0 and item.mape is None and item.mase is None for item in result.evaluations
    )


def test_rejects_missing_months_and_short_history():
    assert evaluate(points(10), ForecastRequest()).status == "insufficient_history"
    original = points(25)
    assert evaluate(original[:8] + original[9:], ForecastRequest()).status == "insufficient_history"
