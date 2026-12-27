"""The exact-mode fit behind `decoy fit` and `decoy init <csv> --preset generate`.

One function reads the CSV (whole, or a seeded sample spread across it when it is over the row
limit) and builds the `distribution-snapshot/v2` document, so both commands fit identically.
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
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from decoy._row_sample import sample_positions
from decoy._safe_messages import (
    FallbackText,
    SafeMessageError,
    failure_text,
    path_text,
)
from decoy._safe_slots import count_slot

if TYPE_CHECKING:
    import pandas as pd
    from decoy_engine.safe_output import SafeText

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

    def __init__(self, message: SafeText, code: str | None = None) -> None:
        super().__init__(message, site="fit.source_error")
        self.code = code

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
            "(name it in --parse-dates) and each date must be a calendar date, YYYY-MM-DD."
        ),
    )


@dataclass(frozen=True)
class ExactFit:
    snapshot: dict[str, Any]
    rows_used: int
    rows_total: int


def read_fit_csv(source: Any, **kwargs: Any) -> Any:
    """The one CSV read of the fit path: a caller-named file with its own parse flags."""
    import pandas as pd

    return pd.read_csv(source, **kwargs)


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


class _TextColumns(NamedTuple):
    """What the text read of the file says about its columns."""

    codes: list[str]  # zero-padded digit codes, kept as text
    as_written: list[str]  # other columns that a number type would change, kept as text
    holed_whole: list[str]  # whole numbers with a missing cell, to read as nullable integers


# A whole number as the CSV parser takes it: digits, an optional sign, outer blanks.
_WHOLE_NUMBER = r"[ \t]*[+-]?[0-9]+[ \t]*"
# A trimmed cell that loses characters as a number: a leading plus sign or a leading zero.
_LOST_AS_NUMBER = r"\+|-?0[0-9]"
# The int64 bounds as digits, without the sign.
_INT64_MAX_DIGITS = str(2**63 - 1)
_INT64_MIN_DIGITS = str(2**63)


def _fits_int64(cells: pd.Series) -> bool:
    """Whether every whole number in `cells` is in the int64 range. The digits are compared, not
    converted: Python refuses to convert a very long number."""
    # A cell with fewer characters than the bound has digits cannot pass it.
    trimmed = cells[cells.str.len() >= len(_INT64_MAX_DIGITS)].str.strip()
    digits = trimmed.str.lstrip("+-").str.lstrip("0")
    long = digits.str.len() >= len(_INT64_MAX_DIGITS)
    return all(
        (len(number), number)
        <= (
            len(_INT64_MAX_DIGITS),
            _INT64_MIN_DIGITS if cell.startswith("-") else _INT64_MAX_DIGITS,
        )
        for cell, number in zip(trimmed[long], digits[long], strict=True)
    )


def _text_columns(chunks: Iterable[pd.DataFrame], parse_dates: Sequence[str]) -> _TextColumns:
    """The columns a type guess over the whole file would damage.

    A code column, where every non-blank cell is digits and one has a leading zero, stays text.
    A ZIP or an account number such as `00501` read as a number loses the zero, and the generated
    values come out short. The digit and leading-zero checks are the engine's, the same ones
    `decoy scan` uses.

    The sensitive-column detectors must see each value as the file writes it, so a column also
    stays text when any cell has a leading zero or a leading plus sign, which a number type drops.
    Cells are trimmed for these checks, as the detectors trim them.

    A column of whole numbers with a missing cell would become decimals, such as `123456789.0`.
    It is read as a nullable integer, as the same column without the missing cell is read as an
    integer. Past the int64 range it stays text.

    A column named in `parse_dates` is left to the date parse. `chunks` is the file read with
    every column as text, so the type guess cannot change a cell before it is checked. Only a few
    flags per column outlive a chunk, so the text of the whole file is never held at once.
    """
    from decoy_engine.profiling import ascii_digits_mask, leading_zero_mask

    skip = set(parse_dates)
    seen: dict[str, bool] = {}  # column -> a non-blank cell was seen
    missing: dict[str, bool] = {}
    all_digits: dict[str, bool] = {}
    all_whole: dict[str, bool] = {}
    any_zero: dict[str, bool] = {}
    lossy: dict[str, bool] = {}
    in_range: dict[str, bool] = {}
    order: list[str] = []
    for chunk in chunks:
        for column in chunk.columns:
            if column in skip:
                continue
            if column not in seen:
                order.append(column)
                seen[column], missing[column], any_zero[column] = False, False, False
                lossy[column] = False
                all_digits[column], all_whole[column], in_range[column] = True, True, True
            filled = chunk[column].dropna()
            missing[column] = missing[column] or len(filled) < len(chunk)
            if filled.empty:
                continue
            all_whole[column] = all_whole[column] and bool(
                filled.str.fullmatch(_WHOLE_NUMBER).all()
            )
            in_range[column] = in_range[column] and all_whole[column] and _fits_int64(filled)
            trimmed = filled.str.strip()
            trimmed = trimmed[trimmed != ""]
            if trimmed.empty:
                continue
            seen[column] = True
            lossy[column] = lossy[column] or bool(trimmed.str.match(_LOST_AS_NUMBER).any())
            all_digits[column] = all_digits[column] and bool(ascii_digits_mask(trimmed).all())
            any_zero[column] = any_zero[column] or bool(leading_zero_mask(trimmed).any())
    codes = [c for c in order if seen[c] and all_digits[c] and any_zero[c]]
    rest = [c for c in order if seen[c] and c not in codes]
    holed = [c for c in rest if missing[c] and all_whole[c] and not lossy[c]]
    as_written = [c for c in rest if lossy[c] or (c in holed and not in_range[c])]
    return _TextColumns(codes, as_written, [c for c in holed if in_range[c]])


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
) -> ExactFit:
    """Fit the exact (non-DP) snapshot of `source`. Raises `FitSourceError`.

    `numeric_bins` sets the finest bin width a plain fit may use (the range divided by N), so a
    fit can write fewer bins; `None` keeps the engine default. `preserve_values_by_column` (column
    to ISO dates) records the exact count of each declared date; it needs `include_values`.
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
    import numpy as np
    from decoy_engine import distribution_snapshot_document
    from decoy_engine.quality.snapshot import DEFAULT_CONTINGENCY_TOP_K, DistributionSnapshotError
    from decoy_engine.reasons.quality import (
        CONTINGENCY_TOP_K_INVALID,
        CONTINGENCY_TOP_K_KIND_UNSUPPORTED,
        FANOUT_COLUMN_UNKNOWN,
    )

    def unreadable() -> FitSourceError:
        # No str(exc): a pandas parse error can quote a source cell.
        return FitSourceError(unreadable_text(source))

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
            raise unreadable()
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
    read_failed = False
    text_codes: list[str] = []
    try:
        with strict_csv():
            # Default missing-value rules, as the final parse applies them: `NA` and blank are
            # missing. This text read is the only extra read, in chunks so the whole
            # file's text is never held; the typed parse below needs the text columns known first.
            with read_fit_csv(
                read_target, dtype=str, index_col=False, chunksize=_CODE_SCAN_CHUNK
            ) as code_chunks:
                text_codes, as_written, holed_whole = _text_columns(code_chunks, parse_dates)
            if hasattr(read_target, "seek"):
                read_target.seek(0)
            dtypes: dict[str, Any] = dict.fromkeys([*text_codes, *as_written], str)
            dtypes |= dict.fromkeys(holed_whole, "Int64")
            df = read_fit_csv(
                read_target,
                parse_dates=list(parse_dates) or False,
                index_col=False,
                dtype=dtypes or None,
            )
    except Exception:
        read_failed = True
    if read_failed:
        raise unreadable()

    missing = [c for c in parse_dates if c not in df.columns]
    if missing:
        raise FitSourceError(_missing_columns_text("--parse-dates"))

    if preserve_values_by_column:
        _read_far_dates_as_calendar(
            df, [c for c in preserve_values_by_column if c in set(parse_dates)]
        )

    # Detection and the snapshot see exactly the rows read above.
    # No profile_row_cap: it profiles head rows only, and a sensitive column can start late.
    bins_kwargs = {} if numeric_bins is None else {"numeric_bins": numeric_bins}
    preserve_refused = False
    try:
        snapshot = distribution_snapshot_document(
            df,
            source_label=source.name,
            include_values=include_values,
            joint_columns=list(joint_pairs) if joint_pairs else None,
            contingency_top_k=contingency_top_k or DEFAULT_CONTINGENCY_TOP_K,
            fanout_columns=list(fanout_columns),
            padded_code_columns=text_codes,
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
