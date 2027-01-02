"""Help text of `decoy scan`, kept apart so `scan.py` stays under its size ceiling."""

SCAN_EPILOG = """\
Options of `decoy scan SOURCES...` (the default command; the subcommands below
have their own):

  --has-header / --no-header   Does row 1 of a CSV hold the column names? Required for every CSV.
  --column-names TEXT          Names for one headerless CSV (needs --no-header).
  --rows INTEGER               Scan the first N rows; 0 scans every row. Default: 10000.
  --strategy [head|random]     Sampling strategy when --rows bounds the scan.
  --format TEXT                Input format: delimited, parquet or fixed-width.
  --layout PATH                Column layout (YAML or JSON) for fixed-width input.
  --detectors TEXT             Which detectors to run.
  --ner-model TEXT             NER model for the name detector.
  --save                       Keep the scan as a record in the project library.
  --library DIR                Library folder for --save and --output-detail.
  --output-detail              Write per-table detail (holds values) to library scratch.
  --show-fields                Show per-field detail.
  -o, --output PATH            Save the value-free scan JSON; - writes to stdout.
  --json                       Emit a JSON result on stdout.
  -q, --quiet / -v, --verbose  Less or more output.

Examples:

  decoy scan data.csv --has-header
    Profile a CSV: row/field counts, PII candidates (as suggestions), reid risk.
    A CSV always needs --has-header or --no-header: scan never guesses.
    Reads the first 10 000 rows by default and labels the counts a sample, with
    no key candidates (--rows 0 reads every row and gives whole-file numbers).

  decoy scan customers.csv orders.csv --has-header
    Scan several files in one run: one table each, named from the file stem.

  decoy scan raw.csv --no-header --column-names id,name,email
    A headerless CSV: row 1 is data, the names come from you.

  decoy scan data.csv --has-header --show-fields
    Per-field detail: dtype, null_rate, distinct_count, PII candidate flag.

  decoy scan data.csv --has-header --rows 50000 --strategy random
    Sample 50K random rows instead of the first 10 000.

  decoy scan data.csv --has-header --output scan.json
    Save the value-free scan to scan.json, then: decoy scan fields scan.json

  decoy scan raw.csv --no-header --column-names id,name,email --save
    Keep the scan in the library. A saved scan never takes field names from a row
    of the file, so a CSV needs declared names; Parquet and fixed-width are fine.
    Compare the last two saved scans with: decoy scan diff --latest

  decoy scan data.csv --has-header --output -
    Stream the scan JSON to stdout for downstream tooling.

  decoy scan records.fwf --layout layout.yaml
    Scan a fixed-width file using an explicit column layout.
    Layout YAML: columns: [{name: id, start: 0, width: 5}, ...]
    `start` counts from 0 and `width` counts characters of the decoded UTF-8 line, not bytes.
    `exact_record_width` is optional. Left out, a character that is not a space outside the
    columns is refused, and so is a file whose lines have one length in bytes but not in
    characters. `true` also requires every line that is not empty to be as wide as the layout. `false` turns
    those two checks off; it still slices by characters, skips an empty line, and refuses any other line that is shorter than the layout.

HONESTY: PII candidates are SUGGESTIONS based on pattern matching. They
are NOT authoritative classifications. You review each flagged field and decide
what masking to apply. Decoy never auto-classifies PII.

No raw cell values appear in the inline output or in --output. Field stats
include dtype, null_rate, distinct_count only.

See also: decoy scan fields, decoy scan show, decoy scan diff,
  decoy explain scan, decoy validate.
"""


FIELDS_EPILOG = """\
Examples:

  decoy scan fields scan.json
    List every field with PII score, bucket, quasi-identifier flag.

  decoy scan fields scan.json --pii high --quasi
    Only fields that are high PII *and* part of a quasi-identifier group.

  decoy scan fields scan.json --json | jq '.fields[].name'
    Pipe just the matching field names somewhere else.

See also: decoy scan, decoy scan show.
"""


SHOW_EPILOG = """\
Examples:

  decoy scan show scan.json ssn
    Per-field detail card -- type, PII score, detectors, QI. No cell values.

  decoy scan show scan.json email --json
    Same data as a structured JSON envelope.

  decoy scan data.csv --has-header --output - | decoy scan show - ssn
    Pipe a fresh scan straight in.

See also: decoy scan, decoy scan fields.
"""


DIFF_EPILOG = """\
Examples:

  decoy scan diff baseline.json new.json
    Print field-, PII-, QI-, and risk-level differences between two scans.

  decoy scan diff baseline.json new.json --strict
    Same, but exit 4 on drift (PII bucket bumped up, new high-PII field, or
    new quasi-identifier group). Wire this into CI.

  decoy scan diff --latest
    Compare the two newest saved scans (see decoy scan --save). OLD and NEW can
    also be record ids or refs such as scan-set/latest~1.

  decoy scan diff baseline.json new.json --json | jq '.drift'
    Boolean drift flag for scripting.

See also: decoy scan, decoy scan fields.
"""

# `Next:` lines are fixed words: a file, field or table of the user is never repeated in one.
NEXT_SHOW = (
    "for one field, decoy scan show with this scan file and the field name (and the same --table)"
)
NEXT_FIELDS = "decoy scan fields with this scan file (and the same --table) lists the others"
NEXT_CHANGED = (
    "for a changed field, decoy scan show with the newer scan file and the field name "
    "(add --table NAME when the scan holds several tables)"
)
