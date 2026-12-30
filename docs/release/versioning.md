# Versioning policy

`decoy-cli` follows [Semantic Versioning 2.0.0](https://semver.org/). The first public release is 0.1.0, and the releases after it are 0.1.1, 0.1.2 and so on (decided 2026-12-26). Until 1.0, the rules in [Before 1.0](#before-10) replace the bump rules.

`decoy-cli` and `decoy-engine` each carry their own version number; they bump independently. The CLI pins one engine release exactly (`decoy-engine==X.Y.Z`), and that pin documents the engine surface it was tested against. Users get the CLI as a signed per-platform bundle that contains the matched engine.

## Bump rules

From 1.0 on, a release at version `MAJOR.MINOR.PATCH` follows these rules:

| Bump | Trigger |
|---|---|
| MAJOR | Backwards-incompatible change to the public CLI surface: a removed command, a removed flag, a renamed flag, an exit-code re-classification, a YAML schema field rename, a `decoy.cli.exit_codes` constant renamed or removed. |
| MINOR | Backwards-compatible additive change: a new command, a new flag (with a safe default), a new template, a new exit-code constant added (existing values unchanged), a new YAML schema field that defaults to a safe value. |
| PATCH | Bug fix or doc-only change with no surface change: a help-text fix, a typed-error message improvement, a workflow file update that does not change the smoke contract, a CHANGELOG-only commit. |

## Public surface (the contract MAJOR protects)

From 1.0 on, these change only in a new MAJOR version:

1. The set of `decoy <verb>` commands and their flags.
2. Exit-code integer values 0 to 7, 129, 130 and 143 (the named constants in `decoy.cli.exit_codes` may evolve; the integers may not).
3. The V2 `PipelineConfig` YAML schema (engine-owned; the CLI propagates the engine's contract).
4. The `--json` envelope shape per command (the JSON output that scripts pipe into).
5. The set of bundled templates surfaced by `decoy list templates`.
6. The public `DECOY_*` environment variable names listed in [frozen-surfaces.md](frozen-surfaces.md), and what each one sets.

These are NOT stable and may change across MINOR boundaries:

1. Help-text wording.
2. Spinner text and `--verbose` log line shape.
3. `decoy explain <topic>` body text.
4. Internal modules under `decoy.cli._*`, `decoy.ui.*`, `decoy.templates.*`, and every other module (see "Stability tiers").
5. The default Faker / Mimesis adoption matrix.
6. The `--max-memory` limit. A release may refuse more jobs than before.
7. The route names `decoy run --explain-plan` shows and the per-route metrics. They follow the engine compatibility contract notice.

## Stability tiers

Every name of the CLI's Python surface has one tier, set in `src/decoy/_stability.py`. The surface is the root `decoy` names, `decoy.api` and `decoy.cli.exit_codes`. A sentry fails on a name with no tier.

- **Frozen.** `decoy.__version__` and the names in `decoy.cli.exit_codes.__all__`. They follow the rules above from 1.0 on. A frozen name cannot become experimental inside a major version.
- **Experimental.** The names below. They ship and work. Their names and shape may change in a MINOR release (before 1.0, in any release), and the CHANGELOG says when they do. Each docstring starts with `Experimental:`. Determinism is not experimental: `decoy.mask` output follows the same engine contract as `decoy run`.
- **Internal.** Every other module and name, including `decoy.cli.*`, `decoy.ci`, `decoy.lang` and any path other than the three above. The promise covers only the three surface paths; another path to a surface object is an internal path to it.

The experimental names, one per line:

```
ConfigValidationError
MaskSecretConfigError
PreScanBlockedError
PreScanFailedError
PreScanWarning
UnsupportedCloudEndpointError
mask
scan
```

The connector SDK and the custom provider functions belong to the engine and are experimental there. See engine contract 3.6.

## Before 1.0

- Every release may add features and may make a breaking change. This includes a 0.1.N release.
- The CHANGELOG names each break. Read it before you upgrade. On the website install, `decoy upgrade` moves to a newer release when there is one, and `decoy upgrade --version X.Y.Z` installs the one you name.
- A release may write other bytes than the release before it for the same input, secret and config (decided 2026-12-26). This includes masked values. The CHANGELOG names each change of masked values. One release gives the same output each time.
- To join new rows to data that an earlier release masked, mask the source again with one release, parents and children together. Or keep the earlier release, with the same config and secret.
- Before you upgrade, reverse the `fpe` columns that you still need in the clear. Use the release that masked them.
- A release with only fixes has no number form of its own. It takes the next free number.
- The exit-code integers keep their meaning already now.

1.0 comes when the product is stable. It has no date. It is the first version with full support. It means that the public surface above is stable, and that no release breaks it without a new MAJOR version. [The 1.0 step](gates.md#the-10-step) lists what must happen first.

The first public release, `0.1.0`, is gated on:

- License files that name the licensor, Cameron Keeperman (decided 2026-12-27). The license is FSL-1.1-ALv2.
- Publication of the signed bundles to the download host.
- A recorded canonical smoke install on each supported platform.
- The completed release readiness instance.

## Release process

A release is a bundle release, built and signed as described in the [packaging spec](../plans/2026-10-22-cli-distribution-and-packaging-spec.md). Nothing goes to a public package index.

1. Run `decoy --version` and confirm the value matches `pyproject.toml`'s `version`.
2. Append a new section to `CHANGELOG.md` under `## [X.Y.Z] - YYYY-MM-DD`.
3. Tag the release on `main` with `git tag vX.Y.Z` and push the tag.
4. Trigger the `release-smoke.yml` workflow on the tag. The smoke gate must be green before any bundle is published.
5. Build and sign the bundle for each platform, then publish the bundles, `SHA256SUMS` and the version document to the download host.

## Engine compatibility

`decoy-cli` X.Y.Z pins one engine release exactly (`decoy-engine==A.B.C`), and the bundle ships that release. There is no range to resolve. Moving to another engine release is a CLI release that changes the pin; the CHANGELOG entry names the engine version. Crossing an engine MAJOR boundary requires a CLI MINOR (additive) or MAJOR (breaking) bump. Before 1.0 it takes the next free number.
