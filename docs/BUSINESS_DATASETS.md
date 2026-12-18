# Synthetic equipment-rental data

The workspace administrator explicitly generates a dataset. The small preset uses seed 2406 and contains two customers, two equipment records, four rentals and four invoices. The medium preset repeats eight bounded blocks with distinct record codes and seeded names. Datasets have a workspace and organization. Customers and equipment reference their dataset. Rentals link equipment and customers and carry a synthetic contract reference and late-delivery days. Invoices link rentals and include face amount, paid balance and due date. Equipment records carry category, maintenance days and expense, and supplier label. All names and records are fictional.

| Small dataset check | Ground truth |
| --- | --- |
| August 2026 invoiced revenue | USD 2,000.00 |
| September 2026 invoiced revenue | USD 800.00 |
| Overdue balance on October 15, 2026 | USD 900.00 across two invoices |
| Lift and generator utilization | 44.00% and 3.45% |
| Deliberate business anomalies | Declining invoiced revenue, underused equipment, unpaid invoices, repeated invoice reference, relative maintenance expense and late deliveries |

Revenue here is invoiced face value and includes duplicate candidates until separately resolved. Utilization uses generated rental days over a 30-day equipment period and excludes maintenance days from availability. The data has no daily availability calendar. Paid balance, location, suppliers and contract references are simplified, with no standalone payment, maintenance, contract or supplier lifecycle.

See [generator](../apps/gateway/mcp_datasets.py), [database migration and metric SQL](../infrastructure/alembic/versions/0004_mcp_foundation.py), and [tool reference](MCP_TOOL_REFERENCE.md).
