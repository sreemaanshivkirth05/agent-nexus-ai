"""Reproducible synthetic workspace records."""

from datetime import date
from random import Random
from typing import Literal
from uuid import UUID

from pydantic import Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from shared.mcp.contracts import Contract

SEED = 2406
ENTITIES = {
    "customers": ("code", "name"),
    "equipment": (
        "code",
        "category",
        "calendar_days",
        "maintenance_days",
        "maintenance_expense",
        "supplier",
    ),
    "rentals": ("code", "customer_code", "equipment_code", "days", "late_days", "contract_ref"),
    "invoices": ("code", "rental_code", "reference", "issued_on", "due_on", "amount", "paid"),
}


class DatasetCreation(Contract):
    name: str = Field(min_length=3, max_length=100, strict=True)
    size: Literal["small", "medium"] = "small"


def records(blocks: int):
    rng = Random(SEED)
    data = {table: [] for table in ENTITIES}
    for batch in range(blocks):
        start = batch * 4
        customer_a, customer_b, third, fourth = (start + offset for offset in range(1, 5))
        suffix = rng.randrange(1000, 10000)
        data["customers"].extend(
            [
                (customer_a, f"Fictional Site {suffix} North"),
                (customer_b, f"Fictional Site {suffix} South"),
            ]
        )
        data["equipment"].extend(
            [
                (customer_a, "lift", 30, 5, 250, "Synthetic Parts North"),
                (customer_b, "generator", 30, 1, 700, "Synthetic Parts South"),
            ]
        )
        data["rentals"].extend(
            [
                (customer_a, customer_a, customer_a, 6, 0, f"SYN-{customer_a}"),
                (customer_b, customer_b, customer_a, 4, 3, f"SYN-{customer_b}"),
                (third, customer_a, customer_b, 1, 2, f"SYN-{third}"),
                (fourth, customer_b, customer_a, 1, 0, f"SYN-{fourth}"),
            ]
        )
        data["invoices"].extend(
            [
                (
                    customer_a,
                    customer_a,
                    f"INV-{customer_a}",
                    date(2026, 8, 6),
                    date(2026, 9, 6),
                    1200,
                    1200,
                ),
                (
                    customer_b,
                    customer_b,
                    f"INV-{customer_b}",
                    date(2026, 8, 18),
                    date(2026, 9, 18),
                    800,
                    400,
                ),
                (third, third, f"INV-{third}", date(2026, 9, 1), date(2026, 10, 1), 500, 0),
                (fourth, fourth, f"INV-{third}", date(2026, 9, 28), date(2026, 11, 1), 300, 0),
            ]
        )
    return data


async def populate(session: AsyncSession, dataset: UUID, organization: UUID, values):
    for table, records_for_table in values.items():
        columns = ("dataset_id", "organization_id", *ENTITIES[table])
        placeholders = ", ".join(
            f"CAST(:{key} AS date)" if key in {"issued_on", "due_on"} else f":{key}"
            for key in columns
        )
        await session.execute(
            text(f"INSERT INTO nexus_mcp.{table} ({', '.join(columns)}) VALUES ({placeholders})"),
            [
                dict(zip(columns, (dataset, organization, *record), strict=True))
                for record in records_for_table
            ],
        )
