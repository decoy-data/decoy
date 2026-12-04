# decoy

Decoy masks real data and generates synthetic data for test environments. You describe a
pipeline in a `.decoy` file, and `decoy` writes a masked or generated copy that is repeatable:
the same input, seed and keys give the same output.

`decoy` runs locally. There is no server and no account, and your input and output data stay on
your machine. A once-a-day update check sends no data and you can turn it off. Trace export is
opt-in ([telemetry guide](docs/guides/telemetry/README.md)).

`decoy` is the command-line front end for the
[`decoy-engine`](https://github.com/decoy-data/decoy-engine) library. It is for one person or one
CI job on one machine. It is source-available under the Functional Source License: use it for
anything except building a competing product (see [License](#license)).

## How a run works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/pipeline-steps-dark.png">
  <img src="docs/assets/readme/pipeline-steps.png" width="960" alt="The six stages of a pipeline run, in order: read the source files, subset the rows (optional), pre-scan for sensitive columns (optional), mask or generate one table at a time, post-scan the output for leaks and fidelity, and deliver the finished files to the targets.">
</picture>

A pipeline reads the sources, masks or generates each table, checks the result and only then
delivers it. If the post-scan finds a leak, the output is withheld and the run exits 4.

## Install

Decoy ships as a signed bundle for Linux and macOS: a managed Python, the matching engine, the
native Rust companion and the CLI. One command installs it and puts `decoy` on your `PATH`:

```sh
curl -LsSf https://decoy.dev/cli/install.sh | sh
decoy --version
decoy doctor
```

Supported targets are `linux-x86_64`, `linux-aarch64` and `macos-arm64`. Windows and Intel Macs
are not supported at launch. [docs/install.md](docs/install.md) has the offline install, upgrade,
rollback and uninstall steps. To work on the CLI itself, install from a clone as described in
[CONTRIBUTING.md](CONTRIBUTING.md).

## Quick start

Run the bundled demo. It needs no config and writes to `./decoy_demo/`:

```sh
decoy demo
```

Then mask your own CSV. `decoy init` scans the file, picks a strategy for each column and writes
a `.decoy` pipeline:

```sh
decoy init customers.csv --has-header -o pipeline.decoy
```

```decoy
decoy 1

pipeline {
  seed 42

  mask customers from csv("customers.csv", header: true) to csv("customers.masked.csv") {
    # REVIEW: The scan detected email addresses. Faker replaces with synthetic emails.
    email : faker(person_email) ?
    # REVIEW: The scan detected SSNs. Hash preserves joinability without exposing the value.
    ssn : hash in ssn ?
  }
}
```

Every rule the scan suggested ends with `?` and has a `# REVIEW:` comment above it. Check each
rule, remove its `?`, then validate and run:

```sh
export DECOY_MASK_SECRET=$(openssl rand -hex 32)
decoy validate pipeline.decoy
decoy run pipeline.decoy --mask-secret env:DECOY_MASK_SECRET
```

`decoy validate` runs the full pre-run gate (config, plan compile and source preflight) and gives
one report and one exit code. `decoy run` prints where it wrote each file. Keyed strategies such
as `hash` need the mask secret, and `decoy init` tells you when the pipeline has one.

- To start from a template, use `decoy init --preset hipaa -o pipeline.decoy`. The presets are
  `minimal`, `hipaa`, `pci`, `gdpr` and `generate`.
- [`examples/mask_example.decoy`](examples/mask_example.decoy) is a complete mask pipeline.
- The [Decoy language guide](docs/guides/decoy-language/README.md) covers the whole format.
- If you have a YAML pipeline from an earlier version, convert it with
  `decoy convert pipeline.yaml -o pipeline.decoy`.

## Generate synthetic data

A `generate` table builds rows from column definitions. No source rows reach the output.

```sh
decoy init --preset generate -o generate.decoy    # write a starter generate pipeline
decoy run generate.decoy --rows 5                 # preview a few rows, writes nothing
decoy run generate.decoy                          # generate and write the targets
```

[`examples/generate_example.decoy`](examples/generate_example.decoy) has two tables joined by a
foreign key. [Generating data](docs/guides/decoy-language/04-generating.md) lists the column
kinds and explains previews, seeds and memory limits. To generate data shaped like a real file,
see [fit and generate](docs/guides/shape-and-privacy/03-fit-and-generate.md).

## Common commands

| Command                          | What it does                                                          |
|----------------------------------|-----------------------------------------------------------------------|
| `decoy demo`                     | Run a packaged end-to-end mask on synthetic input.                    |
| `decoy init [name\|file]`        | Write a starter `.decoy` pipeline from a data file or a preset.       |
| `decoy validate <path>`          | Run the full pre-run gate: one report, one exit code.                 |
| `decoy run <path>`               | Run a pipeline: read sources, mask or generate, write targets.        |
| `decoy scan <path>...`           | Profile source files for PII candidates. A CSV needs `--has-header` or `--no-header`. |
| `decoy fmt <file.decoy>`         | Put a `.decoy` file in the canonical layout (`--write`, `--check`).   |
| `decoy tokenize <path>`          | Replace `tokenize` columns with reversible tokens kept in a local vault; `decoy detokenize` reverses it. The vault is the re-identification map, so keep it private. |
| `decoy report show <evidence.json>` | Inspect a finished run: `show`, `verify`, `fidelity`, `integrity`, `diff`, `vault`. |
| `decoy ci check [manifest]`      | Run the checks in a CI manifest and write one JSON, SARIF or Markdown report. |
| `decoy explain <topic>`          | In-CLI reference: exit codes, keys, strategies, generation.           |

The generated [command reference](docs/cli-reference.md) lists every command and flag.
`decoy --help` and `decoy <command> --help` show the same text.

## CI integration

`decoy ci check` runs the checks listed in a committed `.decoy-ci.yaml` manifest: validation,
saved-scan drift, evidence verification and an optional scan of staged files. It writes one
report, uploads nothing and prints no matched value.

```sh
decoy ci check .decoy-ci.yaml --format sarif --output decoy.sarif
```

[docs/ci-contracts.md](docs/ci-contracts.md) has the full contract.
[`examples/decoy-ci.yaml`](examples/decoy-ci.yaml) is a manifest to copy, and
[`integrations/`](integrations) holds GitHub Actions and GitLab CI templates and the pre-commit
hook.

## Exit codes

Scripts and CI jobs can switch on the exit code. The contract is stable across releases.

| Code | Name            | Meaning                                                              |
|------|-----------------|----------------------------------------------------------------------|
| 0    | `EXIT_OK`       | Success.                                                             |
| 1    | `EXIT_USAGE`    | The config, a path or a flag combination is wrong.                   |
| 2    | `EXIT_WARNINGS` | Warnings with `--fail-on-warning` set, or a bad option.              |
| 3    | `EXIT_RUNTIME`  | The run failed: an engine error, a failed write or an I/O problem.   |
| 4    | `EXIT_FINDINGS` | The command ran but found data issues, such as a leak in the output. |
| 5    | `EXIT_CAPACITY` | The job needs more memory than the host or the budget has.           |
| 6    | `EXIT_PARTIAL`  | Reserved for partial delivery. No run exits 6 yet.                   |
| 130  | -               | Interrupted with Ctrl-C.                                             |

A command that reports several outcomes exits with the first of **5 > 3 > 1 > 6 > 4 > 2 > 0**
that occurred. [docs/exit-codes.md](docs/exit-codes.md) has the full meaning of each code, and
`decoy explain exit-codes` prints it from the CLI.

## Status

The CLI is at version 0.1.0 on `main`. Version 1.0.0 is the first release, targeted for the end
of December 2026. It covers the CLI and the engine for one user; the token vault and the CI
checks are part of it. Reading from and writing to S3 and GCS is not on `main` yet: a cloud
source or target is refused with a clear error. [docs/ROADMAP.md](docs/ROADMAP.md) lists the
work for 1.0.0 and the state of each item.

The version 1 threat model is accidental leaks. It does not defend against a hostile process on
the same host.

## Documentation

- [docs/install.md](docs/install.md): install, upgrade, rollback, offline and uninstall.
- [docs/guides/decoy-language/](docs/guides/decoy-language/README.md): the `.decoy` pipeline format, from a first pipeline to subsets and checks.
- [docs/guides/shape-and-privacy/](docs/guides/shape-and-privacy/README.md): check what shape masking kept, fit and generate look-alike data, and read fidelity reports.
- [docs/cli-reference.md](docs/cli-reference.md): every command and flag, generated from the CLI.
- [docs/exit-codes.md](docs/exit-codes.md) and [docs/ci-contracts.md](docs/ci-contracts.md): the exit-code and CI contracts.
- [docs/library.md](docs/library.md) and [docs/project-layout.md](docs/project-layout.md): the record library and the project folder layout.
- [CHANGELOG.md](CHANGELOG.md): release notes. [CODEMAP.md](CODEMAP.md): a map of the source.
- [decoy-engine](https://github.com/decoy-data/decoy-engine): the library behind the CLI. Import it to embed masking or generation in your own Python tool.

## Contributing and security

[CONTRIBUTING.md](CONTRIBUTING.md) explains how to build, test and propose changes. Report a
vulnerability privately as described in [SECURITY.md](SECURITY.md).

## License

Functional Source License, Version 1.1, Apache 2.0 Future License
(FSL-1.1-ALv2). `decoy-engine` moves to the same license from its first FSL
release onward; engine 0.22.0 and earlier stay Apache-2.0; 0.23.0 and later, including the 0.28.10 this CLI pins
today, are FSL-1.1-ALv2. You may use, modify and
redistribute Decoy for any purpose except a Competing Use: offering it, or
something substantially similar built from it, to others as a commercial
product or service. Internal production use is allowed. Each release
converts to the Apache License 2.0 on the second anniversary of its
release. FSL is source-available, not OSI open source. See `LICENSE.md` for
the full terms, [`LICENSING.md`](LICENSING.md) for a plain-English FAQ, and
`TRADEMARKS.md` for the trademark policy.
