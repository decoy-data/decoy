"""The `decoy explain` topic texts: one `Topic` per concept, built by `build_topics`.

The text lives here so `decoy.cli.explain` keeps only the command and its rendering. The
`transforms` topic lists the engine's registry, which the command owns, so the command passes
that builder in.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from decoy.cli import gen

# Which declared column types `--chunked` takes, in `decoy explain chunked`.
_TYPED = (
    "A column declared as string, integer or date (`logical_type`) streams, also with\n"
    "`error_policy` fail or null. With fail, a bad value stops the run and nothing is\n"
    "written. With null, the cell becomes empty and the run goes on; it says how many\n"
    "per column. A decimal or currency type and `output_format` need the\n"
    "whole table: run those without --chunked.\n\n"
)


@dataclass(frozen=True)
class Topic:
    name: str
    summary: str
    body: str = ""
    see_also: tuple[str, ...] = ()
    # Builds the body on demand when part of it comes from an engine registry; `body` is then "".
    render: Callable[[], str] | None = None

    def text(self) -> str:
        return self.render() if self.render is not None else self.body


def build_topics(transforms_body: Callable[[], str]) -> dict[str, Topic]:
    """Every topic by name, in the order `decoy explain` lists them."""
    return {
        "modes": Topic(
            name="modes",
            summary="What `decoy run --mode` does and which mode to pick.",
            body=(
                "decoy run dispatches one of two modes:\n\n"
                "  mask       Replace columns of an input CSV with masked values.\n"
                "             The default. Pick when you have real data and want to share a sanitized copy.\n"
                "  generate   Build a synthetic dataset from scratch.\n"
                "             Pick when you don't have real data and need realistic-looking rows for testing.\n\n"
                "Mode is inferred per-table from the YAML: a table with `columns:` is a\n"
                "mask table, one with `generate_columns:` is a generate table (the old\n"
                "top-level `mode:` key was removed). The --mode flag is\n"
                "now only a label for progress/JSON output; it does not override what the\n"
                "tables declare."
            ),
            see_also=("decoy run --help", "decoy explain pipeline"),
        ),
        "transforms": Topic(
            name="transforms",
            summary="Every masking strategy the engine registers, with the common ones described.",
            render=lambda: transforms_body(),
            see_also=(
                "decoy explain generation",
                "decoy explain pipeline",
                "decoy list strategies",
            ),
        ),
        "generation": Topic(
            name="generation",
            summary="Generate synthetic data: the workflow, paths, seed versus key, and every column type.",
            render=lambda: gen.generation_body(),
            see_also=("decoy explain unique", "decoy explain keys", "decoy run --help"),
        ),
        "disguises": Topic(
            name="disguises",
            summary="Bundles of transforms that map to a regulation or use case.",
            body=(
                "A Disguise is a named set of (column-pattern -> transform) defaults. Two ship today:\n\n"
                "  default   The fallback. Generic name/email/SSN handling.\n"
                "  hipaa     Rules for 17 of the 18 categories of 45 CFR 164.514(b)(2), for\n"
                "            the columns a scan recognises. Not a Safe Harbor certification.\n\n"
                "Pick a Disguise by hand via `decoy show template hipaa` (gets the pipeline shape\n"
                "you'd start from) or by browsing the engine source under decoy_engine.disguises.\n\n"
                "The V1 FORECAST recommender (which scored Disguises against a scan and drafted\n"
                "a pipeline) was retired; pick the Disguise by\n"
                "hand from the templates set for now."
            ),
            see_also=("decoy show template hipaa", "decoy explain transforms"),
        ),
        "output": Topic(
            name="output",
            summary="--json / --quiet / --verbose and the stdout/stderr contract.",
            body=(
                "Commands take the same three flags, with the exceptions below. They never\n"
                "combine:\n\n"
                "  --json      Structured JSON object on stdout, progress + errors on stderr.\n"
                "              Use in scripts and pipes.\n"
                "  --quiet/-q  Nothing on stdout. Errors still go to stderr; exit code carries\n"
                "              success or failure. Use in cron / CI.\n"
                "  --verbose/-v  Adds debug logs and stack traces to stderr. Use when something\n"
                "              broke and you want details.\n\n"
                "Exceptions:\n"
                "  No --json: ci check, library clean, library export, library fsck, library path, library prune, library ref\n"
                "  No --quiet: library clean, library diff, library export, library fsck, library list, library path, library prune, library ref, library show\n"
                "  No --verbose: library clean, library diff, library export, library fsck, library list, library path, library prune, library ref, library show\n"
                "`ci check` takes `--format json` for a JSON report.\n\n"
                "Stdout is the data plane. Errors always go to stderr -- `decoy run x.yaml > out.csv`\n"
                "produces a clean CSV file even when warnings were logged.\n\n"
                "Environment overrides:\n"
                "  NO_COLOR=1     Strip ANSI from every output mode.\n"
                "  DECOY_DEBUG=1  Show stack traces without --verbose (useful in container entrypoints)."
            ),
            see_also=("decoy --help",),
        ),
        "pipeline": Topic(
            name="pipeline",
            summary="The shape of a decoy pipeline YAML.",
            body=(
                "V2 PipelineConfig shape (current; `decoy validate` accepts these):\n\n"
                "  version            2 (integer, not '2.0').\n"
                "  global_settings    seed, default_locale.\n"
                "  sources            dict[name -> {type, format, path}].\n"
                "  tables             list of {name, columns: [{name, strategy, ...}]}\n"
                "                     for mask, or {name, row_count, generate_columns: [...]}\n"
                "                     for generate.\n"
                "  targets            dict[name -> {type, format, path}].\n"
                "  relationships      optional FK relationships across tables.\n"
                "  namespaces         optional namespace -> declared_by mapping.\n\n"
                "  key_label is NOT a YAML field -- PipelineConfig forbids unknown\n"
                "  top-level keys, so a top-level `key_label:` fails validation.\n"
                "  Pass it as `--key-label` on `decoy run` instead. See `decoy\n"
                "  explain keys`.\n\n"
                "Mode is inferred per-table from `columns` (mask) vs `generate_columns`\n"
                "(generate); a single pipeline can mix both kinds.\n\n"
                "A generate column is {name, type, ...options}; `type: reference` with\n"
                "`reference_table` and `reference_column` copies keys from another generate\n"
                "table, and the parent is built first. For a mask pair, `relationships:` lists\n"
                "parent and child columns that share a namespace.\n\n"
                "A relative path in the YAML is read from the folder that holds the YAML file, not\n"
                "the working directory. Generate types and options: `decoy explain generation`.\n\n"
                "Pick a template to start from: `decoy show template minimal`.\n\n"
                "Legacy V1 shape (REJECTED by `decoy validate`): `version: '1.0'`,\n"
                "`input:`, `output:`, `masking_rules:`. Old YAML on disk must be\n"
                "re-authored to the V2 shape above.\n\n"
                "Validate any pipeline before running it: `decoy validate pipeline.yaml`."
            ),
            see_also=("decoy validate --help", "decoy list templates"),
        ),
        "yaml": Topic(
            name="yaml",
            summary="How to author a Decoy YAML file without starting from scratch.",
            body=(
                "Start from a template, edit paths, validate, then run on a small fixture:\n\n"
                "  decoy list templates\n"
                "  decoy show template minimal --yaml > pipeline.yaml\n"
                "  decoy validate pipeline.yaml\n"
                "  decoy run pipeline.yaml\n\n"
                "Two kinds of table:\n"
                "  mask      sources + tables with columns + targets (V2 PipelineConfig shape).\n"
                "  generate  tables with generate_columns + targets.\n\n"
                "Common V2 column shape (generate):\n\n"
                "  - name: parent_id\n"
                "    type: reference\n"
                "    reference_table: parents\n"
                "    reference_column: id\n\n"
                "A relative path in the YAML (sources, targets, snapshot_file) is read from the\n"
                "folder that holds the YAML file, whatever the working directory. Every generate\n"
                "type and option: `decoy explain generation`.\n\n"
                "Common V2 column shape (mask):\n\n"
                "  - name: email\n"
                "    strategy: faker\n"
                "    provider: person_email\n\n"
                "Use `--key-label` with --master-key/DECOY_MASTER_KEY when you need portable\n"
                "deterministic synthetic generation across machines (generate_columns:). This is\n"
                "a CLI flag, not a YAML field -- PipelineConfig forbids unknown top-level keys.\n"
                "For portable keyed MASKING, set `global_settings.mask_secret_ref` instead --\n"
                "see `decoy explain keys`.\n"
                "Treat saved scan JSON, reference files, and real input/output files as\n"
                "sensitive artifacts."
            ),
            see_also=(
                "decoy explain pipeline",
                "decoy list templates",
                "decoy validate --help",
            ),
        ),
        "scan": Topic(
            name="scan",
            summary="Dataset analysis -- scan a CSV for PII before writing a mask.",
            body=(
                "`decoy scan` reads a dataset and produces a profile:\n"
                "  - Per-column type, cardinality, null fraction, top values.\n"
                "  - PII detector hits (regex + named-entity recognition).\n"
                "  - Sentinel-value flags (the 999s, 99/99/9999s, NA-like literals that pollute stats).\n"
                "  - Quasi-identifier groups (sets of columns that uniquely identify a row).\n"
                "  - A re-identification risk score, 0-100.\n\n"
                "Run it before writing a masking pipeline. The output JSON gives you the column-by-column\n"
                "PII signal the operator uses to pick a Disguise template + tune the mask."
            ),
            see_also=("decoy scan --help", "decoy list templates"),
        ),
        "keys": Topic(
            name="keys",
            summary="--master-key for generation; --mask-secret (required) for masking.",
            body=(
                "Use --master-key (with --key-label) for GENERATION: generate_columns tables.\n"
                "Use --mask-secret for MASKING: keyed strategies such as fpe, hash and date_shift.\n"
                "The two are separate secrets. Setting one has no effect on the other.\n\n"
                "MASKING MODEL: the mask key controls every value that is masked by its source value;\n"
                "  namespaces control which columns agree; random draws repeat on their own. `seed`\n"
                "  is optional (default 0) and drives only `by position` draws; `decoy run` names each.\n\n"
                "GENERATION -- `--master-key` and `--key-label`\n"
                "  By default the same seed gives the same output within one run. With a\n"
                "  master key and a label, the same pair gives the same bytes on any machine.\n"
                "  The key is 64 hex characters (32 bytes). Make one:\n"
                "    python -c 'import secrets; print(secrets.token_hex(32))'\n"
                "  Pass it as --master-key or in DECOY_MASTER_KEY. `--key-label` is a CLI flag,\n"
                "  not a YAML field: a top-level `key_label:` fails validation.\n\n"
                "MASKING -- `--mask-secret` or `global_settings.mask_secret_ref`\n"
                "  Give the ref on the command line or in the YAML, not both:\n"
                "    decoy run pipeline.yaml --mask-secret env:DECOY_MASK_SECRET\n"
                '    mask_secret_ref: "env:DECOY_MASK_SECRET"   # or "file:/path/to/secret"\n'
                "  The ref points at a secret of 32 bytes or more (hex or base64). The engine\n"
                "  reads it at run time and never logs it. --mask-secret has no env var.\n"
                "  A keyed strategy with no secret is rejected before any data is read\n"
                "  (keyed_strategy_requires_secret). There is no fallback to the public seed.\n"
                "  Make a throwaway secret for local use:\n"
                "    export DECOY_MASK_SECRET=$(openssl rand -hex 32)\n"
                "  For a lasting secret, write it to an owner-only file (umask 077) and pass\n"
                "  --mask-secret file:/path. `decoy unmask` and `decoy report vault` need the\n"
                "  same secret the mask run used."
            ),
            see_also=("decoy run --help",),
        ),
        "vault": Topic(
            name="vault",
            summary="Reversible masking -- write an encrypted token vault with `decoy run --vault`.",
            body=(
                "Most masking is one-way. To recover values later, set `vault: true` on a\n"
                "column. The commands here assume a pipeline with one table, the relative\n"
                "target masked.csv and global_settings.mask_secret_ref for the secret:\n\n"
                "  decoy run pipeline.yaml --vault vault.bin --out-dir output\n\n"
                "The vault is an encrypted map of the vaulted values. Recover them with:\n\n"
                "  decoy unmask pipeline.yaml output/masked.csv --vault vault.bin --same-run\n\n"
                "--same-run states that they belong together (marked not verified). Without it\n"
                "and --out-dir, Decoy checks the run folder. Unmask needs the SAME secret\n"
                "(--mask-secret or global_settings.mask_secret_ref) and config; with several\n"
                "tables add --table NAME, and -o names the file. Store the vault separately\n"
                "from the masked output and treat it as sensitive -- together they\n"
                "re-identify every vaulted value. FPE columns are reversible on their own and do not use\n"
                "the vault. Unmask an FPE column with the build that masked it: engine 0.28.24\n"
                "changes keyed masked output once; hash values stay the same.\n\n"
                "The file is `decoy-vault/v3`. Its header (format, key version, entry\n"
                "count) is bound into each segment: an edited, reordered or spliced vault is\n"
                "refused with exit 3, `vault_tampered`; unmask of a file in its run folder\n"
                "says `vault_origin_mismatch` first (exit 1). A wrong secret gives\n"
                "`vault_key_mismatch`. See what a vault holds, without any values, with:\n\n"
                "  decoy report vault vault.bin --config pipeline.yaml\n\n"
                "An older `decoy-vault/v2` file still opens, read-only, but its header is\n"
                "not authenticated; re-mask to get a v3 vault.\n\n"
                "This is not the token vault that `decoy tokenize` writes; that one is a\n"
                "plaintext SQLite file (see `decoy explain tokenize`)."
            ),
            see_also=(
                "decoy run --help",
                "decoy unmask --help",
                "decoy report vault --help",
                "decoy explain keys",
                "decoy explain tokenize",
            ),
        ),
        "tokenize": Topic(
            name="tokenize",
            summary="Reversible tokenization with a local vault -- `decoy tokenize` / `decoy detokenize`.",
            body=(
                "Tokenization replaces a column's values with deterministic surrogates\n"
                "(tokens) and keeps the mapping in a local vault so you can reverse it\n"
                "later. Unlike fpe (a keyed bijection the config alone reverses), a token\n"
                "carries no recoverable value on its own -- only the vault reverses it.\n\n"
                "Mark the columns in the YAML and give each an explicit namespace:\n\n"
                "  columns:\n"
                "    - name: email\n"
                "      strategy: tokenize\n"
                "      namespace: customers.email\n\n"
                "Then run the pair:\n\n"
                "  decoy tokenize pipeline.yaml --vault tokens.db\n"
                "  decoy detokenize pipeline.yaml tokenized.csv --vault tokens.db\n\n"
                "Tokens are deterministic: the same value under the same namespace always\n"
                "maps to the same token, and the vault is authoritative -- re-running\n"
                "against the same vault reuses stored tokens. The namespace keys the token,\n"
                "so the same value under two namespaces gets two distinct tokens (the\n"
                "namespaces cannot be linked through a shared token).\n\n"
                "A mask secret is REQUIRED: pass --mask-secret (env:NAME or file:/PATH to\n"
                "a >=32-byte secret) or set global_settings.mask_secret_ref in the YAML.\n"
                "tokenize fails closed without one -- a token keyed on the public pipeline\n"
                "seed is forgeable offline (anyone with the config could recompute it\n"
                "without the vault), which would break the guarantee above.\n\n"
                "This is a single-operator LOCAL tool: reversing is gated only by having\n"
                "the vault file, with no user/permission model. A missing vault, a file\n"
                "that is not a decoy token vault, or a token absent from the vault under\n"
                "the column's namespace fails closed -- detokenize writes nothing rather than\n"
                "emit a value it cannot vouch for. The vault is the one place the\n"
                "value-to-token mapping lives: store it separately from the output and\n"
                "treat it as sensitive.\n\n"
                "The token vault is a plaintext SQLite file created 0600; it is not the\n"
                "encrypted `run --vault` file. Anyone who can read it can reverse every\n"
                "token in it, so file permissions are its only protection."
            ),
            see_also=("decoy tokenize --help", "decoy detokenize --help", "decoy explain vault"),
        ),
        "chunked": Topic(
            name="chunked",
            summary="Stream large inputs through `decoy run --chunked` without loading them whole.",
            body=(
                "A plain run may keep an eligible source lazy, but it does not promise to.\n"
                "--chunked does: it streams the source chunk-by-chunk and refuses when the\n"
                "engine cannot, so use it for inputs too large to fit in memory:\n\n"
                "  decoy run pipeline.yaml --chunked --chunk-size 100000\n\n"
                "A chunked run keeps one Arrow type per column for the whole run and writes\n"
                "each passthrough column as the source holds it. Its rows and values match a\n"
                "plain run. A CSV target is byte-identical, except that an empty Parquet\n"
                "source leaves an existing CSV target untouched where a plain run writes a\n"
                "header. A Parquet target writes each chunk separately, so its file bytes can\n"
                "differ with --chunk-size.\n"
                "--chunked can run compiled kernels when the decoy-engine-native companion is\n"
                "installed, on the thread count --threads or the resource settings give. The Route line says `chunked (native)`,\n"
                "`chunked (python)` or `chunked (mixed)`; see decoy explain\nnative.\n\n"
                "Strategies that qualify are ones whose output does not depend on the rest of\n"
                "the column, for example hash, fpe, redact, truncate, text_redact, date_shift\n"
                "and bucketize. Deterministic faker columns qualify and need no pool_size.\n"
                "A categorical column qualifies when its categories are declared in config\n"
                "(not taken from a profile); the namespace defaults to mask.categorical when\n"
                "omitted. The labels must be all strings, all int64-range integers or\n"
                "all floats, and the weights must be ones the engine can build\n"
                "chunk-safe: very uneven weights such as [1, 1e-9, 1, 1] are refused. A\n"
                "`when` condition on such a column works only in the engine's supported\n"
                "form, and the columns its predicate reads must hold text or null in\n"
                "every chunk. Anything that needs\n"
                "the whole column (e.g. shuffle) is rejected with a usage error.\n\n"
                + _TYPED
                + "If the engine cannot stream a config, the run exits 1 and says why. --explain-plan\n"
                "with --chunked prints the plan and stops. Sources and targets use their declared\n"
                "format, each on its own: csv, parquet and fixed_width sources stream. Targets\n"
                "are csv or parquet: a fixed_width target, and a CSV target inside a zip or tar archive, are\n"
                "refused with --chunked."
            ),
            see_also=("decoy run --help", "decoy explain substrate"),
        ),
        "native": Topic(
            name="native",
            summary="A default run needs the native companion; --no-native is the Python opt-out for one table.",
            body=(
                "The run card's Route line names the route that ran and the backend that ran on\n"
                "it, as the engine reports them: `<route> (<backend>)`, for example\n"
                "`full_frame (native)`, `chunked (python)` or `sequential (mixed)`. A route\n"
                "that changed after planning adds `, planned <route>: <code>`. The backend\n"
                "is one of:\n\n"
                "  native   compiled kernels ran on the decoy-engine-native companion\n"
                "           (needs it installed and healthy).\n"
                "  arrow    Arrow columns ran in Python with no compiled kernel.\n"
                "           passthrough/redact/truncate have no compiled kernel.\n"
                "  python   the columns ran on Python code.\n"
                "  mixed    compiled or Arrow columns ran beside Python columns.\n\n"
                "A default run needs a healthy companion and refuses without one (see\n"
                "below). With one, eligible jobs use compiled kernels with no flag.\n\n"
                "  --native      Require that a compiled kernel actually ran. Refuses\n"
                "                up front on --chunked, a generate/mixed config, or an\n"
                "                absent/broken companion; refuses AFTER the run, before\n"
                "                any output is written, if the job finished without a\n"
                "                compiled kernel (e.g. an FK table,\n"
                "                or a table masked only with passthrough/redact/truncate:\n"
                "                those get the unified-slice speedup by default but can\n"
                "                never satisfy --native on their own).\n"
                "  --no-native   Run one table without links on the Python route (linked\n"
                "                tables may still use the add-on). For source installs\n"
                "                without the companion. Internal: not covered by the\n"
                "                stability promise.\n\n"
                "A default run refuses an absent or an unusable companion (a bad build, a\n"
                "mismatched ABI) before it reads rows. On a source install, rerun with\n"
                "--no-native to use Python. If a managed bundle fails its companion check,\n"
                "repair it with `decoy upgrade --force`. `--native` refuses the same\n"
                "states. A chunked table can fall back to Python if its kernel cannot load.\n"
                "The Route line says `chunked (python)` if no table ran a compiled\n"
                "kernel, or `chunked (mixed)` if another table did.\n\n"
                "The signed Decoy bundle includes the matching native companion. For a\n"
                'source install, follow "Optional native companion" in docs/install.md to\n'
                "build it from the engine tag pinned by the CLI. You can also run on Python\n"
                "with `decoy run CONFIG --no-native` (one table without links; linked tables may\n"
                "still use the add-on).\n"
                "`decoy info` and `decoy validate preflight` both report companion health\n"
                "without running anything; preflight also reports a config-shape\n"
                "possibility line, not a guarantee of the resolved route."
            ),
            see_also=("decoy run --help", "decoy info", "decoy validate preflight"),
        ),
        "substrate": Topic(
            name="substrate",
            summary="Masking runs on pandas or compiled kernels; polars was removed.",
            body=(
                "A plain run uses the engine's unified slice. It runs a compiled kernel\n"
                "only when the decoy-engine-native companion is healthy and the table's\n"
                "strategies have one; it can also run with no kernel, and otherwise falls\n"
                "back to pandas (see decoy explain native). A --chunked run is the\n"
                "strict stream of the same run, with the same rule. Being admitted is not running a\n"
                "kernel: the Route line reports what executed, `chunked (native)`,\n"
                "`(python)` or `(mixed)` for --chunked. --no-native runs one table without\n"
                "links on Python, in a plain and a --chunked run; linked tables may still\n"
                "use the add-on.\n"
                "There is nothing to select beyond that.\n\n"
                "The polars masking substrate was removed from the engine: it was\n"
                "value-equal to pandas and not faster for the per-value keyed-crypto\n"
                "masking workload. (Polars is still used elsewhere in Decoy for FK\n"
                "subsetting, its genuine strength; that is unaffected.)\n\n"
                "The former --substrate flag and DECOY_SUBSTRATE env var were removed\n"
                "with it; a run that still passes --substrate exits with a usage error.\n"
                "(See: decoy explain chunked for when to use --chunked.)"
            ),
            see_also=("decoy run --help", "decoy explain chunked"),
        ),
        "differential-privacy": Topic(
            name="differential-privacy",
            summary="Fit a DP release with `decoy fit --epsilon` (certified installs only).",
            body=(
                "DP fit is gated: it runs only on a certified platform and package set.\n"
                "On any other install `decoy fit --epsilon` exits 3 before reading a data\n"
                "row. Without --epsilon, `decoy fit` still works and withholds sensitive\n"
                "column values by default and floors the other columns at 10 rows; add\n"
                "--include-values to keep them.\n\n"
                "`decoy fit` captures a distribution snapshot that `type: statistical`\n"
                "generate columns sample from. --epsilon selects a second, disjoint mode\n"
                "that fits a dps-marginal/v3 release through the engine's OpenDP-backed\n"
                "fit_dp_snapshot instead of the exact snapshot:\n\n"
                "  decoy fit customers.csv --has-header --epsilon 1.0 --delta 1e-6 \\\n"
                "      --dp-number amount:0:500 --dp-text state --dp-flag is_active\n\n"
                "Every released column must be declared with a carrier: --dp-number\n"
                "COL:LO:HI for a numeric column plus its domain (declared, never read\n"
                "from the data), --dp-text COL for a categorical column, --dp-flag COL\n"
                "for a boolean column. A source column nobody declared is a usage error\n"
                "unless you pass --dp-allow-omit (then it is dropped from the release\n"
                "and the omission is printed). --delta is required alongside --epsilon\n"
                "(no default: it sets a real privacy parameter). --epsilon is\n"
                "incompatible with --joint and --parse-dates.\n\n"
                "The certified stack is a pinned lock the engine has been validated\n"
                "against. On an uncertified host the fit refuses (the code is\n"
                "dp_stack_uncertified or dp_platform_uncertified, shown with --verbose\n"
                "and in --json) rather than release under an unverified guarantee."
            ),
            see_also=("decoy fit --help", "decoy run --help"),
        ),
        "security": Topic(
            name="security",
            summary="What the CLI can expose and how to keep local artifacts safe.",
            body=(
                "The CLI reads and writes local files. It does not provide platform RBAC,\n"
                "audit rows, server logs, Reporting, runtime secrets, schedules, reviews,\n"
                "or evidence packages.\n\n"
                "Keep these artifacts private:\n"
                "  - Raw input files and masked/generated outputs.\n"
                "  - `decoy scan --output` files. They hold counts, rates, types and detector\n"
                "    ids, never cell values, but column names and rates still describe your data.\n"
                "  - Fit snapshots from `decoy fit`. A plain run withholds the values of sensitive\n"
                "    columns and keeps no text label or extreme held by fewer than 10 rows in\n"
                "    the others (true/false columns are kept as they are);\n"
                "    `--include-values` keeps every column's values.\n"
                "  - Master keys and key labels (generation) and mask_secret_ref secrets\n"
                "    (masking) -- see `decoy explain keys`.\n"
                "  - Reference files and categorical policy values.\n\n"
                "Prefer DECOY_MASTER_KEY over --master-key so the raw key is less likely to\n"
                "land in shell history. Do not commit scan JSON, real data, or keys.\n\n"
                "CLI JSON output is command status, not platform evidence, unless a future\n"
                "`--evidence-out` feature is explicitly implemented and tested."
            ),
            see_also=("decoy explain keys", "decoy explain yaml"),
        ),
        "exit-codes": Topic(
            name="exit-codes",
            summary="The process exit codes every `decoy` command returns.",
            body=(
                "`decoy` returns these exit codes. Scripts, Make recipes, and CI\n"
                "pipelines can switch on the integer value.\n\n"
                "  0   Success. The command did what it said. POSIX convention.\n"
                "  1   Input error. The caller's request was wrong: config did not\n"
                "      validate, a path did not exist, an incompatible flag\n"
                "      combination was passed, or a `unique` generate column that\n"
                "      the data cannot satisfy (`uniqueness_impossible`), or a generate\n"
                "      `formula` that raised on a row\n"
                "      (`generate_formula_evaluation_failed`; no output is written).\n"
                "      The fix is in the user's input. Also a prompt that got no input\n"
                "      (end of input at a prompt).\n"
                "  2   Usage. The command line is wrong: an unknown command or flag,\n"
                "      a missing argument, a bad flag value, flags that cannot go\n"
                "      together, or a bad `--master-key` or `--key-label` on\n"
                "      `decoy run`. Click rejects most of these before the command runs.\n"
                "  3   Runtime error. A command caught a run-time failure: the\n"
                "      engine raised an unexpected error, an output write failed,\n"
                "      a transient I/O problem happened. The fix is in the CLI or\n"
                "      engine, not the user's request. Also an internal error that\n"
                "      escaped a command (`error: internal error (<Type>)`; --verbose\n"
                "      prints the traceback, DECOY_DEBUG=1 re-raises it; a traceback\n"
                "      can hold row data). Also standard output that cannot be written\n"
                "      (the reader closed it, or the disk is full); a `decoy run` that\n"
                "      had published its files says the output files are complete.\n"
                "  4   Findings. The CLI ran cleanly but found data issues (e.g.\n"
                "      `decoy report integrity` flagged residual PII or FK\n"
                "      preservation failures), the post-scan gate withheld a\n"
                "      run's output (also a key check out of memory), or\n"
                "      `pre_scan: {on_findings: fail}` found a flagged column\n"
                "      that is not masked (no masked output is published).\n"
                "      `decoy report diff` exits 4 when the two runs differ.\n"
                "      The fix is in the data being checked, not in the CLI\n      invocation. For a key check out of memory, a larger\n"
                "      --max-memory can help when the message names it. Pattern\n      source: semgrep's exit-code split.\n"
                "  5   Capacity. `decoy run`, `decoy demo` or `decoy validate preflight` refused\n"
                "      the job because it needs more memory than the host (or\n"
                "      budget) has, either hit mid-run or predicted up front. The\n"
                "      engine decides which refusals count: the out-of-core-FK\n"
                "      fan-in and memory gate, a faker pool or reorder budget that\n"
                "      is too small, a pool over its cache budget, generated output\n"
                "      that cannot fit the machine's memory\n"
                "      (`generation_budget_exceeded`), a large job with no foreign\n"
                "      keys that would hold more memory than the host can give it\n"
                "      (`nonfk_full_frame_capacity_exceeded`), and a process or\n"
                "      worker that ran out of memory.\n"
                "      `--max-memory` does not move the no-FK ceiling: give the job\n"
                "      more memory or a smaller scope. A rejected budget setting, a disk or quota\n"
                "      limit and a routing refusal keep their usual exit. The fix is a\n"
                "      bigger host/cgroup ceiling or a smaller job. `decoy validate\n"
                "      preflight` v1 checks the out-of-core-FK route and the\n"
                "      generation budget; it does not cover the ingestion peak\n"
                "      `decoy run` pays before the engine gate runs. Generated\n"
                "      tables that cannot fit exit 5 at `decoy validate` and before\n"
                "      `decoy run` writes anything; a run that runs out of memory\n"
                "      exits 5 as well.\n"
                "  6   Partially delivered. `decoy run` wrote some tables and withheld\n"
                "      the rest. Reserved for best-effort delivery; no run exits 6 yet.\n"
                "  7   Warnings. The command ran clean except for advisory warnings, and\n"
                "      --fail-on-warning (the warning-blocking CI gate) was set.\n"
                "      Without --fail-on-warning the same run exits 0.\n"
                "  129 Stopped by SIGHUP (the terminal or SSH session closed).\n"
                "  130 Interrupted. Ctrl-C while a command runs or at a prompt\n"
                "      (128 plus SIGINT). 129 to 143 are not `decoy ci` codes.\n"
                "  143 Stopped by SIGTERM (container stop, CI cancel, `timeout`).\n\n"
                "A command that reports several outcomes (`decoy ci check` across\n"
                "checks, `decoy run --all` across pipelines) exits with the first\n"
                "of 5 > 3 > 2 > 1 > 6 > 4 > 7 > 0 that occurred; a child's 6 is kept.\n\n"
                "Integer values are stable across releases. The named constants\n"
                "(EXIT_OK / EXIT_INPUT / EXIT_USAGE / EXIT_RUNTIME / EXIT_FINDINGS /\n"
                "EXIT_CAPACITY / EXIT_PARTIAL / EXIT_WARNINGS) and the order `PRECEDENCE`\n"
                "live in `decoy.cli.exit_codes` for callers that import them in Python."
            ),
            see_also=("decoy --help", "decoy run --help", "decoy validate preflight --help"),
        ),
        "overlapping-runs": Topic(
            name="overlapping-runs",
            summary="Runs of one pipeline that overlap: which one is the latest.",
            body=(
                "Runs of one pipeline in one project can overlap. Each delivers to its own folder,\n"
                "`out/<name>/<run-id>/`. `LATEST` and the `current` link name the run with the\n"
                "latest id. A run id starts with the UTC time at which the run made its folder,\n"
                "so that is almost always the run that started last, whichever finishes first.\n\n"
                "The code `delivery_pointer_moved` as a warning (exit 0):\n\n"
                "  This run was delivered and its files are complete, but `LATEST` already named a\n"
                "  run with a later id. Read this run by the `output_dir` that `decoy run --json`\n"
                "  reports, not through `current`. `decoy tokenize` does not report its folder:\n"
                "  give each invocation that can overlap its own `--out-dir`. You also see this\n"
                "  when the clock of the machine moved back after an earlier run.\n\n"
                "The same code as an error (exit 3):\n\n"
                "  Something other than a Decoy run changed `LATEST`: text that is no run id\n"
                "  appeared after this run opened its delivery, or `LATEST` changed at the moment\n"
                "  this run replaced it. Nothing was delivered. Look at `out/<name>/LATEST`: it\n"
                "  must hold one run id. If it does not, delete it, then run the pipeline again.\n"
                "  Most edits of `LATEST` do not stop a run, so do not use one for that.\n\n"
                "Files that two runs share are not covered. With `--out-dir` or an absolute target\n"
                "a later delivery replaces the files, and one at the same moment can be refused.\n"
                "A `--vault` or `--evidence-out` file that another run writes at that moment is\n"
                "refused too. `decoy run --vault` needs a new path for each run.\n"
                "`decoy tokenize --vault` reuses its vault: keep the same path, and do not overlap\n"
                "those runs."
            ),
            see_also=("decoy explain exit-codes", "decoy run --help", "docs/project-layout.md"),
        ),
        "unique": Topic(
            name="unique",
            summary="Unique generated values: `unique`, `unique_together` and `pooled`.",
            body=(
                "A generate column draws each row on its own, so repeats are normal. Two options\n"
                "promise distinct values:\n\n"
                "  unique: true      On a generate column. Takes `sequence` (always distinct),\n"
                "                    `categorical`, `faker` and `reference`. Other types refuse it.\n"
                "                    A null never counts as a repeat.\n"
                "  unique_together   On a table: a list of column pairs, e.g. [[item_id, shelf_id]].\n"
                "                    Both columns are `reference`; each pair of parent keys occurs\n"
                "                    once. Use it for a junction table.\n\n"
                "Refusals:\n\n"
                "  `decoy validate` and `decoy run` refuse a domain that is plainly too small (a\n"
                "  `categorical` with fewer categories than rows, a pair whose parents hold fewer\n"
                "  pairs than the row count) with a `generate_unique_*` code, exit 1.\n"
                "  When the size is known only at run time (a parent with repeated or null keys, a\n"
                "  `faker` type that runs out of values), `decoy run` stops with\n"
                "  `uniqueness_impossible`, exit 1, before any output is written. The message names\n"
                "  the table and column, with the counts or the row where values ran out, never a\n"
                "  generated or source value.\n"
                "  A unique column that cannot fit in memory exits 5 (see `decoy explain exit-codes`).\n"
                "  Unique columns run whole-table, so very large unique runs hit memory sooner.\n\n"
                "pooled (`faker` columns only):\n\n"
                "  Draws come from a pool of about 10,000 values. It turns on by itself at 50,000\n"
                "  rows and up for the types that support it, so a pooled column repeats values.\n"
                "  `pooled: false` opts out. `pooled: true` changes nothing at those sizes, and is\n"
                "  refused together with `unique: true`; `unique: true` turns pooling off."
            ),
            see_also=("decoy explain exit-codes", "decoy schema", "decoy validate --help"),
        ),
        "completion": Topic(
            name="completion",
            summary="Tab completion -- install, troubleshoot.",
            body=(
                "Install once per shell:\n\n"
                "  decoy --install-completion\n\n"
                "Auto-detects the user's shell (bash, zsh, fish, pwsh). Restart the shell or source\n"
                "the rc file after install. Test with:\n\n"
                "  decoy run --mode <Tab>\n"
                "  decoy explain <Tab>\n"
                "  decoy show template <Tab>\n\n"
                "If completion stops working after a Decoy upgrade, re-run --install-completion to\n"
                "refresh the script. Custom completers cache lookups in-process; they're cheap."
            ),
            see_also=("decoy --help",),
        ),
        "extras": Topic(
            name="extras",
            summary="Optional install extras (cloud/ner/geo/mimesis/otel) and what each adds.",
            body=(
                "The signed bundle already includes every extra below, with the en_core_web_sm\n"
                "model. The install lines are for pip and source installs, where `decoy-cli`\n"
                "alone gives a masker + generator for local CSV/Parquet/DuckDB:\n\n"
                "  cloud   The S3 / GCS SDK dependencies (boto3, google-cloud-storage).\n"
                "          pip install decoy-cli[cloud]\n"
                "  ner     spaCy-based PII autodetect for text_mask / text_redact and the\n"
                "          ner detector. Installs spaCy and the pinned model wheel:\n"
                "          decoy models install ner   (offline: --from <wheel dir>)\n"
                "          `decoy models list` shows what can run here.\n"
                "  geo     H3 cells for geo_generalize with type: lat_lng.\n"
                "  mimesis Mimesis for five providers: person_name, person_first_name,\n"
                "          person_last_name, person_full_name and person_email.\n"
                "          person_phone and person_dob stay on Faker.\n"
                "  otel    OpenTelemetry trace export for decoy run --otel-endpoint.\n"
                "  all     cloud, ner, geo and mimesis. otel stays separate for pip installs.\n"
                "          Each installs with: pip install decoy-cli[<name>]\n\n"
                "You don't have to plan ahead: a pipeline that needs ner or geo without it installed\n"
                "fails closed with the install line. Without mimesis those five providers use Faker.\n\n"
                "decoy run does not read or write S3/GCS yet: cloud installs the SDK dependencies\n"
                "only. A config that points a source or target at S3/GCS fails closed with an error.\n\n"
                "For an isolated install that never collides with your other Python environments:\n\n"
                "  uv tool install decoy-cli\n"
                "  pipx install decoy-cli"
            ),
            see_also=("decoy run --help", "README.md"),
        ),
    }
