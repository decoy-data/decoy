# decoy

Decoy masks real data and generates synthetic data for test environments. You describe a
pipeline in YAML, and `decoy` writes a masked or generated copy that is repeatable: the same
input, seed and keys give the same output. `decoy` is the command-line front end for the
[`decoy-engine`](https://github.com/decoy-data/decoy-engine) library. It is for one person or one
CI job on one machine.

The CLI is source-available under the Functional Source License
(FSL-1.1-ALv2): use it for anything, including production at your company,
except building a competing product. Each release becomes Apache-2.0 two
years after it ships. See `LICENSE.md` for the full terms and
[`LICENSING.md`](LICENSING.md) for a plain-English FAQ.

`decoy` runs locally. There is no server and no account. Your input and output data stay on
your machine. A once-a-day update check sends no data and you can turn it off. Trace export
is opt-in ([telemetry guide](docs/guides/telemetry/README.md)).

## Status

The CLI is at version 0.1.0 on `main`. Version 0.1.0 is also the first release. The full
list of work for it, with the state of each row, is in [docs/ROADMAP.md](docs/ROADMAP.md)
(section 4). A 0.1.x release can add features and can make a breaking change. The
[changelog](CHANGELOG.md) names each break. Masked values can also change from one release to the
next, so mask related files with the same release. Version 1.0 comes when the product is stable.
Version 1 covers the CLI and the engine for one user. The team server (the platform) is parked until
after the CLI ships.

A pipeline runs these steps in order:

1. Read the source files.
2. Subset the rows (optional). Related rows stay together.
3. Pre-scan (optional). It finds sensitive columns.
4. Mask or generate, one table at a time.
5. Post-scan. It checks the output for leaks and for fidelity.
6. Deliver the finished output to the targets.

The token vault (reversible tokens) and CI checks are part of version 1. The threat model for
version 1 is accidental leaks. It does not defend against a hostile process on the same host.

`decoy run` cannot read from or write to S3 and GCS yet. It refuses such a source or target with an
error. The [roadmap](docs/ROADMAP.md) lists this work (row 64) and the other planned features.

## Install

Decoy ships as a signed bundle for Linux and macOS: a managed Python, the matching engine, the
native Rust companion and the CLI. Once the download is live, one command fetches the signed install
script from `trydecoy.com`, which checks the bundle checksum and signature and installs the bundle.

The download is not published yet. The command below does not work until it is.

```sh
curl -LsSf https://trydecoy.com/cli/install.sh | sh
```

If the installer prints an `export PATH=...` line, the launcher directory is not on your `PATH` yet.
Run that line, or add it to your shell profile and restart your shell. Then check the install:

```sh
decoy --version
decoy info
```

Supported targets are `linux-x86_64`, `linux-aarch64` and `macos-arm64`. Windows and Intel Macs are
not supported at launch. The disk space needed is in [Install size](docs/install.md#install-size). The installer checks the checksum and the
Ed25519 signature of the bundle before it changes anything. Upgrade and rollback use
`decoy upgrade`. [docs/install.md](docs/install.md) has the offline install, uninstall and
upgrade steps.

To work on the CLI itself, follow [Install from source](docs/install.md#install-from-source),
then add the dev extra: `python -m pip install -e './decoy[dev]'`. A source install has no native
companion, so a default `decoy run` refuses with `native_required_absent`. Add `--no-native` to
run on the Python path.

The signed bundle from the website includes every optional package: `cloud` (S3 and GCS SDKs),
`ner` (spaCy detection for `text_mask` and `text_redact`, with the pinned model), `geo` (H3 cells
for lat/lng generalization), `mimesis` and `otel` (trace export). The source package has the same
extras, opt-in by name; install NER there with `decoy models install ner`, which also installs the
pinned model. A pipeline that needs `ner` or `geo` without it installed stops and prints the
exact install line. Without `mimesis`, `person_name`, `person_first_name`, `person_last_name`, `person_full_name` and `person_email` use Faker.

## First run

Run the bundled demo. It needs no config and writes to `./decoy_demo/`:

```sh
decoy demo
```

Then mask your own CSV. `decoy init` scans the files, picks a strategy for each column and writes
the pipeline with a short note beside every guess; `decoy init --json` prints the full note for
each one, in file order. A CSV needs `--has-header` or `--no-header`, as for `decoy scan`. Read the
notes and edit the file before you run it:

```sh
decoy init customers.csv --has-header --output pipeline.yaml
decoy validate pipeline.yaml
```

Then run the pipeline. With the signed bundle, use `decoy run pipeline.yaml`. On a source
install, which has no native companion, use `decoy run pipeline.yaml --no-native`. If `decoy init`
reports keyed columns, set a mask secret first. Rules such as `faker`, `hash`, `fpe` and
`date_shift` are keyed.

```sh
export DECOY_MASK_SECRET=$(openssl rand -hex 32)
decoy run pipeline.yaml --no-native
```

For a scaffold without keyed columns, use `decoy run pipeline.yaml --no-native`.

`decoy validate` runs the full pre-run gate (config schema, plan compile and source preflight) and
gives one report and one exit code. `decoy run` writes the masked output to the path under
`targets:`. To start from a template, use `decoy init --preset minimal --output pipeline.yaml`. The
presets are `minimal`, `hipaa`, `pci`, `gdpr` and `generate`. The file
[`examples/mask_example.yaml`](examples/mask_example.yaml) is a complete mask pipeline.

## Common commands

| Command                          | What it does                                                                  |
|-----------------------------------|-------------------------------------------------------------------------------|
| `decoy demo`                     | Run a packaged end-to-end mask on synthetic input.                            |
| `decoy init [name\|file]`        | Write a starter `pipeline.yaml`, from a data file or from a preset (`-o FILE` writes anywhere). |
| `decoy validate <path>`          | Run the full pre-run gate: one report, one exit code.                        |
| `decoy run <path>`               | Run a pipeline: read sources, mask or generate, write targets. `--all` runs every pipeline of a project. |
| `decoy project new <dir>`        | Make a project folder (`decoy.yaml`, `pipelines/`, `out/`). `decoy project show` and `list` inspect projects. |
| `decoy setup`                    | Set the maximum memory and threads for this machine. `--max-memory` and `--threads` override one run. |
| `decoy models list`              | Show which detector models can run here; `decoy models install ner` installs spaCy and the pinned model. |
| `decoy fmt <file.decoy>`         | Print a `.decoy` file in the canonical layout. `--write` rewrites it and `--check` exits 1 when it would change. |
| `decoy convert <file>`           | Convert a pipeline between YAML and `.decoy`; the input's kind picks the direction. `-o FILE` writes the result. |
| `decoy tokenize <path>`          | Replace each `strategy: tokenize` column with a deterministic surrogate. Record the mapping in a local vault. A mask secret is required. |
| `decoy detokenize <path> <file>` | Reverse a tokenized file from its vault. Fails closed on a missing or wrong vault. |
| `decoy fit <source.csv> --has-header`         | Fit a distribution snapshot of a CSV for `statistical` generate columns. Row 1 must hold the column names, so it needs `--has-header`. Without `--include-values`, sensitive columns keep no cell values. |
| `decoy scan <path>...`           | Profile source files: distributions, PII candidates, cardinality hints. A CSV needs `--has-header` or `--no-header`. |
| `decoy report show <evidence.json>` | The post-run surface: `show`, `verify`, `fidelity`, `integrity`, `diff` and `vault` over run artifacts. |
| `decoy ci check [manifest]`      | Run the checks in a `decoy-ci/v1` manifest and write one value-free JSON, SARIF 2.1.0 or Markdown report. |
| `decoy library fsck`             | Check the project's record library (`.decoy/library`). `decoy library path` shows where it is. |
| `decoy list templates`           | List the bundled pipeline templates.                                          |
| `decoy show template <name>`     | Print one bundled template, for example `decoy show template hipaa`.          |
| `decoy explain <topic>`          | In-CLI reference: exit codes, providers, strategies, generation.              |

Six more commands are not in the table. `decoy subset` cuts a foreign-key-complete subset of
Parquet tables (use `--dry-run` first). `decoy unmask` recovers `fpe` columns from a masked file, with the build that masked it.
`decoy doctor` checks the runtime. `decoy upgrade` upgrades or rolls back. `decoy info` and
`decoy schema` print the banner and the pipeline JSON Schema. Every flag is in the generated
[command reference](docs/cli-reference.md). `decoy --help` and `decoy <command> --help` show the
same text.

Sources are local CSV, Parquet and fixed-width files, and DuckDB tables through
`decoy run --duckdb-source TABLE=DB_PATH`. Targets are local files.

## Reversible tokens

`decoy tokenize <pipeline>` replaces each `strategy: tokenize` column with a deterministic
surrogate and records the (namespace, plaintext) to token mapping in a local SQLite vault.
`decoy detokenize <pipeline> <file>` reverses it. Both need a mask secret, given with
`--mask-secret` or `global_settings.mask_secret_ref`. The vault is the full re-identification
map. Keep it off shared storage and treat it as sensitive.

## Generate synthetic data

A generate table builds rows from column types. No source rows reach the output.

`init` names the columns that hold real values from your CSV (category labels and exact numbers),
and `decoy run` refuses them until you decide: with `allow_real_categories: true` the output may
repeat those values. You can
change the column's type instead.

```console
$ decoy init source.csv --preset generate --has-header -o pipeline.yaml   # fit the CSV, write config + snapshot
# If init names columns that hold real values (labels or exact numbers): add `allow_real_categories: true` to each in pipeline.yaml.
$ decoy run pipeline.yaml --rows 5                            # preview a few rows, writes nothing
$ decoy run pipeline.yaml --out-dir output                    # generate and write the files to output/
$ decoy report fidelity source.csv output/source.synthetic.csv --generate   # score the output
```

[`examples/generate_example.yaml`](examples/generate_example.yaml) is a complete generate
pipeline. Most column kinds stream, so a large table does not need to fit in memory. `unique`
columns and columns with `min_per_parent` or `max_per_parent` are held in memory. If they exceed
the memory budget, the run stops before it writes anything and exits 5. A relative path in the
YAML is read from the folder that holds the YAML file. `global_settings.seed` fixes a plain run.
With `--master-key`, the key drives generation and the seed is not used for generated tables.
`decoy explain generation` lists every column type and option, and
`decoy validate compile pipeline.yaml --explain` shows the order the tables are built in.

## CI integration

`decoy ci check` runs the checks listed in a committed `.decoy-ci.yaml`: config or full
validation, saved-scan drift, evidence verification and an optional scan of staged files for
literal seeded identifiers. It writes one report, uploads nothing and prints no matched value.

```bash
decoy ci check .decoy-ci.yaml --format sarif --output decoy.sarif
```

- Manifest example: [`examples/decoy-ci.yaml`](examples/decoy-ci.yaml). Schema: [`docs/schemas/decoy-ci-v1.schema.json`](docs/schemas/decoy-ci-v1.schema.json).
- GitHub Actions and GitLab CI templates are in [`integrations/`](integrations). They need a pinned `decoy` on the runner.
- pre-commit: add this repository under `repos:` and enable the hook `decoy-ci-check`.
- Full contract, limits and false-positive behavior: [docs/ci-contracts.md](docs/ci-contracts.md).

## Exit codes

`decoy` returns these codes. Scripts, Make recipes, and CI
pipelines can switch on the integer; the contract is stable across releases.

| Code | Name                   | Meaning                                                                                    |
|------|------------------------|--------------------------------------------------------------------------------------------|
| 0    | `EXIT_OK`              | Success.                                                                                   |
| 1    | `EXIT_INPUT`           | Input error: config did not validate, path did not exist, flag combination was invalid, or a `unique` generate column the data cannot satisfy (`uniqueness_impossible`). Also a prompt that got no input (end of input at a prompt): `error: no input at the prompt; pass the value as a flag or run in a terminal`. |
| 2    | `EXIT_USAGE`           | The command line is wrong: an unknown command or flag, a missing argument, a bad flag value, flags that cannot go together. Click exits 2 on these, and `decoy run` gives a bad `--master-key` or `--key-label` the same code. |
| 3    | `EXIT_RUNTIME`         | A command caught a run-time failure: the engine raised an unexpected error, an output write failed, or a transient I/O problem happened. Also an internal error that escaped a command (`error: internal error (<Type>)`; `--verbose` prints the traceback, `DECOY_DEBUG=1` re-raises it; a traceback can hold row data). Also standard output that cannot be written (the reader closed it, or the disk is full): `error: could not write to standard output.` A `decoy run` that had already published its files says that the output files are complete. |
| 4    | `EXIT_FINDINGS`        | The CLI ran cleanly but found data issues (e.g. `decoy report integrity` flagged residual PII or FK preservation failures, the post-scan gate withheld a run's output (also when a key check ran out of memory), or `pre_scan: {on_findings: fail}` found a flagged column that is not masked). `decoy report diff` also exits 4 when the two runs differ. The fix is in the data being checked, not in the CLI invocation. For a key check out of memory, a larger `--max-memory` can help when the message names it. |
| 5    | `EXIT_CAPACITY`        | `decoy run` or `decoy validate preflight` refused the job: it needs more memory than the host/budget has. The engine decides which refusals count: the out-of-core-FK fan-in and memory gate, a faker pool or reorder budget that is too small, a pool over its cache budget, generated output that cannot fit the machine's memory (`generation_budget_exceeded`), a large job with no foreign keys that would hold more memory than the host can give it (`nonfk_full_frame_capacity_exceeded`; `--max-memory` does not move that ceiling, so give the job more memory or a smaller scope), and a process or worker that ran out of memory. A rejected budget setting, a disk or quota limit and a routing refusal keep their usual exit. The fix is a bigger host/cgroup ceiling or a smaller job. `decoy validate preflight`'s v1 check does not cover the ingestion peak. Generated tables whose output cannot fit exit 5 at `decoy validate` and before `decoy run` writes anything; a missing or unreadable source file exits 1 first, so this needs readable sources; a run that runs out of memory exits 5 as well. |
| 6    | `EXIT_PARTIAL`         | `decoy run` delivered some tables and withheld the rest. Reserved for best-effort delivery; no run exits 6 yet. |
| 7    | `EXIT_WARNINGS`        | The command ran clean except for advisory warnings, and `--fail-on-warning` was set. Returned by `decoy validate config` / `validate preflight` (and the `validate` aggregate). Without `--fail-on-warning` the same run exits 0. |
| 129  | -                      | Stopped by SIGHUP (the terminal or SSH session closed), 128 plus the signal. Not part of the `decoy ci` taxonomy. |
| 130  | -                      | Interrupted (Ctrl-C while a command runs or at a prompt), 128 plus SIGINT. Not part of the `decoy ci` taxonomy. |
| 143  | -                      | Stopped by SIGTERM (a container stop, a CI cancel, `timeout`, `kill`), 128 plus the signal. Not part of the `decoy ci` taxonomy. |

A command that reports several outcomes (`decoy ci check` across checks,
`decoy run --all` across pipelines) exits with the first of
**5 > 3 > 2 > 1 > 6 > 4 > 7 > 0** that occurred; a child's 6 is kept.

Constants and the order (`PRECEDENCE`) live in `decoy.cli.exit_codes`.
`decoy explain exit-codes` prints the same table from the CLI.

## Documentation

- [docs/install.md](docs/install.md): install, upgrade, rollback, offline and uninstall.
- [docs/cli-reference.md](docs/cli-reference.md): every command and flag, generated from the CLI.
- [docs/guides/shape-and-privacy/](docs/guides/shape-and-privacy/README.md): check what shape masking kept, fit and generate look-alike data, read fidelity reports, and read how the differential-privacy fit works (no install is certified for it yet).
- [docs/guides/telemetry/README.md](docs/guides/telemetry/README.md): the opt-in trace export and what it sends.
- [docs/library.md](docs/library.md) and [docs/project-layout.md](docs/project-layout.md): the record library and the project folder layout.
- [docs/ROADMAP.md](docs/ROADMAP.md): the one roadmap for the CLI and the platform.
- [CHANGELOG.md](CHANGELOG.md): release notes. [CODEMAP.md](CODEMAP.md): a map of the source.
- [decoy-engine](https://github.com/decoy-data/decoy-engine): the library behind the CLI. Import it directly to embed masking or generation in your own Python tool.

## Contributing and security

[CONTRIBUTING.md](CONTRIBUTING.md) explains how to build, test and propose changes. Report a
vulnerability privately as described in [SECURITY.md](SECURITY.md). The trademark policy is
[TRADEMARKS.md](TRADEMARKS.md).

## License

Functional Source License, Version 1.1, Apache 2.0 Future License
(FSL-1.1-ALv2). `decoy-engine` moves to the same license from its first FSL
release onward; engine 0.22.0 and earlier stay Apache-2.0; 0.23.0 and later, including the 0.28.39 this CLI pins
today, are FSL-1.1-ALv2. You may use, modify and
redistribute Decoy for any purpose except a Competing Use: offering it, or
something substantially similar built from it, to others as a commercial
product or service. Internal production use is allowed. Each release
converts to the Apache License 2.0 on the second anniversary of its
release. FSL is source-available, not OSI open source. See `LICENSE.md` for
the full terms, [`LICENSING.md`](LICENSING.md) for a plain-English FAQ, and
`TRADEMARKS.md` for the trademark policy.
