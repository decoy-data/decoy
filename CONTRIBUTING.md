# Contributing to decoy

Thanks for considering a contribution. `decoy` is the CLI front end for [`decoy-engine`](https://github.com/decoy-data/decoy-engine); most data-plane changes belong in the engine repo rather than here.

## Reporting bugs and requesting features

[GitHub Issues](https://github.com/decoy-data/decoy/issues) is the right channel for both. A good bug report includes:

- CLI version (`decoy --version`)
- Engine version (`python -c "import decoy_engine; print(decoy_engine.__version__)"`)
- The exact command you ran
- A minimal `pipeline.yaml` that reproduces the issue (omit any real data)
- The full traceback or `--json` error envelope

For security issues, do not file a public issue: see [`SECURITY.md`](SECURITY.md).

## Local development

```
git clone https://github.com/decoy-data/decoy
cd decoy
python -m venv .venv
source .venv/bin/activate    # PowerShell: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

Tests:

```
pytest tests/unit/
pytest tests/e2e/
```

A green local run on Python 3.12 is the bar before requesting review.

### Pinned environment and local gates (workers)

- `scripts/dev/bootstrap.sh` makes `.venv` match `requirements-dev.lock` exactly (`uv pip sync`, hashes verified), then installs the CLI editable with `--no-deps`. It fails if the lock is missing, stale against `pyproject.toml`/`ci.yml`, or any installed version differs from it, and prints the fix. `--check` verifies without installing.
- `requirements-dev.lock` is the dev/test closure `ci.yml`'s pytest and ruff jobs install (`.[dev]`, the engine's pinned git tag locked to its commit, the ruff pin) for CPython 3.12 on x86_64 Linux. Only `scripts/dev/lock.sh` writes it; `lock.sh --check` is the staleness test. The retired `requirements-certified.txt` is gone; the DP bundle-row check replaces it.
- `scripts/dev/gates.sh [paths...]` runs the env check, ruff check, `tests/sentry`, the `layers` step (the import-layer contract in `.importlinter`, run in its own `.venv-layers`; `--steps layers` runs it alone), then the given tests (default: tests touching files changed against `origin/main`), stopping at the first failure unless `--keep-going`. `ci.yml` has no mypy or format gate, so those steps report SKIP.
- The `tests` step runs on pytest-xdist workers. `GATES_WORKERS=N|auto` (default `auto`: at most 4, at most 2 on a host under 14 GB, 1 when under 4 GB is available) picks the count. With more than one worker, `gates.sh` runs two passes: `-n N --dist loadfile` over everything not marked `serial`, then a plain pass of the `serial` tests. `GATES_WORKERS=1` is one plain run in collection order. A baseline records its worker count, so pin `GATES_WORKERS` when you write or compare one. `ci.yml` runs the same two passes with four workers, and `tests/sentry/tooling/test_ci_lanes.py` fails when the two differ.
- Mark a test `@pytest.mark.serial` when it needs the whole host (a wall-clock bound, a memory or CPU measurement, a fixed port) or reads state other workers can change (the checkout, the real home). `tests/sentry/tooling/test_serial_resources.py` scans the collected suite and fails on an unmarked test of that kind that is not on its shrink-only allowlist. Plain `pytest` (no `-n`) runs a serial test like any other.
- Hypothesis writes its examples and constants cache to a fresh folder outside the checkout for each pytest process (`tests/conftest.py`), and `.hypothesis/` is in `.gitignore`.
- It ends with an EVIDENCE block (commands, tool versions, per-step counts, failing test ids). Paste that block into evidence files instead of summarizing.
- `--full` runs the whole `tests` directory (same as passing `tests`).
- `--outcomes-file FILE` writes one `<outcome>\t<id>` line per collected test (passed, failed, error or skipped; ids only), sorted, from both passes. Two runs of one head that agree give byte-equal files, so diff the files to compare runs.
- `--baseline` reruns the same steps on `origin/main` in a temporary detached worktree with the same venv and labels each failing id BOTH, BRANCH-ONLY or BASELINE-ONLY. It always keeps going, and it fails only on a branch-only step, so a `tests` or `sentry` failure that `origin/main` shares gives exit 0. An unparsed failure (the default-format `ruff check` output, for example) still fails.
- `--write-baseline FILE tests` runs the whole suite once on a clean checkout of exactly `origin/main` and stores its failing test ids in `FILE`. `--keep-going --baseline-file FILE tests` then compares a branch against that file in one suite run and exits 1 on any failing id the file lacks. The gate refuses a file that is stale, written in another run mode, malformed, or from a larger suite than the branch can explain. Only Markdown and `docs/diagrams/*.svg` that no test names may differ between the file and `origin/main`.
- The gate fails unless the EVIDENCE block printed in full and at least one step ran. The scripts are covered by `tests/unit/test_dev_bootstrap_gates.py`.

## Pull requests

- One topic per PR. Smaller diffs land faster.
- Use `git commit -s` to sign off (Developer Certificate of Origin). The project is licensed under FSL-1.1-ALv2 (see `LICENSE.md`); each release converts to Apache-2.0 two years after it ships. Contributions are accepted under the project license. TODO(counsel): add a contributor license agreement before accepting outside contributions, so the licensor can keep offering commercial licenses.
- User-visible changes (new command, new flag, exit-code semantics, output format) need a `CHANGELOG.md` entry under `[Unreleased]`.
- Command/flag changes must regenerate the CLI reference: run `python -m typer decoy.__main__ utils docs --name decoy --output docs/cli-reference.md` and commit it. The `tests/unit/test_cli_surface.py` guard fails CI if you forget, so the command surface cannot change without its docs.
- If a change is more than one PR, file an Issue describing the plan first.

## Code style

`ruff` for lint + format. Run `ruff check src/ tests/` and `ruff format src/ tests/` before pushing.

## Engineering rules

- The CLI is a thin Typer/Rich wrapper around `decoy-engine`. It owns the command surface, terminal output, exit codes, packaged templates and example configs. Data behavior belongs in the engine.
- Library code does not know its callers. The single-file graph-builder helper lives in this repo, and the engine stays narrow.
- Before general availability, delete what is replaced. Breaking changes need no migration adapters.
- A source module stays at or under 800 lines. `tests/sentry/layout/test_module_size.py` enforces the cap.
- Validation never mutates what it checks.
- Comments explain why, not what. Command handlers are short. Comment a flag or default only when its reason is not obvious.
- Use established methodology for non-trivial domain work (crypto, foreign key preservation, synthesis strategies and the like). Survey how established tools or standards solve the problem before you design, and cite the source pattern in the module docstring. Most of this code lives in the engine; the rule also covers CLI code that touches data semantics.

## Documents

Documents state decisions and designs, not who reviewed them. Date a decision as `decided YYYY-MM-DD`. `python scripts/release/hygiene_check.py tree` checks the rule in `ci/hygiene.toml`, and any hit fails. `archive` checks a built wheel, sdist or bundle the same way, reading markers only from the files this repo ships.

## Where things live

See [`CODEMAP.md`](CODEMAP.md) for the package layout.
