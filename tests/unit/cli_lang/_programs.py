"""Programs the `fmt` and `convert` command tests share. Each value is a made-up marker."""

from __future__ import annotations

from pathlib import Path

MARKER = "zzmarkervalue"

# Messy on purpose: `let` after the table, comments in each place the formatter moves.
MESSY = f"""# Nightly export
decoy 1
pipeline nightly {{   # the one pipeline
  seed 42  # fixed

  mask customers from csv("{MARKER}.csv", header: true) to csv("out/c.csv") {{  # main table
    customer_id : hash in ids   # the key
    # contact details
    email : faker(person_email)
    keep tier
  }}
  let h = hash in ids
  # end of pipeline
}}
"""

MARKED = MESSY.replace("email : faker(person_email)", "email : faker(person_email) ?")

# Two marks, no other problem.
TWO_MARKS = MESSY.replace("email : faker(person_email)", "email : faker(person_email) ?").replace(
    "keep tier", "tier : redact ?"
)

# Parses, but `redcat` is not a strategy.
BAD_STRATEGY = MESSY.replace("hash in ids   # the key", "redcat")

# A syntax error with the marker where the parser stops.
BROKEN = f'decoy 1\npipeline {{\n  mask t from csv("{MARKER}") {{\n'

# Lowers cleanly, but the engine's schema has no such setting.
SCHEMA_BAD = MESSY.replace("seed 42", "seed 42\n  settings { no_such_setting: 1 }")

YAML_OK = f"""version: 2
global_settings: {{seed: 7}}
sources:
  people: {{type: file, path: "{MARKER}.csv", format: csv, has_header: true}}
targets:
  people: {{type: file, path: out.csv, format: csv}}
tables:
  - name: people
    columns:
      - {{name: id, strategy: passthrough}}
      - {{name: ssn, strategy: redact}}
"""


def bundled_decoy_twins() -> dict[str, Path]:
    """Each bundled template's `.decoy` twin by name: next to the templates once they move there,
    else with the language tests."""
    here = Path(__file__).resolve()
    for root in (
        here.parents[3] / "src" / "decoy" / "templates",
        here.parents[1] / "lang" / "twins",
    ):
        found = {p.stem: p for p in sorted(root.glob("*.decoy"))}
        if found:
            return found
    raise AssertionError("no .decoy twins found")
