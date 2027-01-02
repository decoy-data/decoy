"""Named exit-code constants for the `decoy` CLI surface (OSS.1 / OSS-CODE-4).

The CLI commits to a stable, documented set of process exit codes; before this
module those codes lived as integer literals scattered across nine CLI modules
(`raise typer.Exit(code=1)`, `code=3`, etc.), a public contract held together
only by convention. A single typo would silently change the contract; a
contributor reading the source had no way to learn what each code meant short
of grepping every call site.

The values below are the public exit-code contract. Their INTEGER VALUES
are stable across releases (callers in shell scripts, CI pipelines, and Make
recipes depend on them). The names may evolve; the integers may not, except
in the pre-freeze table rewrite: the warnings code moved from 2 to 7, and 2 now means
EXIT_USAGE, a wrong command line (the integer Click already exits on a usage error). The old
EXIT_USAGE (1) is EXIT_INPUT.

OSS.4b (2026-06-02) added EXIT_FINDINGS=4 to support `decoy report integrity`
(which began under an old scan group, relocated in S4b), which has
a meaningful 4th state distinct from the existing three: the
operation ran cleanly, but the data being checked has issues the integrity
runner flagged. Adding a new constant is a MINOR-eligible additive change per
docs/release/versioning.md (existing integers 0-3 do not move). Source
pattern: semgrep's exit-code split (0 pass, 1 findings, 2 error); the analog
here is 0 clean / 4 findings / 3 runtime failure.

The OOM checker v1 (2026-07-24) added EXIT_CAPACITY=5: `decoy run` and
`decoy validate preflight` both need a way to say "this job needs more memory
than the host has" distinctly from a generic engine crash (EXIT_RUNTIME) or a
bad config (EXIT_INPUT). The value is `5` -- 0, 1, 2, 3, and 4 are pinned and
do not move (2 is EXIT_USAGE, see above).

Reference: README "Exit codes" section + `decoy explain exit-codes`.
"""

from __future__ import annotations

import contextlib
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, cast

from decoy.ui import stop_signals

EXIT_OK: int = 0
"""Command succeeded. The default exit code for a clean run; matches POSIX
convention. `typer.Exit()` with no argument also exits 0."""

EXIT_INPUT: int = 1
"""Command failed because the user gave bad input: a config that did not pass
validation, a path that did not exist, a missing secret or source. The command line
itself is valid (a wrong one is EXIT_USAGE). The fix is in what the request points at,
not in the CLI itself. Also the exit of a prompt that got no input (end of input), which
stderr names."""

EXIT_USAGE: int = 2
"""The command line is wrong: an unknown command or flag, a missing argument, a bad flag
value, or flags that cannot go together. Click exits 2 on its own usage errors, and `decoy run`
gives a bad `--master-key` or `--key-label` the same code. The fix is in the command line,
not in what it points at (that is EXIT_INPUT)."""

EXIT_WARNINGS: int = 7
"""The command ran clean except for advisory warnings, and `--fail-on-warning`
was set. Returned by `decoy validate config`/`validate preflight` (and the
`validate` aggregate) when no error or failure fired but at least one warning
did and the caller opted to treat warnings as blocking. Without
`--fail-on-warning` the same run exits EXIT_OK. Before the pre-freeze table
rewrite this was 2."""

EXIT_RUNTIME: int = 3
"""A command caught a run-time failure and reports it: the engine raised an
unexpected error, an output write failed, a temp file vanished mid-run. The fix
is in the CLI or engine, not in the user's request. Also the exit of an
internal error that escaped every command (`error: internal error (<Type>)`, see
`_EXIT_CRASH`). Also standard output that cannot be written (`decoy.ui.stdout_guard`).
Distinct from EXIT_INPUT so CI pipelines can route a handled runtime failure to a different
alert."""

EXIT_FINDINGS: int = 4
"""The CLI ran cleanly but found data issues. Used by data-validation /
integrity verbs (`decoy report integrity` is the first; `decoy report diff` uses it
when the two runs differ). The fix is in the
data being checked, not in the CLI or the user's invocation. Pattern source:
semgrep's exit-code split (0 pass, 1 findings, 2 error). Distinct from
EXIT_INPUT (the user gave bad input) and EXIT_RUNTIME (the CLI crashed)."""

EXIT_CAPACITY: int = 5
"""The job needs more memory than this host (or the budget it was given) has.
Raised by `decoy run` and `decoy demo` when the engine refuses a job for memory, and by
`decoy validate preflight` when its capacity check predicts the same refusal before
the run starts. The fix is a bigger host/cgroup ceiling or a smaller job -- not a
config mistake (EXIT_INPUT) and not an engine defect (EXIT_RUNTIME).

Which refusals count is the engine's call: `decoy_engine.errors.CAPACITY_REASON_CODES`
(read through `decoy.cli.gate.capacity_codes()`), so the CLI keeps no list of its own.
Today that set holds `out_of_core_fanin_exceeds_budget`, `out_of_core_insufficient_memory`,
`out_of_core_faker_pool_budget_exceeded`, `out_of_core_reorder_budget_too_small`,
`pool_exceeds_cache_budget`, `generation_budget_exceeded`, `nonfk_full_frame_capacity_exceeded`,
`isolated_readback_capacity_exceeded`, `fk_sequential_capacity_exceeded`, `process_out_of_memory`
and `isolated_worker_out_of_memory`; a bare `MemoryError`, an `OSError` with `ENOMEM` or
DuckDB's own out-of-memory error also exits 5. The engine lists every other budget or capacity
code with the reason it is not capacity (a rejected setting, disk or quota, a routing refusal, a
different limit) and those keep their usual exit.

`nonfk_full_frame_capacity_exceeded` is the engine's refusal of a large job with
no foreign keys whose resident fit is over the memory ceiling. Give the job more memory or a
smaller scope; `--max-memory` does not move that ceiling, so lowering or raising it does not help.

`fk_sequential_capacity_exceeded` is the same refusal for a linked (foreign key) job on the
sequential route, raised before any table is read. `fk_input_exceeds_memory` refuses a linked
job whose input alone is over the memory limit; the engine files it as a routing refusal, so it
exits 3.

A job that holds its data and may need more memory than there is still runs. The engine sends the
warning `memory_may_not_fit`, and `decoy run` prints one line on stderr as it arrives
(`decoy.ui.progress.memory_fit_notice`), also kept in the run's warnings.

The build-floor estimate of the out-of-core-FK gate is advisory: a job over it warns and
does not exit 5. `out_of_core_insufficient_memory` stays in the set for engines that still
raise it. `decoy validate preflight` checks the out-of-core-FK route and the generation
budget; see `decoy explain exit-codes`."""

EXIT_PARTIAL: int = 6
"""The run delivered some of its tables and withheld the rest (best-effort delivery).
Reserved: no path reaches it until best-effort delivery ships. Distinct from EXIT_RUNTIME so a
script can tell a partial delivery from a crash. Ranks between EXIT_INPUT and EXIT_FINDINGS in
`decoy ci` precedence."""

# Status of a run that was stopped: 128 plus the signal, for Ctrl-C (SIGINT), SIGHUP and SIGTERM.
# Private: a public `EXIT_` name in `__all__` would join the `decoy ci` taxonomy, and these must not.
_EXIT_INTERRUPTED = 130
_EXIT_HANGUP = 129
_EXIT_TERMINATED = 143


def interrupted_exit() -> int:
    """The exit of a stopped process: by the signal it got, else Ctrl-C's."""
    signum = stop_signals.received()
    return _EXIT_INTERRUPTED if signum is None else 128 + signum


# 128 plus SIGHUP, SIGINT or SIGTERM: how a stopped process ends.
_STOP_EXITS = frozenset({_EXIT_HANGUP, _EXIT_INTERRUPTED, _EXIT_TERMINATED})


def is_stop_exit(exit_code: int) -> bool:
    """Whether a process that ended with `exit_code` was stopped by a stop signal."""
    return exit_code in _STOP_EXITS


def outcome_word(exit_code: int) -> str:
    """The `status` word of a run that ends with `exit_code`, the same on every surface."""
    if exit_code in (EXIT_OK, EXIT_FINDINGS):
        return "ok" if exit_code == EXIT_OK else "findings"
    return "cancelled" if is_stop_exit(exit_code) else "error"


def out_of_memory_exit(exc: Exception) -> bool:
    """Whether the capacity classifier knows `exc`; a bare `MemoryError` needs no engine."""
    with contextlib.suppress(Exception):
        return isinstance(exc, MemoryError) or exit_code_for(exc) == EXIT_CAPACITY
    return False


def crash_code() -> str | None:
    """The `code` of the crash document of a run out of memory, None when the engine cannot load."""
    with contextlib.suppress(Exception):
        from decoy_engine import reasons

        return str(reasons.decoy.PROCESS_OUT_OF_MEMORY)
    return None


# What the top-level crash handler exits with for an exception no command caught.
_EXIT_CRASH = EXIT_RUNTIME

# Highest precedence first: capacity, runtime, usage, input, partial, findings, warnings, ok. The one order
# for any command that folds several outcomes into one exit (`decoy ci check` across checks,
# `decoy run --all` across pipelines); a capacity refusal is fixed by the host, not by a rerun.
PRECEDENCE: tuple[int, ...] = (
    EXIT_CAPACITY,
    EXIT_RUNTIME,
    EXIT_USAGE,
    EXIT_INPUT,
    EXIT_PARTIAL,
    EXIT_FINDINGS,
    EXIT_WARNINGS,
    EXIT_OK,
)

# Where `decoy run` turns an outcome into an exit integer. The error handler and the
# `--check-output-enforce` exits read it now; the remaining early refusals move to it later. The
# key is the engine's `(status, failure category)`. Read-only; a test patches the module name.
# `(failed, parameter)` is EXIT_USAGE: a bad `--master-key` or `--key-label` is a wrong command
# line, the same code Click gives a usage error. Ctrl-C is 130, the status Typer returns today;
# `run_exit_map` gives the status of the other stop signals.
RUN_EXIT_MAP: Mapping[tuple[str, str | None], int] = MappingProxyType(
    {
        ("succeeded", None): EXIT_OK,
        ("findings", None): EXIT_FINDINGS,
        ("partially_delivered", None): EXIT_PARTIAL,
        ("failed", "usage"): EXIT_INPUT,
        ("failed", "parameter"): EXIT_USAGE,
        ("failed", "runtime"): EXIT_RUNTIME,
        ("failed", "capacity"): EXIT_CAPACITY,
        ("cancelled", "cancelled"): _EXIT_INTERRUPTED,
    }
)


def run_exit_map() -> Mapping[tuple[str, str | None], int]:
    """`RUN_EXIT_MAP`, with a cancelled run exiting by the signal that cancelled it."""
    return {**RUN_EXIT_MAP, ("cancelled", "cancelled"): interrupted_exit()}


def parameter_is_input(source: object) -> bool:
    """Whether a parameter's value came from the environment, not from argv (an input problem)."""
    return getattr(source, "name", None) == "ENVIRONMENT"


def parameter_exit(source: object) -> int:
    """The exit of a refused parameter value, decided by where the failed parameter came from.

    A value from the environment (`DECOY_MASTER_KEY`) is not on the command line, so it is an
    input problem (`EXIT_INPUT`); a value or a missing flag on argv is a wrong command line
    (`EXIT_USAGE`). Compared by the public name `ENVIRONMENT`, so a second Click install's enum
    cannot break the check. A `None` source (a parameter Click never saw) counts as argv.
    """
    return EXIT_INPUT if parameter_is_input(source) else EXIT_USAGE


def run_exit_code(category: str | None = None, *, blocking_failed: bool = False) -> int:
    """The exit integer of a `decoy run` outcome, read through the engine's `derive_outcome`."""
    # Imported here so the engine stays off the `--help` path.
    from decoy_engine import derive_outcome

    return derive_outcome(
        category=cast(Any, category),
        delivery_mode="in_place",
        delivery_outcome="nothing",
        blocking_failed=blocking_failed,
        exit_map=run_exit_map(),
    ).exit_code


def run_category_for(exc: BaseException) -> str | None:
    """The `decoy run` failure category of `exc`, read back from `exit_code_for`.

    The inverse of the `("failed", category)` rows of `RUN_EXIT_MAP`, so the category fact keeps
    one home. A blocking finding (exit 4) has no category: the caller sets `blocking_failed`. An
    exit with no row raises, so a new exit code cannot pass through the run error arm silently.
    """
    code = exit_code_for(exc)
    if code == EXIT_FINDINGS:
        return None
    for (status, category), mapped in RUN_EXIT_MAP.items():
        if status == "failed" and mapped == code:
            return category
    raise RuntimeError("exit_code_for returned an exit with no RUN_EXIT_MAP failure row")


def _vault_input_codes() -> frozenset[str]:
    """The vault refusals the caller causes: the wrong secret, file or format, or a missing extra."""
    from decoy_engine.reasons import runtime as reasons_runtime

    return frozenset(
        {
            reasons_runtime.VAULT_CRYPTO_NOT_INSTALLED,
            reasons_runtime.VAULT_KEY_MISMATCH,
            reasons_runtime.WEAK_MASK_SECRET,
            reasons_runtime.VAULT_UNREADABLE,
            reasons_runtime.VAULT_FORMAT_UNSUPPORTED,
            reasons_runtime.VAULT_PROTOCOL_VERSION_MISMATCH,
        }
    )


def is_blocking_verdict(exc: BaseException) -> bool:
    """Whether `exc` is a data verdict that ends a run with findings (exit 4): the one test, so
    the exit, the hint, the result and the error line cannot disagree about which errors count."""
    from decoy_engine import PostScanBlockedError
    from decoy_engine.profiling import PreScanBlockedError

    return isinstance(exc, (PostScanBlockedError, PreScanBlockedError))


def exit_code_for(exc: BaseException) -> int:
    """The exit integer a command gives `exc`: the one exception-to-exit map.

    A pure function of the exception's type and code. Categories: a pre-run gate refusal keeps
    its own 1 or 5; a capacity refusal (an engine error whose code is in the engine's capacity
    set, or a memory error of the host, Arrow or DuckDB) is 5; a config file that cannot be read as a
    mapping (`ConfigFileError`), a fixed-width line that does not match its layout, an engine `EnvFlagError`, the usage types of `decoy run` and a
    `unique` generate column the data cannot satisfy are 1; `fit`'s differential-privacy
    errors are 3 for a provenance refusal and a budget schedule mismatch and 1 for the rest;
    a blocking post-scan finding (`PostScanBlockedError`) is 4 and an existing vault (`vault_exists`) is 1;
    a model that cannot load (`ModelUnavailableError`), a route that refuses a model post-scan
    (`PostScanRouteError`) and a stream the job cannot take (`runtime.streaming_unavailable`) are 1;
    a stopped run is 130, 129 or 143; else (an `OSError` on a config read included) 3.

    The engine and CLI exception types are imported here, not at module level: the CI modules
    and `ui.output` import this file and must not load the engine.

    `decoy run`, `decoy demo` and `decoy fit` all take their exit from here;
    `tests/unit/test_exit_code_for.py` holds it to a table recorded before they did.
    """
    if isinstance(exc, KeyboardInterrupt):
        return interrupted_exit()

    from decoy._config_file import ConfigFileError
    from decoy.cli.gate import PreRunCheckError, capacity_codes

    if isinstance(exc, PreRunCheckError):
        if exc.exit_code in (EXIT_CAPACITY, EXIT_INPUT):
            return exc.exit_code
        raise RuntimeError("pre-run check carried an exit code with no category")
    if isinstance(exc, ConfigFileError):
        return EXIT_INPUT

    from decoy.cli.io import TargetTableMissingError

    # A declared table the engine did not return: the run broke, not the request.
    if isinstance(exc, TargetTableMissingError):
        return EXIT_RUNTIME

    from decoy_engine import DecoyError, FixedWidthParseError, GenerationError, VaultError
    from decoy_engine.quality.carriers import CarrierError
    from decoy_engine.quality.dp import DpError
    from decoy_engine.quality.dp_budget import DpBudgetError
    from decoy_engine.quality.dp_provenance import ProvenanceError
    from decoy_engine.reasons import runtime as reasons_runtime
    from decoy_engine.reasons.quality import DP_SCHEDULE_MISMATCH
    from decoy_engine.reasons.runtime import VAULT_EXISTS

    from decoy.cli.run._value_free import is_out_of_memory

    if isinstance(exc, ProvenanceError):
        return EXIT_RUNTIME
    if isinstance(exc, DpBudgetError):
        return EXIT_RUNTIME if exc.code == DP_SCHEDULE_MISMATCH else EXIT_INPUT
    if isinstance(exc, (DpError, CarrierError)):
        return EXIT_INPUT

    if isinstance(exc, FixedWidthParseError):  # a line of the user's file, not a fault of the run
        return EXIT_INPUT
    if is_out_of_memory(exc):
        return EXIT_CAPACITY
    if isinstance(exc, DecoyError) and getattr(exc, "code", None) in capacity_codes():
        return EXIT_CAPACITY

    # The literal moves here when the reason-code ratchet allows a 1:1 re-home (not yet
    # decided), so the constant stays in `cli/run/_errors.py` for now.
    from decoy.cli.run._errors import config_caused_generation_codes

    if isinstance(exc, GenerationError) and exc.code in config_caused_generation_codes():
        return EXIT_INPUT
    # A blocking post-scan or pre-scan finding is a data result, as `--check-output-enforce` is.
    if is_blocking_verdict(exc):
        return EXIT_FINDINGS
    # An existing vault is the caller's to resolve.
    if isinstance(exc, VaultError) and exc.code == VAULT_EXISTS:
        return EXIT_INPUT
    # A vault that fails its own authentication was changed or damaged after it was written:
    # a run-time failure. `unmask` meets it as an `ExecutionError` carrying the same code, so
    # the match is on the code. The other refusals of a vault the caller named (wrong secret,
    # not a vault, another format or protocol version) are the caller's input.
    if getattr(exc, "code", None) == reasons_runtime.VAULT_TAMPERED:
        return EXIT_RUNTIME
    if isinstance(exc, VaultError) and exc.code in _vault_input_codes():
        return EXIT_INPUT
    # A strict stream the job cannot take (`--chunked` with a declared decimal column, a strategy the
    # chunked lane declines): the request is wrong, not the run, whichever layer raised it.
    if getattr(exc, "code", None) == reasons_runtime.STREAMING_UNAVAILABLE:
        return EXIT_INPUT
    if isinstance(exc, usage_error_types()):
        return EXIT_INPUT
    # `EnvFlagError` ships in engine 0.24.0; the lookup is by name so 0.23.0 just has none.
    from decoy_engine import errors as engine_errors

    env_flag_error = getattr(engine_errors, "EnvFlagError", None)
    if env_flag_error is not None and isinstance(exc, env_flag_error):
        return EXIT_INPUT
    if isinstance(exc, ImportError):
        from decoy.cli.extras import translate_missing_extra

        # An import failure for a known optional extra is the missing-extra usage error.
        if translate_missing_extra(exc) is not None:
            return EXIT_INPUT
    return EXIT_RUNTIME


def usage_error_types() -> tuple[type, ...]:
    """The exception types that exit 1: the operator's request or environment is wrong.

    One tuple, read by the exit map and by the run error arm's reason-attach rule, so the two
    cannot drift apart. The imports are lazy: the run package imports this module.
    """
    from decoy_engine import (
        ConfigError,
        MaskSecretError,
        ModelUnavailableError,
        PipelineValidationError,
        PlanCompileError,
        PostScanRouteError,
    )
    from decoy_engine.detection.ner import NerUnavailableError

    from decoy import _native_gate, _resources
    from decoy.cli.extras import MissingExtraError, UnsupportedCloudEndpointError
    from decoy.cli.gen._fit import FitSourceError
    from decoy.cli.io import DuckDBSourceError, LayoutError, TargetFormatError
    from decoy.cli.run._context import UsageRefusal
    from decoy.cli.run._errors import OutDirUsageError
    from decoy.cli.run._execute import (
        _ChunkedGenerateError,
        _ChunkedIntegrityError,
        _ChunkedQuarantineError,
    )
    from decoy.cli.run._notify import _OtelSettingsUsageError
    from decoy.cli.run._prepare import _MaskSecretUsageError
    from decoy.cli.run._vault import _VaultUsageError

    ner: tuple[type, ...] = (NerUnavailableError,)
    mask_secret: tuple[type, ...] = (MaskSecretError,)
    return (
        PlanCompileError,
        PipelineValidationError,
        ConfigError,
        ModelUnavailableError,
        PostScanRouteError,
        _ChunkedGenerateError,
        _ChunkedIntegrityError,
        _ChunkedQuarantineError,
        TargetFormatError,
        LayoutError,
        _VaultUsageError,
        _MaskSecretUsageError,
        _OtelSettingsUsageError,
        _resources.ResourceError,
        DuckDBSourceError,
        OutDirUsageError,
        MissingExtraError,
        UnsupportedCloudEndpointError,
        # `fit` reports the caller's file, columns or flags with it.
        FitSourceError,
        *ner,
        _native_gate.NativeGateError,
        *mask_secret,
        UsageRefusal,
    )


__all__ = [
    "EXIT_CAPACITY",
    "EXIT_FINDINGS",
    "EXIT_INPUT",
    "EXIT_OK",
    "EXIT_PARTIAL",
    "EXIT_RUNTIME",
    "EXIT_USAGE",
    "EXIT_WARNINGS",
    "PRECEDENCE",
    "RUN_EXIT_MAP",
]
