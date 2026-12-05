# Handoff: README redesign for `decoy` and `decoy-engine`

Status: current. Written 2026-12-05. For the owner and whoever reviews or continues the README
work.

## Where it is

Both repositories carry the work on the branch `claude/peaceful-einstein-lwj1vs`. No pull request
is open.

| Repository | Commit | Subject |
|---|---|---|
| `decoy-data/decoy` | `70d5a17` | docs(readme): rebuild the README as a landing page on .decoy pipelines |
| `decoy-data/decoy-engine` | `d140c8a` | docs(readme): trim the README to a landing page and add the fit diagram |

This handoff is a second commit on the same branch of the CLI repository.

## Completed

1. **A guide for both READMEs.** [docs/readme-guide.md](../readme-guide.md) states the rule (the
   README is a landing page, not the manual), the published guides it follows, the sections each
   README holds, the writing rules, where moved content lives, and the tests that hold the README.
   `CONTRIBUTING.md` links it, and the engine README links it too.
2. **CLI README rebuilt.** [README.md](../../README.md) went from 2,308 words to about 1,440. The
   install command is at line 32 (it was at line 52). Order: opening, how a run works, install,
   quick start, generate, common commands, CI, exit codes, status, documentation, contributing,
   license.
3. **Pipelines are `.decoy` files throughout.** Every pipeline example and command in the CLI
   README uses `.decoy`. YAML appears only in the `decoy convert` line and in the name of the CI
   manifest. The quick-start and generate commands were run before they were written in.
4. **Engine README trimmed.** The quickstart reads the version from `decoy_engine.__version__`
   and says that `run_pipeline` returns tables and does not write the target file. The native
   companion build steps and the repository layout became links.
5. **One diagram per README**, drawn with the
   [diagram-design](https://github.com/cathrynlavery/diagram-design) skill in its default skin.
   Each has an HTML source and a light and a dark PNG.
6. **Content that left the README has a home.**
7. **`.decoy` examples** beside the two YAML examples, with a test that each pair compiles to the
   same config.

## How to find each piece

CLI repository (`decoy`):

| What | Path |
|---|---|
| The guide | `docs/readme-guide.md` |
| The README | `README.md` |
| Full exit-code table | `docs/exit-codes.md` |
| Generate detail (paths, seed and key, memory) | `docs/guides/decoy-language/04-generating.md`, section "Running a generate pipeline" |
| Optional extras of a source install | `docs/install.md`, last section |
| Diagram: the six stages of a run | `docs/assets/readme/pipeline-steps.html`, `pipeline-steps-dark.html` and the two `.png` files |
| `.decoy` examples | `examples/mask_example.decoy`, `examples/generate_example.decoy` |
| Allowlist growth for the shorter command table | `tests/sentry/baselines/readme-table-omitted.json`, `scripts/dev/sentry_registry.toml` (nine `approved_growth` rows dated 2026-12-04), `tests/sentry/allowlist-before.json` |
| Exit-code doc test, now reading both pages | `tests/sentry/cli_text/test_exit_code_docs.py` |
| License-sentence test, one sentence removed | `tests/unit/test_pyproject_metadata.py` |
| Example twin test | `tests/unit/test_bundled_examples.py` |

Engine repository (`decoy-engine`):

| What | Path |
|---|---|
| The README | `README.md` |
| Diagram: callers, the three engine stages, the result | `docs/assets/readme/engine-architecture.html`, `engine-architecture-dark.html` and the two `.png` files |

## Decisions recorded

- **Command table.** The README table dropped from 19 commands to 10. The owner chose to record
  the nine omitted commands (`convert`, `detokenize`, `fit`, `library`, `list`, `models`,
  `project`, `setup`, `show`) on the `readme-table-omitted` allowlist with a dated decision,
  rather than keep all rows or drop the completeness test.
- **License sections.** Both are held word for word by tests, so they were not reworded. The one
  change is that the CLI intro no longer repeats the "becomes Apache-2.0" sentence, and that
  sentence left the allowlist in the test.
- **Exit codes.** The README keeps one short line per code and the precedence line. The full
  wording moved to `docs/exit-codes.md`, and the sentry checks the long wording there.
- **Diagram skin.** The skill's default palette was kept. No Decoy brand colours were applied.

## Test results

- CLI: `scripts/dev/gates.sh` passed every step. Sentry 2,289 passed, layers 24 passed, affected
  tests 6,555 passed and 24 skipped, no failures.
- Engine: `tests/sentry` and `tests/unit/test_pyproject_metadata.py` gave 9,983 passed, 5 failed
  and 2 errors. None of the seven reads the README. Four failures are in
  `tests/sentry/layout/test_import_layers.py`, which needs `import-linter` (it lives in
  `.venv-layers`, not the main environment). The other failure and the two errors are in
  `tests/sentry/release/test_public_signatures.py`, which needs release tags that the shallow
  checkout did not have. Run both on a full clone to confirm.

## Not done

- **Root help still shows YAML.** `decoy --help` lists `decoy validate pipeline.yaml`,
  `decoy run pipeline.yaml` and other YAML examples (`_ROOT_HELP` in `src/decoy/__main__.py`).
- **`decoy explain` still describes YAML.** The `pipeline` and `yaml` topics describe the YAML
  shape.
- **Fit from a CSV writes YAML only.** `decoy init FILE --preset generate` has no `.decoy` form,
  so the README does not use it and links the fit guide instead.
- **YAML examples and templates remain.** `examples/*.yaml` and `src/decoy/templates/*.yaml`
  were left in place; the tests still read them.
- **Engine link resolves after merge.** The engine README links
  `docs/readme-guide.md` on the CLI repository's `main`, which does not exist until this branch
  merges.
- **No changelog entry.** The change is docs, examples and tests, so no `CHANGELOG.md` entry or
  engine fragment was added.

## Next steps

1. Review the two commits and open a pull request in each repository. Merge the CLI one first so
   the engine README's link to the guide resolves.
2. Decide whether the diagrams should use Decoy brand colours. If so, edit the four HTML files
   and export the PNGs again as the guide describes.
3. Plan the remaining `.decoy` gaps listed above: the root help text, the `explain` topics and a
   `.decoy` form of the fit scaffold.
