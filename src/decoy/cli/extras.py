"""Fail-closed guard for decoy-cli's optional extras.

CLI install DX (2026-09-25): `pip install decoy-cli` stays lean by default;
cloud connectors, NER, geo, mimesis and tracing are opt-in (see pyproject.toml). The classifier's
packages are base dependencies of the engine (SCAN-ML M2), so there is no
`ml` extra. NER installs through `decoy models install ner`, which also
installs the pinned model wheel. A pipeline that exercises one of these paths without
the extra installed should fail with the exact install line, not a raw
ImportError/ModuleNotFoundError -- generalizes the DE-02 keyprovider probe
in run.py (see _MaskSecretUsageError) into one reusable translator any
command's exception-handling boundary can call.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

from decoy import _mask_secret_guidance
from decoy._safe_messages import SafeMessageError, message_of, store_text

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText

    from decoy._safe_messages import FallbackText

# Maps the underlying import name (as ImportError.name reports it, or a
# leading dotted prefix of it) to the decoy-cli extra that installs it.
# Only these names get the friendly "add it with" treatment; any other
# ImportError is a real defect and the caller should leave it unclassified
# (EXIT_RUNTIME), not swallow it as a usage error.
_MODULE_TO_EXTRA: dict[str, str] = {
    "boto3": "cloud",
    "botocore": "cloud",
    "google.cloud": "cloud",
    "spacy": "ner",
    "opentelemetry": "otel",
    "h3": "geo",
}

# An extra whose fix is a decoy command rather than a pip line.
_INSTALL_COMMAND: dict[str, str] = {"ner": "decoy models install ner"}


def install_line(extra: str) -> str:
    """The one command that installs `extra`, as the hints print it."""
    return _INSTALL_COMMAND.get(extra, f"pip install decoy-cli[{extra}]")


class MissingExtraError(Exception):
    """A pipeline step needs an optional extra that is not installed;
    user-fixable (exits EXIT_INPUT) by running the printed install line.

    `extra` is the machine-readable extra name (e.g. "cloud", "ner") so a
    caller can put it on the `--json` error envelope without
    parsing the message text.
    """

    def __init__(self, message: str, *, extra: str, text: SafeText | None = None) -> None:
        self.extra = extra
        super().__init__(f"[missing_extra] {message}")
        if text is not None:
            store_text(self, text, site="MissingExtraError")


def missing_extra_text(exc: MissingExtraError) -> SafeText:
    """The typed refusal for a missing extra: the text it was raised with, else one closed line
    per registered extra, with the command that installs it. Never `str(exc)`."""
    from decoy_engine.safe_output import SafeText

    kept = message_of(exc)
    if kept is not None:
        return kept
    lines = {
        "cloud": SafeText.const(
            "[missing_extra] this pipeline needs an optional capability that isn't installed. "
            "Add it with:  pip install decoy-cli[cloud]"
        ),
        "geo": SafeText.const(
            "[missing_extra] this pipeline needs an optional capability that isn't installed. "
            "Add it with:  pip install decoy-cli[geo]"
        ),
        "otel": SafeText.const(
            "[missing_extra] this pipeline needs an optional capability that isn't installed. "
            "Add it with:  pip install decoy-cli[otel]"
        ),
        "ner": SafeText.literal_template(
            "[missing_extra] {line}", texts={"line": ner_missing_text()}
        ),
    }
    line = lines.get(exc.extra)
    if line is not None:
        return line
    return cast(
        "SafeText",
        SafeText.const(
            "[missing_extra] this pipeline needs an optional capability that isn't installed."
        ),
    )


def _match_extra(module_name: str) -> str | None:
    """Match `module_name` against _MODULE_TO_EXTRA, trying the full dotted
    name first and then progressively shorter leading prefixes (so
    "google.cloud.storage" matches the "google.cloud" entry)."""
    parts = module_name.split(".")
    for end in range(len(parts), 0, -1):
        candidate = ".".join(parts[:end])
        extra = _MODULE_TO_EXTRA.get(candidate)
        if extra is not None:
            return extra
    return None


def _failed_name_is_probed(probed: str, failed: str) -> bool:
    """True when `failed` (a ModuleNotFoundError's `.name`) is `probed`
    itself or a leading dotted prefix of it -- confirms the import that
    actually failed is the package we probed for, not an unrelated module
    missing somewhere inside its own dependency chain (a real ABI
    error or corrupted install must not be mislabeled as a missing
    extra)."""
    return probed == failed or probed.startswith(failed + ".")


def require_extra(module_name: str, *, why: str) -> None:
    """Probe that `module_name` (an extra's underlying package) is
    importable; raise MissingExtraError with the exact install line if not.

    `why` is a short clause naming the capability, e.g. "PII autodetect
    (NER)"; it prefixes the message, and the install-line shape stays fixed
    so scripts can grep for `pip install decoy-cli[`.

    Only a `ModuleNotFoundError` for `module_name` itself (or a leading
    prefix of it, e.g. "google" when "google.cloud.storage" was probed and
    the `google` namespace package is entirely absent) is treated as a
    missing extra; any other `ImportError` -- including a `ModuleNotFoundError`
    for an unrelated transitive import -- is a real defect and propagates
    unclassified.
    """
    try:
        __import__(module_name)
    except ModuleNotFoundError as exc:
        if not exc.name or not _failed_name_is_probed(module_name, exc.name):
            raise
        extra = _match_extra(module_name)
        if extra is None:
            raise
        raise MissingExtraError(
            f"{why} isn't installed. Add it with:  {install_line(extra)}",
            extra=extra,
        ) from exc


# Maps a pipeline source/target `type` discriminator (see
# decoy_engine.config._sources / ._targets) to the module its lazy import
# probes for. Only s3/gcs need this; local `file` sources need nothing.
# cloud type -> (SDK import name, target key field)
_CLOUD_ENDPOINTS: dict[str, tuple[str, str]] = {
    "s3": ("boto3", "key"),
    "gcs": ("google.cloud.storage", "object"),
}
_CLOUD_ENDPOINT_MODULE: dict[str, str] = {t: module for t, (module, _) in _CLOUD_ENDPOINTS.items()}
# The field of a cloud target that names the object, per type.
CLOUD_KEY_FIELD: dict[str, str] = {t: field for t, (_, field) in _CLOUD_ENDPOINTS.items()}
# The source and target `type` values that name a remote endpoint, from the one registry above.
CLOUD_ENDPOINT_TYPES: frozenset[str] = frozenset(_CLOUD_ENDPOINT_MODULE)


# The finding code the gate gives this refusal.
CLOUD_ENDPOINT_UNSUPPORTED = "cloud_endpoint_unsupported"
# The code of a `decoy run` refusal for a model extra that is not installed.
MISSING_EXTRA = "missing_extra"


class UnsupportedCloudEndpointError(SafeMessageError):
    """Experimental: neither `decoy run` nor `decoy.mask()` can read from or write to
    S3/GCS yet: the local I/O helpers both entry points share
    (`_load_sources_from_config` /
    `_load_chunked_sources` in `cli/run/_execute.py`) only handle a `path`-typed source or
    target, and the engine's own S3/GCS connectors are never reached from
    either. Without this check a cloud source/target would be silently
    skipped: the run reports success with the masked output for that table
    never written anywhere. Raised up front, before execution, so the
    failure is loud and typed instead of a false success that drops data."""


def check_cloud_endpoints_supported(config_dict: dict, *, targets: bool = True) -> None:
    """Refuse a pipeline whose `sources`/`targets` declare an s3 or gcs
    endpoint: `decoy run` and `decoy.mask()` cannot execute against one yet
    (see UnsupportedCloudEndpointError). This is separate from
    check_cloud_endpoints below (which only checks the SDK is installed)
    because that check stays useful for a command that validates a config
    without executing it; execution needs both checks, this one first.

    `targets=False` is for a run that never opens a target (the `--rows` preview).
    """
    for endpoint_kind, endpoints in (
        ("source", config_dict.get("sources") or {}),
        ("target", (config_dict.get("targets") or {}) if targets else {}),
    ):
        if not isinstance(endpoints, dict):
            continue
        for table_name, endpoint in endpoints.items():
            endpoint_type = endpoint.get("type") if isinstance(endpoint, dict) else None
            if endpoint_type in _CLOUD_ENDPOINT_MODULE:
                raise UnsupportedCloudEndpointError(
                    _unsupported_endpoint_text(endpoint_type, endpoint_kind, str(table_name))
                )


def _unsupported_endpoint_text(endpoint_type: str, endpoint_kind: str, table: str) -> SafeText:
    """The refusal of a cloud endpoint, naming its type, side and table by the name rule."""
    from decoy_engine.safe_output import SafeText

    from decoy._safe_messages import name_text

    return cast(
        "SafeText",
        SafeText.literal_template(
            "the {type} {kind} '{table}' cannot run through "
            "`decoy run` or `decoy.mask()` yet: cloud sources/targets are not wired "
            "into the CLI's execution path, only local files are. Installing [cloud] "
            "adds the SDK dependency but not I/O support for either; tracked as a "
            "known gap.",
            texts={
                "type": name_text(endpoint_type),
                "kind": name_text(endpoint_kind),
                "table": name_text(table),
            },
        ),
    )


def check_cloud_endpoints(config_dict: dict) -> None:
    """Scan a validated pipeline config's `sources`/`targets` for an s3 or
    gcs entry and, if found, probe for the matching SDK up front -- before
    the engine attempts any network call -- so a missing `[cloud]` extra
    fails with the install line rather than however boto3/google-cloud-
    storage's own absence happens to surface deep in a source/sink fetch.

    No-op when every source/target is local (the common case, and the only
    one a lean `pip install decoy-cli` needs to support).
    """
    for endpoint_kind, endpoints in (
        ("source", config_dict.get("sources") or {}),
        ("target", config_dict.get("targets") or {}),
    ):
        for endpoint in endpoints.values():
            module = _CLOUD_ENDPOINT_MODULE.get(endpoint.get("type"))
            if module is not None:
                require_extra(
                    module,
                    why=f"the {endpoint['type']} {endpoint_kind} connector this pipeline uses",
                )


def check_geo_extra(config_dict: dict) -> None:
    """Probe for h3 when a column generalizes lat/lng cells, before the engine runs.

    The engine's `_require_h3` turns a failed import into a plain `ImportError` with no module
    name, which the run boundary cannot map to an extra. Probing here keeps the missing-module
    identity, so the hint names `pip install decoy-cli[geo]`. Only `type: lat_lng` needs h3;
    every other geo mode runs on the base install.
    """
    tables = config_dict.get("tables") or []
    if not isinstance(tables, list):
        return
    for table in tables:
        columns = table.get("columns") if isinstance(table, dict) else None
        for column in columns if isinstance(columns, list) else ():
            if not isinstance(column, dict) or column.get("strategy") != "geo_generalize":
                continue
            config = column.get("provider_config")
            if isinstance(config, dict) and config.get("type") == "lat_lng":
                require_extra("h3", why="lat/lng generalization")
                return


def translate_ner_unavailable(exc: Exception) -> MissingExtraError | None:
    """Rewrite the engine's NerUnavailableError (text_mask/text_redact
    `ner`, the engine's ensure_ner_available) to point at
    `decoy models install ner` instead of `decoy-engine[ner]` -- correct for
    someone who installed decoy-engine directly, not for a decoy-cli user.

    `compile_plan` (`plan/_checks.py`) catches `NerUnavailableError` at
    plan-compile time and re-raises it wrapped in `PlanCompileError(code=
    exc.code, ...)`, so a config-time NER failure never reaches the CLI as
    a raw `NerUnavailableError` -- it arrives as a `PlanCompileError`
    carrying the same code. Both shapes are checked here.

    Only the "spaCy itself is absent" code is rewritten
    (`ner_spacy_not_installed`); `ner_model_not_installed` means spaCy IS
    present and the fix is `spacy download <model>`, not an extra, so the
    engine's own message is left alone. Returns None for anything else
    (including neither exception type), so the caller treats it as
    unclassified rather than mislabeling it.
    """
    from decoy_engine.detection.ner import NerUnavailableError
    from decoy_engine.plan import PlanCompileError

    if not isinstance(exc, (NerUnavailableError, PlanCompileError)):
        return None
    if getattr(exc, "code", None) != "ner_spacy_not_installed":
        return None
    return MissingExtraError(str(ner_missing_text()), extra="ner")


def ner_missing_text() -> SafeText:
    """The NER missing-extra line as typed text. The one place the line is written.

    `install_line("ner")` is the command it names; a test pins that the two agree.
    """
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "PII autodetect (NER) isn't installed. Add it with:  decoy models install ner"
        ),
    )


def plan_compile_error_fields(exc: Exception, config: object) -> tuple[str, SafeText]:
    """Return the (code, typed text) pair a caller should show for a
    `PlanCompileError`, rewriting the `ner_spacy_not_installed` case to
    point at decoy-cli's own `[ner]` extra via `translate_ner_unavailable`.

    Every command that displays a `PlanCompileError` (`validate`,
    `preflight`, `plan`, `compile`, `unmask`, `vault info`, `subset`; `run`
    calls `translate_ner_unavailable` directly) renders `exc.code`/
    `exc.message` at its own call site. The NER rewrite has to reach all of
    them, so this is the single shared boundary each calls instead of
    duplicating the check. Callers print the result with Rich markup off:
    both the code (often shown as `[code]`) and the rewritten install line
    contain brackets Rich would parse as tags. For any other error the text
    is the registry summary of its own code (`engine_summary`),
    never `exc.message`, which can quote a cell.
    """
    from decoy.cli.gate._plan_text import plan_error_text

    if translate_ner_unavailable(exc) is not None:
        return MISSING_EXTRA, ner_missing_text()
    return exc.code, plan_error_text(exc, config)  # type: ignore[attr-defined]


def refusal_text(exc: Exception, config: object) -> SafeText:
    """The text a command shows for an engine or CLI refusal: `<code>: <typed text>`.

    A `PlanCompileError` goes through `plan_compile_error_fields`, so the `[ner]` rewrite and the
    config place reach every command that shows one; any other error shows its own typed text,
    its catalog summary or its label (`coded_failure`). Never `str(exc)` or `.message`.
    """
    from decoy_engine.plan import PlanCompileError

    from decoy._safe_messages import coded, coded_failure

    if isinstance(exc, PlanCompileError):
        return coded(*plan_compile_error_fields(exc, config))
    return coded_failure(exc)


def refusal_guidance(exc: Exception) -> SafeText | FallbackText | None:
    """The producer's own text for a CLI refusal that holds no typed text, else `None`.

    The config file error prints its first problem and a missing extra prints the command that
    installs it. Any other class prints the one fixed sentence it was raised with
    (`fallback_of`). A class with none shows its label, so a plain message a producer wrote
    cannot carry a value to the terminal. Clipped like every run error line."""
    from decoy_engine.safe_output import SafeText

    from decoy._config_file import ConfigFileError, config_refusal
    from decoy._safe_messages import fallback_of
    from decoy.cli.gate import ERROR_TEXT_CAP

    found: SafeText | FallbackText | None
    if isinstance(exc, ConfigFileError):
        found = config_refusal(exc)["message"]
    elif isinstance(exc, MissingExtraError):
        found = missing_extra_text(exc)
    else:
        found = fallback_of(exc)
    if isinstance(found, SafeText):
        return cast("SafeText", found.clipped(ERROR_TEXT_CAP))
    return found


def translate_missing_extra(exc: ImportError) -> MissingExtraError | None:
    """If `exc` is a ModuleNotFoundError for a known optional-extra module
    (raised lazily from inside the engine, e.g. a pipeline step that
    targets S3/GCS or uses NER), return the friendly MissingExtraError to
    raise instead. Returns None for any other ImportError -- including a
    plain ImportError that isn't a ModuleNotFoundError -- so the caller
    leaves it unclassified rather than mislabeling a real defect as a
    usage error.
    """
    if not isinstance(exc, ModuleNotFoundError):
        return None
    name = exc.name
    if not name:
        return None
    if name == "google":
        # The `google` namespace package itself absent (not just
        # google-cloud-storage): exc.name reports the shell package, which
        # is never a _MODULE_TO_EXTRA key on its own.
        name = "google.cloud"
    extra = _match_extra(name)
    if extra is None:
        return None
    return MissingExtraError(
        "this pipeline needs an optional capability that isn't installed. "
        f"Add it with:  {install_line(extra)}",
        extra=extra,
    )


def secret_slot_problem(raw: dict) -> SafeText | str | None:
    """The refusal for the raw `global_settings` block or `mask_secret_ref`, else None.

    Read before the schema parse: a wrong-type reference would otherwise ride a Pydantic
    validation error that echoes its input into the text.
    """
    from decoy_engine.safe_output import SafeText

    from decoy import _mask_secret
    from decoy._safe_messages import token_text

    settings = raw.get("global_settings")
    if settings is not None and not isinstance(settings, dict):
        return SafeText.literal_template(
            "global_settings must be a mapping (a YAML block of key: value pairs), not a {kind}.",
            texts={"kind": token_text(type(settings).__name__)},
        )
    ref = settings.get("mask_secret_ref") if isinstance(settings, dict) else None
    return None if ref is None else _mask_secret.mask_secret_ref_problem(ref)


# The short-secret refusal also names the reference the user typed (QA-MASK-3), so they know
# which secret to replace. Only a plain `env:NAME` reference is named: a variable name, never
# what it holds. A `file:` reference is left out: a path is not a name, and the sibling
# sentries pin that none prints. Nothing read from the secret or the exception is added.
# Short enough that a pasted secret (64 hex characters or more) never fits.
_ECHOABLE_ENV_REF = re.compile(r"^[Ee][Nn][Vv]:[A-Za-z_][A-Za-z0-9_]{0,47}\Z")


def secret_refusal_text(exc: BaseException, keyed_remedy: str, config_dict: object) -> SafeText:
    """The typed fixed text for a `MaskSecretError`, plus the `env:NAME` ref when the secret is
    short. The name slot takes only the part after `env:`, which `_ECHOABLE_ENV_REF` matched."""
    # Imported here: command registration loads this module, and `decoy upgrade --force` must
    # start even when the engine cannot load.
    from decoy_engine.reasons.runtime import WEAK_MASK_SECRET
    from decoy_engine.safe_output import SafeText

    from decoy._safe_slots import name_slot

    text = _mask_secret_guidance.secret_error_text(exc, keyed_remedy)
    code = getattr(exc, "code", None)
    if not isinstance(code, str) or str.__str__(code) != WEAK_MASK_SECRET:
        return text
    settings = config_dict.get("global_settings") if isinstance(config_dict, dict) else None
    ref = settings.get("mask_secret_ref") if isinstance(settings, dict) else None
    if isinstance(ref, str) and _ECHOABLE_ENV_REF.match(ref):
        return cast(
            "SafeText",
            SafeText.literal_template(
                "{text} Reference: env:{name}.",
                texts={"text": text},
                names={"name": name_slot(ref[len("env:") :])},
            ),
        )
    return text
