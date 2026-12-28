"""The out-of-memory test, and the value-free replacement of a source-read failure, for `decoy run`.

A csv decode error, a Parquet decoder error and an engine error chained to either can quote a
source cell or source bytes in their text and in the `--verbose` cause chain. `value_free_error`
names the failures that can, and the run's error arm (`_errors.fail`) replaces each with a fresh
error of the engine's registered code and fixed words, which has no cause and no context.
`is_out_of_memory` lives here because the run error exit and `decoy.cli.exit_codes` need the same
answer, and `exit_codes` reads it lazily (it cannot import the run package at module level).
"""

import lzma
import zlib


def is_out_of_memory(exc: BaseException) -> bool:
    """True when `exc` is the host, Arrow or DuckDB running out of memory (the capacity exit).

    The engine's own test names the memory types: `MemoryError`, an `OSError` with `ENOMEM` and
    DuckDB's class. It also walks the cause chain, so the match must be `exc` itself: another
    failure that follows a memory error keeps its own exit. `ArrowCapacityError` is not one of
    those types, so it is named here.
    """
    import pyarrow as pa
    from decoy_engine.fileaccess import typed_memory_member

    return isinstance(exc, pa.ArrowCapacityError) or typed_memory_member(exc) is exc


def value_free_error(exc: Exception) -> Exception | None:
    """A value-free replacement for a failure that can quote a source cell, or None.

    Two kinds qualify. An engine error with the code `chunked_passthrough_value_unrepresentable`
    chains the cell-quoting library error as its cause: it is rebuilt with the registry text of
    its code and no cause, because the chained error can quote the cell. So is one with the code
    `source_decode_failed`. A read failure the engine leaves uncoded (a csv decode or parse error,
    a corrupt gzip or xz member, a Parquet decoder error) is replaced by `source_decode_failed`. Engine 0.28.19 drops free text, so the
    replacement carries the registry text only.

    A decoder failure is an `OSError` (or a subclass such as `gzip.BadGzipFile`) with no errno,
    and its text can quote source bytes. A missing or unreadable file has an errno, and the CLI's
    own private-file errors carry a code, so neither is renamed. Out of memory
    (`MemoryError`, `ArrowMemoryError`, `ArrowCapacityError`) never qualifies, so it reaches the
    capacity exit. Any other coded error keeps its code and its registry text.

    The caller raises nothing: the replacement is built, not raised, so it has no `__cause__` and
    no `__context__`.
    """
    import pandas as pd
    import pyarrow as pa
    from decoy_engine import ExecutionError, reasons

    code = reasons.runtime.SOURCE_DECODE_FAILED
    rebuilt = (code, reasons.runtime.CHUNKED_PASSTHROUGH_VALUE_UNREPRESENTABLE)
    if is_out_of_memory(exc):
        return None
    if isinstance(exc, ExecutionError):
        return ExecutionError(code=exc.code) if exc.code in rebuilt else None
    if getattr(exc, "code", None) is not None:
        return None
    read_types: tuple[type[Exception], ...] = (
        UnicodeError,
        pd.errors.ParserError,
        pa.ArrowInvalid,
        pa.ArrowTypeError,
        pa.ArrowNotImplementedError,
        EOFError,
        zlib.error,
        lzma.LZMAError,
    )
    # A decoder subclass (`gzip.BadGzipFile`) quotes source bytes too, so this is not an exact
    # type test. The CLI's own OSErrors carry a `code` (returned above) or an errno.
    decoder_oserror = isinstance(exc, OSError) and exc.errno is None
    if decoder_oserror or isinstance(exc, read_types):
        return ExecutionError(code=code)
    return None
