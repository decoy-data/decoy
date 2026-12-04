# README guide

Status: current

How the `decoy` and `decoy-engine` READMEs are built, and why. Read this before you change
either one. The engine repository links here rather than keeping a second copy.

## The rule

The README is a landing page, not the manual. It answers three questions for someone who has
never seen Decoy:

1. What is this, and is it for me?
2. How do I install it and get one successful run?
3. Where is everything else?

A line stays in the README only if a first-time reader needs it to answer one of those. Anything
else moves to `docs/` and the README keeps a one-line link.

## Where the rule comes from

These are the established guides the layout follows. Each one settles a different question.

| Source | What we take from it |
|---|---|
| [Art of README](https://github.com/hackergrrl/art-of-readme) | Order content from broad to specific, so a reader can stop as soon as they know whether the tool fits. |
| [Standard Readme](https://github.com/RichardLitt/standard-readme) | The section set and its order: description, install, usage, contributing, license. |
| [Diátaxis](https://diataxis.fr/) | Tutorials, how-to guides, reference and explanation are different documents. A README that grows long is usually holding reference. |
| [Command Line Interface Guidelines](https://clig.dev/) | Lead with examples. The tool's own `--help` and `explain` are the first line of reference. |
| [Make a README](https://www.makeareadme.com/) | The conventional section names, so readers find things where they expect them. |

## Sections of the CLI README

In this order. The first command a reader can copy must appear within the first 40 lines.

| Section | Holds | Does not hold |
|---|---|---|
| Opening | What Decoy does in two sentences, that it runs locally, who it is for, one sentence on the license. | License terms. The pipeline steps. |
| How a run works | One diagram of the six pipeline stages and two sentences. | Stage-by-stage detail. |
| Install | The one install command, supported targets, a link to `docs/install.md`. | Offline install, extras, upgrade steps. |
| Quick start | `decoy demo`, then `init`, `validate` and `run` on the reader's own file, with one sample `.decoy` file. | Every `init` option. Every preset body. |
| Generate synthetic data | Three commands and links to the guides. | Memory limits, seed and key rules. |
| Common commands | About ten commands a new user meets first. | The full command list. That is `docs/cli-reference.md`. |
| CI integration | One paragraph, one command, links. | The manifest contract. |
| Exit codes | One short line per code and the precedence line. | The full meaning of each code. That is `docs/exit-codes.md`. |
| Status | Version, release target, the one large thing not built yet, the threat model. | Roadmap rows. That is `docs/ROADMAP.md`. |
| Documentation | A list of links, one line each. | |
| Contributing and security | Links. | |
| License | The reviewed license paragraph. | |

## Sections of the engine README

The engine is a library, so "usage" is Python and the API table replaces the command table.

| Section | Holds | Does not hold |
|---|---|---|
| Opening | What the engine is, that most people want the CLI, who should read on. | License terms. |
| How it fits | One diagram: the CLI and your code both call the engine, which validates, compiles and executes. | Internal module structure. |
| Install | That the engine ships inside the CLI bundle, the clone install, supported Python versions, the extras table. | How to build the native companion. That is `decoy-engine-native/README.md`. |
| Quickstart | One complete, runnable Python example. | Variations. Those are `docs/recipes.md`. |
| Public API | The entry points most callers need, and what counts as private. | Every public name. That is `decoy_engine.__all__` and the API reference. |
| Status | Version, the freeze rules, the threat model. | Roadmap rows. |
| Documentation, Contributing and security, License | Links and the license paragraph. | The repository layout. That is `CODEMAP.md`. |

## Writing rules

- **Pipelines are `.decoy` files.** Every pipeline example, file name and command in the README
  uses `.decoy`. YAML appears once, as the `decoy convert` line for people who have an older
  file. Two YAML files are not pipelines and keep their names: the CI manifest
  (`.decoy-ci.yaml`) and the project marker (`decoy.yaml`).
- **One example per feature.** Show the common case. Variations go in a guide.
- **Only commands that were run.** Before you add or change a command in the README, run it and
  read the output.
- **No roadmap row numbers and no slice names.** They mean nothing to a new reader and go stale.
- **Say a thing once.** If two sections need the same fact, one of them links to the other.
- **Plain words.** Short sentences, present tense, the same word for the same thing throughout.

## Where moved content lives

| Was in the README | Now in |
|---|---|
| The full exit-code table | [docs/exit-codes.md](exit-codes.md) |
| Generate details: paths, seed and key, memory limits | [docs/guides/decoy-language/04-generating.md](guides/decoy-language/04-generating.md) |
| Optional extras of a source install | [docs/install.md](install.md) |
| Commands left out of the table | [docs/cli-reference.md](cli-reference.md), generated from the CLI |
| Planned work and roadmap rows | [docs/ROADMAP.md](ROADMAP.md) |
| Engine: native companion build steps | `decoy-engine-native/README.md` in the engine repository |
| Engine: repository layout | `CODEMAP.md` in the engine repository |

## Diagrams

Each README has one diagram, drawn with the
[diagram-design](https://github.com/cathrynlavery/diagram-design) skill in its default skin at
the `doc-inline` width (960). The source of each diagram is a self-contained HTML file. The
README shows a PNG exported from it at double resolution, in a light and a dark version chosen
by a `<picture>` element.

| README | Diagram type | Files |
|---|---|---|
| `decoy` | Steps: the six stages of a run | `docs/assets/readme/pipeline-steps*.html` and `.png` |
| `decoy-engine` | Architecture: callers, the three engine stages, the result | `docs/assets/readme/engine-architecture*.html` and `.png` in the engine repository |

To change a diagram, edit both HTML files (light and dark), run the skill's `self_check.py` and
`verify_geometry.py` on them, look at the render, then export the two PNGs again. Keep the `alt`
text in the README in step with the picture: it must say everything the picture says. A diagram
earns its place only if it replaces a paragraph, so keep it to one per README.

## Checks that hold the README

These tests read the CLI README. A change that breaks one is either a mistake or a decision to
record.

| Test | What it holds |
|---|---|
| `tests/unit/test_surface_docs_consistency.py` | Every row of the Common commands table is a real command. A command left out of the table is on the `readme-table-omitted` allowlist, which grows only with a dated owner decision in `scripts/dev/sentry_registry.toml`. |
| `tests/sentry/cli_text/test_exit_code_docs.py` | The README and `docs/exit-codes.md` list every exit code and the precedence line. The full wording is checked in `docs/exit-codes.md`. |
| `tests/unit/test_pyproject_metadata.py` | The license sentences in the README. Do not reword the License section without updating the allowlisted sentences there. |
| `tests/unit/test_bundled_examples.py` | Each example the README links has a `.decoy` file that compiles to the same config as its YAML twin. |

## Before you merge a README change

1. Does every new line help a first-time reader decide, install or get a first run? If not, it
   belongs in `docs/`.
2. Is the first copyable command still within the first 40 lines?
3. Did you run every command you added or changed?
4. Do all pipeline examples use `.decoy`?
5. Do the links resolve, and do the tests above pass?
