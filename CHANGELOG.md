# Changelog

All notable changes to the `decoy` CLI land here. The CLI ships as a signed
bundle (the `decoy` import package, the `decoy` console script and the pinned
engine), not from PyPI.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
version numbers follow the [versioning policy](docs/release/versioning.md).

## [Unreleased]

## [0.1.0] - YYYY-MM-DD

The first release. Decoy is a command-line tool that masks real data, or generates new rows, for
test environments. It runs on your machine, with no server and no account. You write the job once
as a pipeline, in YAML or in the `.decoy` language. With one release, the same input, secret and
config give the same output.

### What you can do

- **Try it.** `decoy demo` masks a sample file that it makes for you.
- **Start a pipeline.** `decoy init` reads your files and writes a pipeline with a note beside each
  suggestion. `decoy validate` checks it before anything is written. `decoy run` runs it.
- **Scan.** `decoy scan` shows which columns look sensitive and how the values spread. It saves
  scans, and `decoy scan diff` compares two of them.
- **Mask.** Hide, replace, shift or group values column by column. Keep joins between tables with a
  shared namespace.
- **Generate.** Write rows from column types that you choose, or from a summary of a real file that
  `decoy fit` makes. `decoy run --rows N` previews them.
- **Cut a subset.** `decoy subset` cuts a smaller set of related Parquet tables and keeps their keys
  intact.
- **Get values back.** `decoy unmask` reverses `fpe` columns and vaulted columns. It asks for proof
  that the file and the vault are of one run. `decoy tokenize` and `decoy detokenize` replace
  values with tokens and reverse them.
- **Report.** A run can write an evidence file. `decoy report` shows and verifies it, scores a
  generated file, checks a masked file against its source and compares two runs.
- **Run it in CI.** `decoy ci check` runs pipeline checks and compares saved scans. It writes JSON,
  SARIF or Markdown. Templates for GitHub Actions and GitLab CI are included.
- **Be told.** `--notify` sends the outcome of a run to a webhook, Slack or e-mail.
- **Keep a project.** `decoy project new` makes a folder for your pipelines, and `decoy run --all`
  runs every one of them.

### Systems and formats

- Linux on x86-64 and arm64 (glibc 2.28 or newer), and macOS on Apple Silicon.
- A signed bundle that brings its own Python. There is no `pip install`.
- Reads and writes local CSV, Parquet and fixed-width files. Reads DuckDB tables with
  `--duckdb-source`.
- In Python, `decoy.mask` and `decoy.scan` are experimental.

### Known limits

- Windows and Intel Macs are not supported.
- `decoy run` refuses S3 and GCS sources and targets. It does not connect to a database.
- One user or one CI job on one machine. There is no team server.
- `decoy init` guesses from the rows that it reads. Check every column.
- A column with a declared type does not work with `--chunked`, so the run holds the whole table in
  memory. Generated `unique` columns and columns with `min_per_parent` or `max_per_parent` are held
  in memory too.
- In a CSV column with no declared type, words such as `NA` and `null` are read as empty.
- Before 1.0 a release can make a breaking change, and masked values can change between releases.
  Mask related files with one release, and unmask with the release that masked.
- `decoy fit` keeps no values of a column that it treats as sensitive. Without `--include-values`,
  generated values for such a column do not look like yours. With it, the snapshot holds real data.
- Generated dates keep the mix of years, not of months or weekdays.
- The fidelity report compares one column at a time and can rate wrong output well.
- `decoy fit --epsilon` (differential privacy) refuses on every install.
- A run that is killed can leave a temporary folder that holds source data. `decoy doctor` counts
  such folders.

The changes made before this release are in
[changelog-before-0.1.0.md](docs/release/changelog-before-0.1.0.md).
