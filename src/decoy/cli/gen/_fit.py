"""The exact-mode fit behind `decoy fit` and `decoy init <csv> --preset generate`.

The steps (sample the CSV, or all of it when it is under the row limit; scan for code columns;
build the `distribution-snapshot/v2` document) are shared. The two typed parses are not: `fit`
reads every column as its declaration says, and the setup read of `init`, in `_scaffold.py`,
types columns from their cells.
`read_fit_csv` is the one `pandas.read_csv` call of the fit path; the DP mode in `cli/fit/`
reads through it too.
"""

from __future__ import annotations

import contextlib
import csv
import io
import os
import re
import warnings
from collections.abc import Iterable, Iterator, Mapping, MutableMapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from decoy._row_sample import sample_positions
from decoy._safe_messages import (
    FallbackText,
    SafeMessageError,
    failure_text,
    path_text,
    token_text,
)
from decoy._safe_slots import count_slot
from decoy.cli.gen._declared import (
    DeclaredColumn,
    apply_declared,
    column_text,
    declared_failure_text,
    header_name,
)

if TYPE_CHECKING:
    import pandas as pd
    from decoy_engine.safe_output import SafeText

    from decoy.ui.output import ErrorContext

# Fixed so the same file always gives the same sample. Part of the documented behavior: change
# it and every sampled fit changes.
FIT_SAMPLE_SEED = 42
_COUNT_CHUNK = 100_000
_CODE_SCAN_CHUNK = 50_000


def parse_joint_pairs(specs: Iterable[str]) -> list[tuple[str, str]] | None:
    """`--joint colA,colB` operands as column pairs, or None when any operand is malformed.

    The one parser of the flag, shared by `fit` and `report fidelity`. A malformed operand is
    never echoed: a caller shows a fixed message, because the operand can hold a value."""
    pairs: list[tuple[str, str]] = []
    for spec in specs:
        parts = [p.strip() for p in spec.split(",") if p.strip()]
        if len(parts) != 2:
            return None
        pairs.append((parts[0], parts[1]))
    return pairs


class FitSourceError(SafeMessageError):
    """The source cannot be fitted. `message` is typed text that names files and columns, never
    a cell value; `str(exc)` reads as the same text."""

    def __init__(
        self,
        message: SafeText,
        code: str | None = None,
        *,
        hint: SafeText | None = None,
        context: ErrorContext | None = None,
    ) -> None:
        super().__init__(message, site="fit.source_error")
        self.code = code
        self.hint = hint
        self.context = context

    @property
    def message(self) -> SafeText | FallbackText:
        """The typed text (the name callers of this class read)."""
        return self.shown


def _numeric_bins_text(top: int) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "--numeric-bins must be a whole number from 2 to {top}.",
            counts={"top": count_slot(top)},
        ),
    )


def unreadable_text(source: object) -> SafeText:
    """The refusal for a CSV that cannot be parsed. `source` is the path the user typed on the
    command line (an operand, not data); nothing from the file or from the parser's error is
    added, because a pandas parse error can quote a cell.

    A path the path rule refuses (a bracket, a URL with credentials) gives the fixed line with
    no path, under strict checks too: the refusal is the rule working, not a producer bug."""
    from decoy_engine.safe_output import SafeText

    shown = path_text(cast("str | os.PathLike[str]", source))
    if shown is None:
        return cast("SafeText", SafeText.const("could not read the source file as a CSV."))
    return cast(
        "SafeText",
        SafeText.literal_template("could not read {path} as a CSV.", texts={"path": shown}),
    )


def csv_changed_text() -> SafeText:
    """The refusal for a CSV that changed between two reads."""
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const("the CSV changed while it was being read; run the command again."),
    )


def _missing_columns_text(flag: str) -> SafeText:
    """`<flag> column(s) not in the CSV.` The flag is one of this file's two literals. The
    rejected names came from the command line and are not echoed."""
    from decoy_engine.safe_output import SafeText

    if flag == "--fanout":
        return cast("SafeText", SafeText.const("--fanout column(s) not in the CSV."))
    return cast("SafeText", SafeText.const("--parse-dates column(s) not in the CSV."))


def _preserve_date_text() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "--preserve-date was refused: each column must be a date column of the CSV "
            "(name it in --parse-dates or --date) and each date must be a calendar date, "
            "YYYY-MM-DD."
        ),
    )


def _declared_missing_error(
    declared: Sequence[DeclaredColumn], columns: Iterable[str]
) -> FitSourceError | None:
    """The refusal for declared columns the CSV lacks, naming the first by flag and position."""
    from decoy_engine.safe_output import SafeText

    from decoy.ui.output import error_context

    present = set(columns)
    missing = [d for d in declared if d.column not in present]
    if not missing:
        return None
    first = missing[0]
    text = SafeText.literal_template(
        "{flag} column {position} is not in the CSV.",
        texts={"flag": token_text(first.flag)},
        counts={"position": count_slot(first.position)},
    )
    return FitSourceError(
        cast("SafeText", text),
        "fit_declared_column_missing",
        context=error_context(
            flag=token_text(first.flag), position=first.position, missing_count=len(missing)
        ),
    )


def _declared_cell_error(
    declared: Sequence[DeclaredColumn],
    df: MutableMapping[str, Any],
    kept: Sequence[int] | None,
    header: Sequence[str],
) -> FitSourceError | None:
    """Cast the declared columns of `df`; the refusal for a cell that does not fit, else None.

    `kept` holds the file positions of the sampled records (None for a whole file)."""
    from decoy_engine.safe_output import SafeText

    from decoy.ui.output import error_context

    failure = apply_declared(df, declared)
    if failure is None:
        return None
    first_row = failure.first_row if kept is None else int(kept[failure.first_row - 1]) + 1
    shown = header_name(header, failure.column)
    return FitSourceError(
        declared_failure_text(failure, shown),
        "fit_declared_cell_invalid",
        hint=cast("SafeText", SafeText.const("fix the cells, or declare the column with --text.")),
        context=error_context(
            flag=token_text(failure.flag),
            position=failure.position,
            column=shown,
            invalid_cells=failure.invalid_cells,
            first_row=first_row,
            reason=token_text(failure.reason),
        ),
    )


def _header_error(
    header: Sequence[str], declared: Sequence[DeclaredColumn], parse_dates: Sequence[str]
) -> FitSourceError | None:
    """The refusal for a header the declarations do not cover, else None.

    Every column is declared by exactly one flag, so no column type comes from a cell. Counts
    only: the header of a file with no header row is its first record, which is data.
    """
    from decoy_engine.safe_output import SafeText

    from decoy.ui.output import error_context

    filled = [name for name in header if name.strip()]
    # A name nobody can type, and every repeat of one: neither can be declared by name.
    invalid = len(header) - len(set(filled))
    if invalid:
        return FitSourceError(
            cast(
                "SafeText",
                SafeText.literal_template(
                    "the CSV header has {count} empty or repeated column name(s).",
                    counts={"count": count_slot(invalid)},
                ),
            ),
            "fit_header_invalid",
            hint=cast(
                "SafeText", SafeText.const("give every column its own name in the header row.")
            ),
            context=error_context(invalid_names=invalid, column_count=len(header)),
        )
    missing_declared = _declared_missing_error(declared, header)
    if missing_declared is not None:
        return missing_declared
    if not set(parse_dates) <= set(header):
        return FitSourceError(
            _missing_columns_text("--parse-dates"), "fit_parse_dates_column_missing"
        )
    named = {d.column for d in declared} | set(parse_dates)
    undeclared = sum(1 for name in header if name not in named)
    if not undeclared:
        return None
    return FitSourceError(
        cast(
            "SafeText",
            SafeText.literal_template(
                "{count} source column(s) not declared.",
                counts={"count": count_slot(undeclared)},
            ),
        ),
        "fit_columns_undeclared",
        hint=cast(
            "SafeText",
            SafeText.const(
                "declare each with --integer, --decimal, --date or --text; name a "
                "date-and-time column in --parse-dates."
            ),
        ),
        context=error_context(undeclared_count=undeclared, column_count=len(header)),
    )


def _not_dates_error(
    parse_dates: Sequence[str], snapshot: Mapping[str, Any], header: Sequence[str]
) -> FitSourceError | None:
    """The refusal for a `--parse-dates` column the date parse left as something else.

    The kind is the engine's own verdict, so no date test is added here: `empty` is a column
    with no filled cell.
    """
    from decoy_engine.safe_output import SafeText

    from decoy.ui.output import error_context

    for position, name in enumerate(parse_dates, start=1):
        if snapshot["columns"][name]["kind"] not in ("datetime", "empty"):
            shown = header_name(header, name)
            return FitSourceError(
                cast(
                    "SafeText",
                    SafeText.literal_template(
                        "--parse-dates column {position} ({column}) was not read as dates.",
                        texts={"column": column_text(shown)},
                        counts={"position": count_slot(position)},
                    ),
                ),
                "fit_parse_dates_not_dates",
                hint=cast(
                    "SafeText",
                    SafeText.const(
                        "declare calendar dates with --date COLUMN[=FORMAT], or the column "
                        "with --text."
                    ),
                ),
                context=error_context(
                    flag=token_text("--parse-dates"), position=position, column=shown
                ),
            )
    return None


@dataclass(frozen=True)
class ExactFit:
    snapshot: dict[str, Any]
    rows_used: int
    rows_total: int


def read_fit_csv(
    source: Any, *, dtype: type[str] | Mapping[str, type[str]] | None, **kwargs: Any
) -> Any:
    """The one CSV read of the fit path: a caller-named file with its own parse flags.

    `dtype` has no default, so every caller states how its columns are typed."""
    import pandas as pd

    return pd.read_csv(source, dtype=dtype, **kwargs)


@contextlib.contextmanager
def strict_csv() -> Iterator[None]:
    """Turn pandas' ParserWarning into an error for the reads inside, and mute the rest.

    With `index_col=False`, pandas drops the extra fields of an over-wide first record and only
    warns; as an error the read fails and fit refuses the file instead of fitting cut rows. The
    date parser's FutureWarning and UserWarning quote the whole cell (an unknown time zone, for
    one), so they are dropped here, at the one read choke point, and never reach stderr.
    """
    import pandas as pd

    with warnings.catch_warnings():
        # The later filter wins, so the error rule below stays ahead of these two.
        warnings.simplefilter("ignore", FutureWarning)
        warnings.simplefilter("ignore", UserWarning)
        warnings.simplefilter("error", pd.errors.ParserWarning)
        yield


def _zero_padded_code_columns(
    chunks: Iterable[pd.DataFrame], parse_dates: Sequence[str]
) -> list[str]:
    """Columns to keep as text: every non-blank cell is digits and one has a leading zero.

    A ZIP or an account number such as `00501` is a code, not a quantity. Read as a number it
    loses the zero, and the generated values come out short. The digit and leading-zero checks
    are the engine's, the same ones `decoy scan` uses. A column named in `parse_dates` is left to
    the date parse. `chunks` is the file read with every column as text, so the type guess cannot
    drop a zero before it is checked. Only two flags per column outlive a chunk, so the text of
    the whole file is never held at once.
    """
    from decoy_engine.profiling import ascii_digits_mask, leading_zero_mask

    skip = set(parse_dates)
    seen: dict[str, bool] = {}  # column -> a non-blank cell was seen
    all_digits: dict[str, bool] = {}
    any_zero: dict[str, bool] = {}
    order: list[str] = []
    for chunk in chunks:
        for column in chunk.columns:
            if column in skip:
                continue
            if column not in seen:
                order.append(column)
                seen[column], all_digits[column], any_zero[column] = False, True, False
            filled = chunk[column].dropna()
            if filled.empty:
                continue
            seen[column] = True
            all_digits[column] = all_digits[column] and bool(ascii_digits_mask(filled).all())
            any_zero[column] = any_zero[column] or bool(leading_zero_mask(filled).any())
    return [c for c in order if seen[c] and all_digits[c] and any_zero[c]]


_ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def _calendar_days(cells: list[Any]) -> list[date | None] | None:
    """Each cell as a `datetime.date` (a missing cell as None), or None if one is not `YYYY-MM-DD`."""
    days: list[date | None] = []
    for cell in cells:
        if isinstance(cell, float) and cell != cell:  # NaN: a missing cell
            days.append(None)
            continue
        if not isinstance(cell, str):
            return None
        if _ISO_DAY.fullmatch(cell) is None:
            return None
        try:
            days.append(date.fromisoformat(cell))
        except ValueError:
            return None
    return days


def _read_far_dates_as_calendar(df: pd.DataFrame, columns: Iterable[str]) -> None:
    """Hold a declared date column as `datetime.date` cells when pandas could not parse it.

    pandas keeps a column as text when one date, such as 9999-12-31, is past its range, so the
    engine would not see a date column. The engine reads `datetime.date` cells by calendar day.
    A column pandas parsed, or one with any cell that is not `YYYY-MM-DD`, is left as it is.
    """
    import pandas as pd

    for name in columns:
        if name not in df.columns or df[name].dtype != object:
            continue
        days = _calendar_days(df[name].tolist())
        if days is not None:
            df[name] = pd.Series(days, index=df.index, dtype=object)


@dataclass(frozen=True)
class _Sample:
    target: Path | io.StringIO  # the path, or the sampled records as CSV text
    kept: Any  # the file positions of the sampled records, None for a whole file
    rows_total: int  # 0 for a whole file


def _unreadable(source: object) -> FitSourceError:
    # No str(exc): a pandas parse error can quote a source cell.
    return FitSourceError(unreadable_text(source))


def _read_header(source: Path) -> list[str]:
    """The names in the first record, as written: the one the full read takes them from."""
    header: list[str] | None = None
    with contextlib.suppress(Exception), strict_csv():
        first = read_fit_csv(source, header=None, nrows=1, dtype=str, na_filter=False)
        header = first.iloc[0].tolist()
    if header is None:
        raise _unreadable(source)
    return header


def _sample_source(source: Path, row_limit: int) -> _Sample:
    """Count the records of `source` and, over `row_limit`, pick the sampled ones."""
    import numpy as np

    # Every read uses `index_col=False`: with pandas' default, a record wider than the header
    # silently turns the first column into the index and shifts every value one column left.
    # With False, pandas raises on a wide record or, for the first one, drops the extra fields
    # with a ParserWarning; `strict_csv` makes that warning an error, so an over-wide record is
    # always refused instead of fitted.
    # A file over the limit is sampled by record position BEFORE pandas infers types, so a row
    # outside the sample cannot change a column's kind and the file is never fully loaded.
    # Both passes below read the file through pandas' own record rule (blank lines skipped,
    # quoted newlines inside one record), so a position means the same record in each. The
    # sampled records are then parsed by the one read below, exactly as if they were the file.
    rows_total = 0
    kept: Any = None
    seen = 0
    kept_rows: list[list[Any]] = []
    sample_header: list[Any] = []
    read_failed = False
    for phase in ("count", "select"):
        if phase == "select":
            if rows_total <= row_limit:
                break
            kept = sample_positions(rows_total, row_limit, FIT_SAMPLE_SEED, keep_order=True)
            seen = 0
        try:
            with strict_csv():
                for chunk in read_fit_csv(
                    source,
                    chunksize=_COUNT_CHUNK,
                    dtype=str,
                    index_col=False,
                    usecols=[0] if phase == "count" else None,
                    # Literal text, so the parse below sees what the file holds.
                    na_filter=phase == "count",
                ):
                    if kept is None:
                        rows_total += len(chunk)
                        continue
                    lo, hi = np.searchsorted(kept, [seen, seen + len(chunk)])
                    sample_header = list(chunk.columns)
                    picked = chunk.iloc[kept[lo:hi] - seen]
                    kept_rows.extend(picked.fillna("").to_numpy().tolist())
                    seen += len(chunk)
        except Exception:
            read_failed = True
        if read_failed:
            raise _unreadable(source)
    read_target: Any = source
    if kept is not None:
        if seen != rows_total:
            raise FitSourceError(csv_changed_text(), "fit_source_changed")
        # The sampled records as CSV text, parsed below exactly as if they were the file.
        sample_text = io.StringIO()
        sample_writer = csv.writer(sample_text, lineterminator="\n")
        sample_writer.writerow(sample_header)
        sample_writer.writerows(kept_rows)
        sample_text.seek(0)
        read_target = sample_text
    return _Sample(read_target, kept, rows_total)


def _scan_code_columns(read_target: Path | io.StringIO, skip: Sequence[str]) -> list[str]:
    """The zero-padded code columns outside `skip`; `read_target` is left at its start.

    Runs inside the caller's `strict_csv()`."""
    # Default missing-value rules, as the final parse applies them: `NA` and blank are
    # missing. This text read is the only extra read, in chunks so the whole
    # file's text is never held; the typed parse needs the code columns known first.
    with read_fit_csv(
        read_target, dtype=str, index_col=False, chunksize=_CODE_SCAN_CHUNK
    ) as code_chunks:
        codes = _zero_padded_code_columns(code_chunks, skip)
    if isinstance(read_target, io.StringIO):
        read_target.seek(0)
    return codes


def _snapshot_frame(
    df: pd.DataFrame,
    *,
    source_label: str,
    rows_total: int,
    padded_code_columns: list[str],
    include_values: bool = False,
    joint_pairs: Sequence[tuple[str, str]] | None = None,
    contingency_top_k: int | None = None,
    fanout_columns: Sequence[str] = (),
    preserve_values_by_column: Mapping[str, Sequence[str]] | None = None,
    numeric_bins: int | None = None,
) -> ExactFit:
    """The snapshot of the frame read, with the engine's caller-fixable refusals mapped."""
    from decoy_engine import distribution_snapshot_document
    from decoy_engine.quality.snapshot import DEFAULT_CONTINGENCY_TOP_K, DistributionSnapshotError
    from decoy_engine.reasons.quality import (
        CONTINGENCY_TOP_K_INVALID,
        CONTINGENCY_TOP_K_KIND_UNSUPPORTED,
        FANOUT_COLUMN_UNKNOWN,
    )

    # Detection and the snapshot see exactly the rows read above.
    # No profile_row_cap: it profiles head rows only, and a sensitive column can start late.
    bins_kwargs = {} if numeric_bins is None else {"numeric_bins": numeric_bins}
    preserve_refused = False
    try:
        snapshot = distribution_snapshot_document(
            df,
            source_label=source_label,
            include_values=include_values,
            joint_columns=list(joint_pairs) if joint_pairs else None,
            contingency_top_k=contingency_top_k or DEFAULT_CONTINGENCY_TOP_K,
            fanout_columns=list(fanout_columns),
            padded_code_columns=padded_code_columns,
            preserve_values_by_column=preserve_values_by_column,
            **bins_kwargs,
        )
    except (ValueError, TypeError):
        # Only the declaration can raise these here; the engine text is fixed, and the CLI's own
        # text names no column or date.
        if not preserve_values_by_column:
            raise
        preserve_refused = True
    except DistributionSnapshotError as exc:
        if exc.code == FANOUT_COLUMN_UNKNOWN:
            raise FitSourceError(_missing_columns_text("--fanout"), exc.code) from None
        # Only the cap refusals are the caller's to fix; anything else is a real failure.
        if exc.code not in (CONTINGENCY_TOP_K_INVALID, CONTINGENCY_TOP_K_KIND_UNSUPPORTED):
            raise
        raise FitSourceError(failure_text(exc), exc.code) from None
    if preserve_refused:  # raised outside the except block: no exception context
        raise FitSourceError(_preserve_date_text(), "fit_preserve_date_invalid")
    return ExactFit(snapshot, rows_used=len(df), rows_total=rows_total or len(df))


def fit_exact_snapshot(
    source: Path,
    *,
    row_limit: int,
    parse_dates: Sequence[str] = (),
    joint_pairs: Sequence[tuple[str, str]] | None = None,
    include_values: bool = False,
    contingency_top_k: int | None = None,
    fanout_columns: Sequence[str] = (),
    numeric_bins: int | None = None,
    preserve_values_by_column: Mapping[str, Sequence[str]] | None = None,
    declared: Sequence[DeclaredColumn] = (),
) -> ExactFit:
    """Fit the exact (non-DP) snapshot of `source`. Raises `FitSourceError`.

    Every column of the header must be named in `declared` or `parse_dates`; no column is typed
    from its cells, and the header is checked before a data row is read.

    `numeric_bins` sets the finest bin width a plain fit may use (the range divided by N), so a
    fit can write fewer bins; `None` keeps the engine default. `preserve_values_by_column` (column
    to ISO dates) records the exact count of each declared date; it needs `include_values`.
    A column in `declared` is read as text and cast by its declared type.
    """
    if numeric_bins is not None:
        from decoy_engine.quality import MAX_NUMERIC_BINS, check_numeric_bins
        from decoy_engine.quality.snapshot import DistributionSnapshotError

        # The ceiling is the engine's; the floor of 2 is the DP fit's, kept on the plain fit.
        try:
            if numeric_bins < 2:
                raise ValueError
            check_numeric_bins(numeric_bins)
        except (ValueError, DistributionSnapshotError):
            bad_bins = FitSourceError(
                _numeric_bins_text(MAX_NUMERIC_BINS), "fit_numeric_bins_invalid"
            )
        else:
            bad_bins = None
        if bad_bins is not None:  # raised outside the except block: no exception context
            raise bad_bins
    header = _read_header(source)
    header_error = _header_error(header, declared, parse_dates)
    if header_error is not None:
        raise header_error
    sample = _sample_source(source, row_limit)
    read_target = sample.target
    read_failed = False
    text_codes: list[str] = []
    try:
        with strict_csv():
            # A declared number or date is not a code; declared text still can be.
            typed = [d.column for d in declared if d.flag != "--text"]
            text_codes = _scan_code_columns(read_target, [*parse_dates, *typed])
            # Every column is in this map or in `parse_dates`, so none is typed by pandas. The
            # map is passed as built: an empty one is still a map.
            df = read_fit_csv(
                read_target,
                parse_dates=list(parse_dates) or False,
                index_col=False,
                dtype={d.column: str for d in declared},
            )
    except Exception:
        read_failed = True
    if read_failed:
        raise _unreadable(source)

    if list(df.columns) != header:  # the header checks ran on a file since replaced
        raise FitSourceError(csv_changed_text(), "fit_source_changed")
    cell_error = _declared_cell_error(declared, df, sample.kept, header)
    if cell_error is not None:
        raise cell_error

    if preserve_values_by_column:
        # A `--date` column is skipped on purpose: its declared cast already stored dates.
        _read_far_dates_as_calendar(
            df, [c for c in preserve_values_by_column if c in set(parse_dates)]
        )

    fitted = _snapshot_frame(
        df,
        source_label=source.name,
        rows_total=sample.rows_total,
        include_values=include_values,
        joint_pairs=joint_pairs,
        contingency_top_k=contingency_top_k,
        fanout_columns=fanout_columns,
        padded_code_columns=text_codes,
        preserve_values_by_column=preserve_values_by_column,
        numeric_bins=numeric_bins,
    )
    dates_error = _not_dates_error(parse_dates, fitted.snapshot, header)
    if dates_error is not None:
        raise dates_error
    return fitted
