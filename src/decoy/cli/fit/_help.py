"""The `decoy fit` help epilog and the DP-unavailable refusal texts."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText


def _dp_refused_line() -> SafeText:
    """Built when used, so importing the CLI loads no engine."""
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "DP fit is not available on this install: it runs only on a certified platform and "
            "package set."
        ),
    )


def _dp_refused_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "run decoy fit without --epsilon, with a type flag for each column, for an exact "
            "snapshot (add --include-values to sample sensitive columns as categories; the "
            "file then holds real data). A DP release needs a certified install; see decoy "
            "explain differential-privacy."
        ),
    )


FIT_EPILOG = """\
Examples:

  decoy fit customers.csv --date signup_date \\
      --integer customer_id --text full_name --text email \\
      --text state --text tier --decimal amount=12,2 --text is_active
    Write customers.snapshot.json next to the source.

  decoy fit customers.csv --output snapshot.json --parse-dates signup_date \\
      --integer customer_id --text full_name --text email \\
      --text state --text tier --decimal amount=12,2 --text is_active
    Treat signup_date as a datetime column.

  decoy fit orders.csv --integer quantity --decimal total=12,2 \\
      --date placed=%d/%m/%Y --text zip
    Declare every column. A declared column is read as text and cast by
    its type, never guessed from its cells. A cell that does not fit
    stops the fit and writes no snapshot.

  decoy fit customers.csv --joint state,tier --date signup_date \\
      --integer customer_id --text full_name --text email \\
      --text state --text tier --decimal amount=12,2 --text is_active
    Capture the (state, tier) contingency table so a statistical column
    can use `condition_on`.

  decoy fit customers.csv --joint state,tier --joint-max-cells 100 --date signup_date \\
      --integer customer_id --text full_name --text email \\
      --text state --text tier --decimal amount=12,2 --text is_active
    Keep up to 100 (state, tier) combinations instead of 25. When the
    cap drops combinations, fit warns on stderr and in --json. Without
    --include-values a raised cap needs both columns to be plain
    categories.

  decoy fit visits.csv --parse-dates end --include-values --preserve-date end=9999-12-31 \\
      --text patient_id
    Count the placeholder date 9999-12-31 exactly and keep it out of the
    range of end. Give the generate column `preserve_values: ["9999-12-31"]`.
    `--date end` works here in place of `--parse-dates end`.

  decoy fit customers.csv --rows 100000 --date signup_date \\
      --integer customer_id --text full_name --text email \\
      --text state --text tier --decimal amount=12,2 --text is_active
    Fit on a seeded random sample of 100,000 rows spread across the whole
    file (never the first 100,000). Without --rows the limit is the
    `fit.max_rows` setting in settings.json, default 1,000,000. A file at
    or under the limit uses every row. The summary and --json say how many
    rows were used out of how many.

  decoy fit visits.csv --fanout patient_id \\
      --text patient_id --date end
    Record how many visits each patient_id has (counts only). A reference
    column with `distribution: fitted` and this snapshot then gives each
    generated patient a visit count drawn from that shape. Not supported
    with --epsilon.

  decoy fit customers.csv --epsilon 1.0 --delta 1e-6 \\
      --dp-number amount:0:500 --dp-text state --dp-flag is_active \\
      --dp-allow-omit
    Differentially private release (dps-marginal/v3), certified installs
    only (see decoy explain differential-privacy): every declared
    column is released under one (epsilon, delta) budget through OpenDP.
    Every column MUST be declared with a carrier (--dp-number for a
    numeric column plus its data-independent domain, --dp-text for a
    categorical column, --dp-flag for a boolean column); an undeclared
    source column is a usage error unless --dp-allow-omit is passed.
    --epsilon requires --delta and is incompatible with --joint and
    --parse-dates. A DP fit never samples: it uses every row, ignores the
    `fit.max_rows` setting, and refuses --rows.

See also: decoy run, decoy validate, decoy explain differential-privacy.
"""
