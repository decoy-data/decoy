# Docs index

Status: current

One owner page for each topic. Read the owner. Other pages may link to it. They should not repeat it.
If two pages disagree, the owner is right and the other page is a bug.

Engine pages are in the [engine repository](https://github.com/decoy-data/decoy-engine/tree/main/docs).

| Topic | Owner |
|---|---|
| Install | [install.md](install.md) |
| First run | [README](../README.md) and [the first pipeline](guides/decoy-language/01-first-pipeline.md) |
| Commands and flags | [cli-reference.md](cli-reference.md) (generated) |
| Strategies and options | [engine strategies](https://github.com/decoy-data/decoy-engine/blob/main/docs/strategies.md) |
| Relationships | [engine relationships](https://github.com/decoy-data/decoy-engine/blob/main/docs/relationships.md) |
| Sources and types | [engine declared casting](https://github.com/decoy-data/decoy-engine/blob/main/docs/declared-casting.md) |
| Checks after a run | [shape and privacy guides](guides/shape-and-privacy/README.md) |
| Reason codes | [engine reasons](https://github.com/decoy-data/decoy-engine/blob/main/docs/reasons.md) |
| Exit codes and CI | [ci-contracts.md](ci-contracts.md) |
| Compatibility | [engine contract](https://github.com/decoy-data/decoy-engine/blob/main/docs/compatibility-contract.md) and [versioning](release/versioning.md) |
| Routes | [engine execution backends](https://github.com/decoy-data/decoy-engine/blob/main/docs/execution-backends.md) |
| Measured speed and memory | [engine benchmarks](https://github.com/decoy-data/decoy-engine/blob/main/docs/benchmarks.md) |
| Release steps | [runbook](release/runbook.md) and [gates](release/gates.md) |
| Testing and contributing | [CONTRIBUTING](../CONTRIBUTING.md) |
| QA | [qa/](qa/beta-program.md) |
| Roadmap | [ROADMAP.md](ROADMAP.md) |
| Decisions | [roadmap/decisions.md](roadmap/decisions.md) |
| Security | [SECURITY.md](../SECURITY.md) for reports, [engine security pages](https://github.com/decoy-data/decoy-engine/tree/main/docs/security) for behavior |
| Repo layout | [CODEMAP.md](../CODEMAP.md) |
| Old plans and records | [history.md](history.md) |

## Rules

- A plan names an open roadmap row. The pull request that finishes the row deletes the plan.
- A finished plan or record is not kept in the main tree. It is behind the history tag. [history.md](history.md) lists it.
- A new page at the top of `docs/` is added to the table above. `scripts/dev/check_docs_growth.py` checks this.
- A code comment gives the reason. It does not name a plan.
