# Technical debt

| Origin | Open item | Follow-up |
| --- | --- | --- |
| Batch 4 | Inline content allowances in the current CSP | Evaluate per-request nonces or a compatible asset strategy with the production rendering and theme pipeline. |
| Batch 4 | Pinned ESLint 9 and Next configuration dependency compatibility | Upgrade once the complete peer dependency set is compatible and rerun frontend checks. |
| Batch 4 | Invitations are delivered through local development tooling | Introduce approved production delivery with audit, abuse controls and recipient verification. |
| Batch 4 | Automated accessibility checks cover selected existing screens | Extend axe and manual keyboard and screen-reader checks across both themes and new execution pages. |
| Batches 4 and 5 | Production deployment and credentials | Define TLS, secret distribution and rotation, restricted runtime identities, monitoring and backup recovery before production. |
| Batch 5 | Graph checkpoints are process-local | Verify tenant-scoped serialization, authorization, lease fencing, encryption and retention before adopting the evaluated LangGraph PostgreSQL checkpointer. |
| Batch 5 | Execution artifacts need retention and deletion policy | Implement bounded retention and lifecycle tooling and verify restore behavior for execution data. |
| Batch 5 | Local queue and polling have a deliberately small operating scope | Validate multi-worker deployment, monitor expired runs and scale the transport before adding long-running workflows or side-effectful tools. |
| Batch 5 | Local inference reliability depends on the selected installed model | Smoke test structured output and capacity with bounded inputs before making any model the default. |
