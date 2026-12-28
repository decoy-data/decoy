"""The exact-mode fit behind `decoy fit` and `decoy init <csv> --preset generate`.

One function reads the CSV (whole, or a seeded sample spread across it when it is over the row
limit) and builds the `distribution-snapshot/v2` document, so both commands fit identically.
Every read goes to the engine reader that `decoy run` uses, so the records, the types and the refusal
codes are those of a run.
"""

from __future__ import annotations

import contextlib
import csv
import io
import os
import re
import warnings
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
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
)
from decoy._safe_slots import count_slot

if TYPE_CHECKING:
    import pandas as pd
    from decoy_engine import FileAccess
    from decoy_engine.safe_output import SafeText

# Fixed so the same file always gives the same sample. Part of the documented behavior: change
# it and every sampled fit changes.
FIT_SAMPLE_SEED = 42
_COUNT_CHUNK = 100_000
_CODE_SCAN_CHUNK = 50_000
# The table name of the file in an engine refusal; its text never leaves this module.
_TABLE = "data"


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


def _named_refusal(exc: BaseException) -> str | None:
    """The engine's code when `exc` refuses the content of the file by one, else None."""
    from decoy_engine import PipelineValidationError
    from decoy_engine.reasons.config import (
        SOURCE_FILE_COLUMN_COUNT_MISMATCH,
        SOURCE_FILE_LONE_CR,
        SOURCE_FILE_NUL_BYTE,
    )

    named = (SOURCE_FILE_COLUMN_COUNT_MISMATCH, SOURCE_FILE_LONE_CR, SOURCE_FILE_NUL_BYTE)
    if isinstance(exc, PipelineValidationError) and exc.code in {str(code) for code in named}:
        return str(exc.code)
    return None


def unreadable_error(source: object, cause: BaseException) -> FitSourceError:
    """The refusal of a CSV that a read failed on. It adds the engine's code and that code's
    summary when the content of the file is the reason, and no text of `cause` in any case."""
    from decoy_engine.safe_output import SafeText

    code = _named_refusal(cause)
    if code is None:
        return FitSourceError(unreadable_text(source))
    text = SafeText.literal_template(
        "{unreadable} {reason}",
        texts={"unreadable": unreadable_text(source), "reason": failure_text(cause)},
    )
    return FitSourceError(cast("SafeText", text), code)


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


class RowLabelsError(ValueError):
    """The reader took a field of the file as a row label: a record is wider than the header.

    Engine 0.28.24 reads such a file; a later one refuses it with its own code. This keeps a fit
    from learning values under the wrong names on both."""


@dataclass(frozen=True)
class SampledCsv:
    """Rows picked from the file at `path`, as CSV text, to be read as if they were the file."""

    path: Path
    text: str


def _served(source: Path | SampledCsv) -> tuple[Path, FileAccess | None]:
    """The path to read, and for a sample the policy that serves it from memory."""
    from decoy.cli._sources import text_file_access

    if isinstance(source, Path):
        return source.resolve(), None
    # A name of its own: the suffix of the file says how the file is packed, not the sample.
    path = source.path.resolve().with_name("sample.csv")
    return path, text_file_access(path, source.text)


def read_fit_csv(
    source: Path | SampledCsv,
    *,
    nrows: int | None = None,
    chunksize: int | None = None,
    columns: Sequence[str] | None = None,
) -> Any:
    """The file with every cell as text: a frame, or an iterator of frames with `chunksize`."""
    from decoy.cli._sources import csv_file_source, read_csv_frame

    path, access = _served(source)
    read = read_csv_frame(
        _TABLE,
        csv_file_source(path),
        path.parent,
        dtype=str,
        nrows=nrows,
        chunk_size=chunksize,
        columns=columns,
        file_access=access,
    )
    return _checked(read) if chunksize is None else _checked_chunks(read)


def read_fit_lexemes(source: Path) -> pd.DataFrame:
    """The whole file as the exact text of every cell, for the DP fit: `NA` and blank stay text."""
    from decoy.cli._sources import read_csv_lexemes

    return _checked(cast("pd.DataFrame", read_csv_lexemes(_TABLE, source.resolve())))


def read_fit_frame(
    source: Path | SampledCsv, *, text: Collection[str], dates: Collection[str]
) -> pd.DataFrame:
    """The file with guessed types, except that the `text` columns are text and `dates` are dates.

    A date column that is not one stays text. The text of those columns is read in chunks, and only
    theirs is kept."""
    from decoy.cli._sources import read_report_source

    path, access = _served(source)
    frame = _checked(read_report_source(path, {}, path.parent, file_access=access))
    wanted = [name for name in frame.columns if name in text or name in dates]
    if not wanted or frame.empty:  # a file with no record has no date to parse
        return frame
    cells: dict[str, list[Any]] = {name: [] for name in wanted}
    with contextlib.closing(read_fit_csv(source, chunksize=_CODE_SCAN_CHUNK)) as chunks:
        for chunk in chunks:
            for name in wanted:
                cells[name].extend(chunk[name])
    if len(cells[wanted[0]]) != len(frame):
        raise ValueError("the file changed between two reads")
    for name in wanted:
        column = frame[name].astype(object)
        column[:] = cells[name]
        frame[name] = _as_dates(column) if name in dates else column
    return frame


def _checked(frame: pd.DataFrame) -> pd.DataFrame:
    if not isinstance(frame.index, type(frame.iloc[:0].reset_index(drop=True).index)):
        raise RowLabelsError
    return frame


def _checked_chunks(chunks: Iterator[pd.DataFrame]) -> Iterator[pd.DataFrame]:
    with contextlib.closing(chunks):  # type: ignore[type-var]
        for chunk in chunks:
            yield _checked(chunk)


def _as_dates(cells: pd.Series) -> pd.Series:
    """The cells as dates, or as they are when one is no date: the rule of pandas' `parse_dates`.

    `--parse-dates` names columns and no format, so the format is guessed."""
    import pandas as pd

    try:
        parsed = pd.to_datetime(cells.to_numpy(dtype=object))
    except (ValueError, TypeError):
        return cells
    return pd.Series(parsed.to_numpy(), index=cells.index)


@contextlib.contextmanager
def strict_csv() -> Iterator[None]:
    """Mute the date parser for the reads inside, and refuse a field that pandas drops.

    Its FutureWarning and UserWarning quote the whole cell (an unknown time zone, for one), so they
    never reach stderr. A pandas warning about a dropped field becomes an error, so the fit stops.
    Engine 0.28.24 reads in a way that gives no such warning: there `_checked` and the parser refuse
    a wide record. Remove the rule when the pinned engine checks the width itself.
    """
    with warnings.catch_warnings():
        # The later filter wins, so the error rule stays ahead of the two that ignore.
        warnings.simplefilter("ignore", FutureWarning)
        warnings.simplefilter("ignore", UserWarning)
        warnings.filterwarnings("error", message="Length of header or names does not match")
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

    # Each refusal is raised outside its except block, so no exception context can carry a cell.
    # A file over the limit is sampled by record position BEFORE pandas infers types, so a row
    # outside the sample cannot change a column's kind and the file is never fully loaded.
    # Both passes below read the file through the engine's one record rule (blank lines skipped,
    # quoted newlines inside one record), so a position means the same record in each. The
    # sampled records are then parsed by the one read below, exactly as if they were the file.
    rows_total = 0
    kept: Any = None
    seen = 0
    kept_rows: list[list[Any]] = []
    sample_header: list[Any] = []
    refused: FitSourceError | None = None
    for phase in ("count", "select"):
        if phase == "select":
            if rows_total <= row_limit:
                break
            kept = sample_positions(rows_total, row_limit, FIT_SAMPLE_SEED, keep_order=True)
            seen = 0
        try:
            with strict_csv():
                # The first column is enough to count records.
                counted = (
                    list(read_fit_csv(source, nrows=0).columns)[:1] if phase == "count" else None
                )
                for chunk in read_fit_csv(source, chunksize=_COUNT_CHUNK, columns=counted):
                    if kept is None:
                        rows_total += len(chunk)
                        continue
                    lo, hi = np.searchsorted(kept, [seen, seen + len(chunk)])
                    sample_header = list(chunk.columns)
                    picked = chunk.iloc[kept[lo:hi] - seen]
                    kept_rows.extend(picked.fillna("").to_numpy().tolist())
                    seen += len(chunk)
        except Exception as exc:
            refused = unreadable_error(source, exc)
        if refused is not None:
            raise refused
    read_target: Path | SampledCsv = source
    if kept is not None:
        if seen != rows_total:
            raise FitSourceError(csv_changed_text(), "fit_source_changed")
        # The sampled records as CSV text, parsed below exactly as if they were the file.
        sample_text = io.StringIO()
        sample_writer = csv.writer(sample_text, lineterminator="\n")
        sample_writer.writerow(sample_header)
        sample_writer.writerows(kept_rows)
        read_target = SampledCsv(source, sample_text.getvalue())
    text_codes: list[str] = []
    try:
        with strict_csv():
            # Default missing-value rules, as the final parse applies them: `NA` and blank are
            # missing. This text read is the only extra read, in chunks so the whole
            # file's text is never held; the typed parse below needs the code columns known first.
            with contextlib.closing(
                read_fit_csv(read_target, chunksize=_CODE_SCAN_CHUNK)
            ) as code_chunks:
                text_codes = _zero_padded_code_columns(code_chunks, parse_dates)
            df = read_fit_frame(read_target, text=text_codes, dates=parse_dates)
    except Exception as exc:
        refused = unreadable_error(source, exc)
    if refused is not None:
        raise refused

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
