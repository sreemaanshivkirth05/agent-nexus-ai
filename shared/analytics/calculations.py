"""Deterministic calculations for the approved invoice view."""

from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from statistics import correlation, mean, median, pstdev, quantiles

from shared.analytics.contracts import (
    Anomaly,
    ColumnProfile,
    DataQuality,
    DetectionEvaluation,
    Invoice,
    Metric,
    Segment,
    SeriesPoint,
    Snapshot,
)

ZERO = Decimal(0)
CENT = Decimal("0.01")


def money(value):
    return value.quantize(CENT)


def ratio(numerator, denominator):
    return (Decimal(numerator) / Decimal(denominator) * 100).quantize(CENT) if denominator else None


def month(day: date) -> date:
    return day.replace(day=1)


def advance(start: date, count: int = 1) -> date:
    year, index = divmod(start.year * 12 + start.month - 1 + count, 12)
    return date(year, index + 1, 1)


def missing_months(periods):
    if not periods:
        return []
    start, end = min(periods), max(periods)
    distance = (end.year - start.year) * 12 + end.month - start.month
    return [
        point
        for offset in range(min(distance + 1, 120))
        if (point := advance(start, offset)) not in periods
    ]


def series(rows, target="invoiced_revenue"):
    totals = defaultdict(Decimal)
    for row in rows:
        if target == "invoiced_revenue":
            totals[month(row.issued_on)] += row.amount
        elif row.paid_on:
            totals[month(row.paid_on)] += row.paid
    return [SeriesPoint(period=key, value=money(value)) for key, value in sorted(totals.items())][
        -120:
    ]


def profile(snapshot: Snapshot) -> DataQuality:
    rows = snapshot.rows
    dates = [row.issued_on for row in rows]
    gaps = missing_months({month(day) for day in dates})
    duplicates = len(rows) - len({row.reference for row in rows})
    columns = []
    for name, field in Invoice.model_fields.items():
        if name == "schema_version":
            continue
        values = [getattr(row, name) for row in rows]
        present = [value for value in values if value is not None]
        kind = field.annotation.__name__ if isinstance(field.annotation, type) else "optional date"
        stats = {}
        if present and isinstance(present[0], (Decimal, int)):
            numeric = [Decimal(value) for value in present]
            low, _, high = (
                quantiles(numeric, n=4, method="inclusive")
                if len(numeric) > 1
                else (numeric[0], numeric[0], numeric[0])
            )
            stats = dict(
                minimum=min(numeric),
                maximum=max(numeric),
                mean=money(mean(numeric)),
                median=money(median(numeric)),
                stddev=money(pstdev(numeric)),
                first_quartile=money(low),
                third_quartile=money(high),
            )
        columns.append(
            ColumnProfile(
                name=name,
                data_type=kind,
                missing=len(values) - len(present),
                distinct=len(set(present)),
                **stats,
            )
        )
    warnings = []
    if not rows:
        warnings.append("The selected interval contains no invoice records.")
    if duplicates:
        warnings.append(
            "Repeated invoice references require review before financial reconciliation."
        )
    if gaps:
        warnings.append("Some calendar months are absent. Missing months are not imputed.")
    if any(row.paid_on is None and row.paid for row in rows):
        warnings.append(
            "Some paid balances have no payment date and are excluded from payment forecasts."
        )
    if snapshot.truncated:
        warnings.append(
            "The query exceeded the snapshot limit. The worker declines partial calculations."
        )
    warnings.append("Payment dates and anomaly labels are unavailable to revenue model fitting.")
    return DataQuality(
        row_count=len(rows),
        duplicate_references=duplicates,
        columns=columns,
        first_date=min(dates, default=None),
        last_date=max(dates, default=None),
        missing_months=gaps,
        warnings=warnings,
    )


def metrics(rows: tuple[Invoice, ...]) -> list[Metric]:
    revenue = sum((row.amount for row in rows), ZERO)
    paid = sum((row.paid for row in rows), ZERO)
    maintenance = sum((row.maintenance_expense for row in rows), ZERO)
    rented_days = sum(row.rental_days for row in rows)
    # Available days belong to equipment, so multiple rental records must not duplicate capacity.
    equipment = {row.equipment_code: row.available_days for row in rows}
    periods = series(rows)
    previous, latest = periods[-2:] if len(periods) >= 2 else (None, None)
    growth = (
        ratio(latest.value - previous.value, previous.value)
        if previous and latest and advance(previous.period) == latest.period
        else None
    )
    durations = [row.rental_days for row in rows]
    amounts = [row.amount for row in rows]
    relationship = (
        Decimal(str(correlation(durations, [float(value) for value in amounts]))).quantize(
            Decimal("0.0001")
        )
        if len(set(durations)) > 1 and len(set(amounts)) > 1
        else None
    )
    out = [
        ("Invoiced revenue", "Sum of invoice face amounts in the selected view.", revenue, "USD"),
        ("Payments recorded", "Sum of paid amounts on the selected invoices.", paid, "USD"),
        (
            "Outstanding balance",
            "Invoice face amounts less payments recorded.",
            revenue - paid,
            "USD",
        ),
        (
            "Allocated maintenance",
            "Sum of the maintenance allocation per invoice.",
            maintenance,
            "USD",
        ),
        (
            "Contribution after maintenance",
            "Revenue less allocated maintenance only.",
            revenue - maintenance,
            "USD",
        ),
        (
            "Contribution margin",
            "Revenue less allocated maintenance as a share of revenue.",
            ratio(revenue - maintenance, revenue),
            "percent",
        ),
        (
            "Customers",
            "Distinct synthetic customer codes on the selected invoices.",
            Decimal(len({row.customer_code for row in rows})),
            "count",
        ),
        (
            "Rental utilization",
            "Rental days divided by available days for distinct equipment records.",
            ratio(rented_days, sum(equipment.values())),
            "percent",
        ),
        (
            "Latest monthly revenue change",
            "Change from the adjacent calendar month, where available.",
            growth,
            "percent",
        ),
        (
            "Rental days / invoice amount correlation",
            "Pearson correlation. It does not establish causality.",
            relationship,
            "ratio",
        ),
    ]
    groups = defaultdict(Decimal)
    for row in rows:
        groups[row.category] += row.amount
    for category, total in sorted(groups.items())[:12]:
        out.append(
            (
                f"Revenue by category: {category}"[:160],
                "Sum of invoice amounts in this category.",
                total,
                "USD",
            )
        )
    return [
        Metric(name=name, definition=definition, value=value, unit=unit)
        for name, definition, value, unit in out
    ]


def segments(rows: tuple[Invoice, ...]) -> list[Segment]:
    customer_history = defaultdict(list)
    for row in rows:
        customer_history[row.customer_code].append(row.amount)
    buckets = defaultdict(list)
    for amounts in customer_history.values():
        value = sum(amounts, ZERO)
        label = (
            "Repeat, higher spend"
            if len(amounts) >= 3 and value >= 3000
            else ("Repeat" if len(amounts) >= 2 else "Single invoice")
        )
        buckets[label].append((value, len(amounts)))
    return [
        Segment(
            label=label,
            customers=len(members),
            revenue=sum(item[0] for item in members),
            average_frequency=mean(item[1] for item in members),
        )
        for label, members in sorted(buckets.items())
    ]


def detect(snapshot: Snapshot) -> tuple[list[Anomaly], DetectionEvaluation | None]:
    rows = tuple(sorted(snapshot.rows, key=lambda row: (row.issued_on, row.code)))
    if not rows:
        return [], None
    flags = []
    references = Counter()
    amount_values = [row.amount for row in rows]
    amount_mean, amount_std = mean(amount_values), pstdev(amount_values)
    expenses = [row.maintenance_expense for row in rows]
    q1, _, q3 = quantiles(expenses, n=4, method="inclusive") if len(rows) > 1 else [expenses[0]] * 3
    cost_ceiling = q3 + Decimal("1.5") * (q3 - q1)
    middle = Decimal(median(row.rental_days for row in rows))
    mad = Decimal(median(abs(row.rental_days - middle) for row in rows))
    for row in rows:
        if references[row.reference]:
            flags.append(
                Anomaly(
                    record_code=row.code,
                    category="duplicate_invoice",
                    method="rule",
                    value=row.amount,
                    explanation="Invoice reference was observed earlier.",
                )
            )
        references[row.reference] += 1
        if len(rows) >= 8 and row.maintenance_expense > cost_ceiling:
            flags.append(
                Anomaly(
                    record_code=row.code,
                    category="maintenance_expense",
                    method="iqr",
                    value=row.maintenance_expense,
                    expected_maximum=cost_ceiling,
                    explanation="Maintenance exceeds the upper interquartile fence.",
                )
            )
        if len(rows) >= 8 and amount_std and (score := (row.amount - amount_mean) / amount_std) > 3:
            flags.append(
                Anomaly(
                    record_code=row.code,
                    category="invoice_amount",
                    method="z_score",
                    value=row.amount,
                    score=float(score),
                    explanation="Amount is more than three standard deviations above the mean.",
                )
            )
        if (
            len(rows) >= 8
            and mad
            and (score := Decimal("0.6745") * (row.rental_days - middle) / mad) > 3.5
        ):
            flags.append(
                Anomaly(
                    record_code=row.code,
                    category="rental_duration",
                    method="mad",
                    value=row.rental_days,
                    score=float(score),
                    explanation="Duration exceeds the modified z-score threshold of 3.5.",
                )
            )
        if row.paid_on and (days := (row.paid_on - row.due_on).days) > 30:
            flags.append(
                Anomaly(
                    record_code=row.code,
                    category="late_payment",
                    method="rule",
                    value=days,
                    expected_maximum=30,
                    explanation="Payment was more than 30 days after the due date.",
                )
            )
    totals = series(rows)
    first_codes = {}
    for row in rows:
        first_codes.setdefault(month(row.issued_on), row.code)
    for index in range(6, len(totals)):
        sample = totals[index - 6 : index]
        current = totals[index]
        if (
            advance(sample[0].period, 6) != current.period
            or advance(sample[-1].period) != current.period
        ):
            continue
        expected = money(Decimal("0.50") * median(point.value for point in sample))
        if expected and current.value < expected:
            flags.append(
                Anomaly(
                    record_code=first_codes[current.period],
                    category="revenue_drop",
                    method="rolling_median",
                    value=current.value,
                    score=float(current.value / expected),
                    expected_maximum=expected,
                    explanation="Monthly revenue is below half the preceding six-month median.",
                )
            )
    flags = sorted(flags, key=lambda item: (item.record_code, item.category))[:60]
    truth = {
        tuple(label) for label in snapshot.ground_truth if label[0] in {row.code for row in rows}
    }
    if not truth:
        return flags, None
    predictions = {(item.record_code, item.category) for item in flags}
    tp, fp, fn = len(predictions & truth), len(predictions - truth), len(truth - predictions)
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn)
    f1 = 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else None
    return flags, DetectionEvaluation(
        true_positives=tp,
        false_positives=fp,
        false_negatives=fn,
        precision=precision,
        recall=recall,
        f1=f1,
    )
