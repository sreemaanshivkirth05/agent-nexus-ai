"""Monthly model comparisons on a chronological holdout."""

from decimal import Decimal
from math import sqrt
from statistics import mean
from time import perf_counter

from shared.analytics.calculations import advance, money
from shared.analytics.contracts import (
    Algorithm,
    Evaluation,
    ForecastRequest,
    ForecastResult,
    SeriesPoint,
)

MODELS: tuple[Algorithm, ...] = (
    "naive",
    "seasonal_naive",
    "moving_average",
    "exponential_smoothing",
)


def predict(history: list[Decimal], model: Algorithm) -> Decimal:
    if model == "naive":
        return history[-1]
    if model == "seasonal_naive":
        return history[-12]
    if model == "moving_average":
        return money(mean(history[-3:]))
    level = history[0]
    for point in history[1:]:
        level = point * Decimal("0.35") + level * Decimal("0.65")
    return money(level)


def evaluate(points: list[SeriesPoint], request: ForecastRequest) -> ForecastResult:
    if len(points) < 18 or any(
        advance(a.period) != b.period for a, b in zip(points, points[1:], strict=False)
    ):
        return ForecastResult(
            status="insufficient_history",
            target=request.target,
            historical=points,
            limitation="At least 18 uninterrupted monthly observations are required.",
        )
    horizon = request.horizon
    # Hold out the last three to six periods. Do not refit on holdout actuals.
    width = max(3, min(6, horizon))
    break_index = len(points) - width
    values = [point.value for point in points]
    base_history = values[:break_index]
    scale = mean(abs(a - b) for a, b in zip(base_history, base_history[1:], strict=False))
    evaluations = []
    for model in MODELS:
        started = perf_counter()
        history = base_history.copy()
        for _ in range(width):
            history.append(predict(history, model))
        validated = [
            SeriesPoint(period=item.period, value=value)
            for item, value in zip(points[break_index:], history[-width:], strict=True)
        ]
        actuals = values[-width:]
        errors = [abs(x.value - y) for x, y in zip(validated, actuals, strict=True)]
        mae = mean(errors)
        evaluations.append(
            Evaluation(
                model=model,
                mae=float(mae),
                rmse=sqrt(mean(error**2 for error in errors)),
                mase=float(mae / scale) if scale else None,
                mape=float(
                    100
                    * mean(
                        error / abs(actual) for error, actual in zip(errors, actuals, strict=True)
                    )
                )
                if all(actuals)
                else None,
                validation_predictions=validated,
                fit_ms=(perf_counter() - started) * 1000,
            )
        )
    winner = (
        min(evaluations, key=lambda item: item.mae)
        if request.algorithm == "automatic"
        else next(item for item in evaluations if item.model == request.algorithm)
    )
    fitted = values.copy()
    future = []
    for step in range(1, horizon + 1):
        value = predict(fitted, winner.model)
        fitted.append(value)
        future.append(SeriesPoint(period=advance(points[-1].period, step), value=value))
    return ForecastResult(
        status="completed",
        target=request.target,
        selected_model=winner.model,
        historical=points,
        forecast=future,
        evaluations=evaluations,
        training_start=points[0].period,
        training_end=points[break_index - 1].period,
        validation_start=points[break_index].period,
        validation_end=points[-1].period,
        limitation="Single chronological holdout. Prediction intervals are unavailable.",
    )
