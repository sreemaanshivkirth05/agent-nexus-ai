"""Versioned analytics transport. Model instructions never determine ownership."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

MAX_ROWS = 360
Short = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=160)]
Money = Annotated[Decimal, Field(ge=0, le=100000000, decimal_places=2, allow_inf_nan=False)]
Amount = Annotated[Decimal, Field(ge=-1e12, le=1e12, allow_inf_nan=False)]
Number = Annotated[float, Field(strict=True, allow_inf_nan=False)]
Code = Annotated[int, Field(strict=True, ge=1, le=100000)]
Count = Annotated[int, Field(strict=True, ge=0, le=MAX_ROWS)]
Horizon = Annotated[int, Field(strict=True, ge=1, le=12)]
Mode = Literal["performance", "forecast", "anomalies", "segmentation", "investigation", "profile"]
Algorithm = Literal["naive", "seasonal_naive", "moving_average", "exponential_smoothing"]
Provider = Literal["deterministic", "ollama", "unavailable"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1] = 1


class QuerySpecification(Contract):
    """Fixed invoice view with parameterized dataset/date predicates and code pagination."""

    entity: Literal["invoices"] = "invoices"
    order: Literal["code_ascending"] = "code_ascending"
    start: date | None = None
    end: date | None = None

    @model_validator(mode="after")
    def ordered(self):
        if self.start and self.end and self.start > self.end:
            raise ValueError("The date interval must be ordered.")
        return self


class ForecastRequest(Contract):
    target: Literal["invoiced_revenue", "payments_received"] = "invoiced_revenue"
    frequency: Literal["monthly"] = "monthly"
    horizon: Horizon = 3
    algorithm: Algorithm | Literal["automatic"] = "automatic"


class AnalyticsRequest(Contract):
    dataset_id: UUID
    mode: Mode
    query: QuerySpecification = Field(default_factory=QuerySpecification)
    forecast: ForecastRequest = Field(default_factory=ForecastRequest)
    prepare_report: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def report_requires_investigation(self):
        if self.prepare_report and self.mode != "investigation":
            raise ValueError("A report requires a combined investigation.")
        return self


class DatasetReference(Contract):
    dataset_id: UUID
    execution_id: UUID
    organization_id: UUID
    workspace_id: UUID
    invocation_id: UUID
    invocation_ids: Annotated[list[UUID], Field(min_length=1, max_length=6)]
    collected_at: AwareDatetime
    snapshot_sha256: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
    currency: Literal["USD"] = "USD"
    timezone: Literal["UTC"] = "UTC"


class Invoice(Contract):
    code: Code
    customer_code: Code
    equipment_code: Code
    category: Short
    supplier: Short
    reference: Short
    issued_on: date
    due_on: date
    paid_on: date | None
    amount: Money
    paid: Money
    maintenance_expense: Money
    rental_days: Annotated[int, Field(strict=True, ge=0, le=366)]
    available_days: Annotated[int, Field(strict=True, ge=0, le=366)]
    late_days: Annotated[int, Field(strict=True, ge=0, le=366)]

    @model_validator(mode="after")
    def valid_amounts_and_dates(self):
        if self.paid > self.amount or self.due_on < self.issued_on:
            raise ValueError("Invalid invoice amounts or dates.")
        if self.paid_on and (self.paid_on < self.issued_on or self.paid == 0):
            raise ValueError("Invalid payment date.")
        return self


class Snapshot(Contract):
    rows: Annotated[tuple[Invoice, ...], Field(max_length=MAX_ROWS)]
    ground_truth: Annotated[
        list[
            tuple[
                Code,
                Literal[
                    "duplicate_invoice",
                    "maintenance_expense",
                    "late_payment",
                    "rental_duration",
                    "revenue_drop",
                ],
            ]
        ],
        Field(max_length=16),
    ] = Field(default_factory=list)
    truncated: bool = Field(strict=True)


class ColumnProfile(Contract):
    name: Short
    data_type: Short
    missing: Count
    distinct: Count
    minimum: Amount | None = None
    maximum: Amount | None = None
    mean: Amount | None = None
    median: Amount | None = None
    stddev: Amount | None = None
    first_quartile: Amount | None = None
    third_quartile: Amount | None = None


class DataQuality(Contract):
    row_count: Count
    duplicate_references: Count
    columns: Annotated[list[ColumnProfile], Field(max_length=24)]
    first_date: date | None
    last_date: date | None
    missing_months: Annotated[list[date], Field(max_length=120)]
    warnings: Annotated[list[Short], Field(max_length=12)]


class Metric(Contract):
    name: Short
    definition: Short
    value: Amount | None
    unit: Literal["USD", "count", "days", "percent", "ratio"]


class SeriesPoint(Contract):
    period: date
    value: Amount


class Evaluation(Contract):
    model: Algorithm
    mae: Number
    rmse: Number
    mase: Number | None
    mape: Number | None
    validation_predictions: Annotated[list[SeriesPoint], Field(max_length=6)]
    fit_ms: Annotated[float, Field(ge=0, le=20000, allow_inf_nan=False)]


class ForecastResult(Contract):
    status: Literal["completed", "insufficient_history", "ineligible_model"]
    target: Literal["invoiced_revenue", "payments_received"]
    selected_model: Algorithm | None = None
    historical: Annotated[list[SeriesPoint], Field(max_length=120)]
    forecast: Annotated[list[SeriesPoint], Field(max_length=12)] = Field(default_factory=list)
    evaluations: Annotated[list[Evaluation], Field(max_length=4)] = Field(default_factory=list)
    training_start: date | None = None
    training_end: date | None = None
    validation_start: date | None = None
    validation_end: date | None = None
    limitation: Short | None = None


class Anomaly(Contract):
    record_code: Code
    category: Literal[
        "duplicate_invoice",
        "maintenance_expense",
        "late_payment",
        "rental_duration",
        "revenue_drop",
        "invoice_amount",
    ]
    method: Literal["rule", "iqr", "z_score", "mad", "rolling_median"]
    value: Amount | None
    score: Number | None = None
    expected_maximum: Amount | None = None
    explanation: Short


class DetectionEvaluation(Contract):
    true_positives: Count
    false_positives: Count
    false_negatives: Count
    precision: Number | None
    recall: Number | None
    f1: Number | None


class Segment(Contract):
    label: Short
    customers: Count
    revenue: Amount
    average_frequency: Number


class Chart(Contract):
    kind: Literal["line", "bar"]
    title: Short
    unit: Literal["USD", "count"]
    points: Annotated[list[SeriesPoint], Field(max_length=120)]


class AnalyticsUsage(Contract):
    provider: Provider
    model: Short | None = None
    calls: Annotated[int, Field(ge=0, le=8)]
    input_tokens: Annotated[int, Field(ge=0)] | None = None
    output_tokens: Annotated[int, Field(ge=0)] | None = None


class AnalyticsResult(Contract):
    source: DatasetReference
    mode: Mode
    query: QuerySpecification
    quality: DataQuality
    metrics: Annotated[list[Metric], Field(max_length=32)] = Field(default_factory=list)
    charts: Annotated[list[Chart], Field(max_length=4)] = Field(default_factory=list)
    forecast: ForecastResult | None = None
    anomalies: Annotated[list[Anomaly], Field(max_length=60)] = Field(default_factory=list)
    anomaly_evaluation: DetectionEvaluation | None = None
    segments: Annotated[list[Segment], Field(max_length=5)] = Field(default_factory=list)
    usage: AnalyticsUsage
    verified: Literal[True] = True
    report_text: Annotated[str, StringConstraints(max_length=1500)] | None = None


class Summary(Contract):
    status: Literal["complete", "partial", "failed"]
    dataset_id: UUID
    rows: Count = 0
    metric_count: Annotated[int, Field(ge=0, le=32)] = 0
    forecasts: Horizon | Literal[0] = 0
    anomaly_count: Annotated[int, Field(ge=0, le=60)] = 0


class AnalyticsRuntime(Contract):
    availability: Literal["available", "stale", "unavailable", "not_configured"]
    provider: Provider | None = None
    model_name: Short | None = None
    observed_at: AwareDatetime | None = None


class AnalyticsProfile(Contract):
    name: Short
    framework: Literal["Google ADK"] = "Google ADK"
    responsibilities: Short
    capabilities: tuple[Mode, ...]
    runtime: AnalyticsRuntime


PROFILES = (
    (
        "SQL Specialist",
        "Retrieves a bounded invoice view through approved MCP.",
        ("performance", "profile"),
    ),
    (
        "Data Analyst",
        "Profiles dataset quality and computes metrics and customer segments.",
        ("performance", "segmentation", "profile"),
    ),
    (
        "Forecasting Agent",
        "Evaluates eligible monthly baselines on chronological holdouts.",
        ("forecast",),
    ),
    (
        "Anomaly Detector",
        "Flags investigation candidates and evaluates available synthetic labels.",
        ("anomalies",),
    ),
)
