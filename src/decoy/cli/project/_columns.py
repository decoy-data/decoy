"""The YAML text `decoy init` writes: scalars, REVIEW comments, the scan scaffold renderer.

Split from `cli/init.py`, which re-imports these names (its tests reach them there).
`render_scaffold` is the one emitter of the scan scaffold: each block goes through
`yaml.safe_dump`, so no value is quoted by hand. Comments sit between the blocks (PyYAML would
drop them) and every name in a comment goes through `comment_text`.
"""

from __future__ import annotations

import json as _json
import re
import textwrap
from collections.abc import Mapping
from typing import Any

import yaml

from decoy.cli._init_inference import Inference

# C0, DEL, C1 and the Unicode line separators: any of them can end a YAML comment line early.
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


class UnsafeNameError(ValueError):
    """A name or note holds a control character. The text is fixed and names nothing."""

    code = "init.unsafe_name"

    def __init__(self) -> None:
        super().__init__("A source, table or column name holds a control character.")


def check_text(*values: object) -> None:
    """Raise `UnsafeNameError` when any text holds a control character."""
    if any(isinstance(v, str) and _CONTROL.search(v) for v in values):
        raise UnsafeNameError


def comment_text(template: str, **names: str) -> str:
    """One comment line: each name is rendered with `json.dumps`, so it cannot start a new line."""
    check_text(*names.values())
    return "# " + template.format(**{k: _json.dumps(v) for k, v in names.items()})


def yaml_scalar(value: object) -> str:
    """A dialect value as a YAML scalar: bools as true/false, text as a JSON-quoted string."""
    return str(value).lower() if isinstance(value, bool) else _json.dumps(value)


def yaml_quote(value: str) -> str:
    """Quote a string for the hand-emitted YAML.

    Single-quoted style matches the bundled templates. Single quotes
    inside the value are escaped by doubling, per the YAML 1.1 spec
    section 5.3.2 (single-quoted scalars).
    """
    escaped = value.replace("'", "''")
    return f"'{escaped}'"


def wrap_review_comment(review: str, indent: str) -> str:
    """Wrap a REVIEW comment to ~80 columns and prefix `# REVIEW: ` to the
    first line, plain `# ` to continuations.

    Indent is the leading whitespace of the surrounding YAML node so
    the comment lines up with the entry it annotates.
    """
    import textwrap

    width = max(40, 80 - len(indent) - len("# REVIEW: "))
    lines = textwrap.wrap(review, width=width) or [""]
    out = [f"{indent}# REVIEW: {lines[0]}"]
    for cont in lines[1:]:
        out.append(f"{indent}#   {cont}")
    return "\n".join(out)


# Strategies that raise `<strategy>_requires_namespace` at RUNTIME
# (execution/_strategies/*.py) when `ColumnConfig.namespace` is None.
# `ColumnConfig.namespace` defaults to None and there is no compile-time
# check, so a scaffold omitting `namespace:` for one of these passes
# `decoy validate config` / `PipelineConfig.model_validate` cleanly and
# then fails `decoy run` with exit 3. hash/fpe/date_shift are the
# strategies this scaffolder currently emits; shuffle/categorical/
# bucket_perturb/code_set are included for completeness/future-proofing
# even though today's `_INFERENCE_TABLE` never picks them.
_NAMESPACE_REQUIRED_STRATEGIES: frozenset[str] = frozenset(
    {"hash", "fpe", "date_shift", "shuffle", "categorical", "bucket_perturb", "code_set"}
)


def emit_column_yaml(name: str, inference: Inference, indent: str = "      ") -> str:
    """Emit one column block: REVIEW comment + `- name: ...` body.

    The shape matches engine `ColumnConfig` (decoy_engine.config._tables):
    columns under tables[].columns carry name + strategy + (provider for
    faker) + namespace (required for hash/fpe/date_shift/shuffle/
    categorical/bucket_perturb/code_set -- see
    `_NAMESPACE_REQUIRED_STRATEGIES`) + (provider_config for date_shift /
    truncate / fpe -- ColumnConfig has no `params` field; extra="forbid"
    rejects one). date_shift reads provider_config['min_days'] /
    ['max_days'] (_strategies/_date_shift.py); truncate reads
    provider_config['length'] (_strategies/_truncate.py -- 'keep' there is
    a 'head'/'tail' direction flag, not a character count); fpe reads
    provider_config['charset'] / ['validate_luhn']
    (_strategies/_fpe.py) -- the scaffold emits charset: digits +
    validate_luhn: true so masked PANs stay Luhn-valid, matching the
    bundled PCI template (templates/pci.yaml).

    Namespace value: the column name (`namespace: <name>`), verified to
    validate and run. REVIEW: columns that SHARE a namespace mask
    consistently (same source value -> same masked value across those
    columns); the per-column default here gives every column its own
    namespace, which is safe but does not give cross-column coherence
    (e.g. two columns that both hold the same customer id). Edit the
    namespace value by hand if you need that.
    """
    lines = [wrap_review_comment(inference.review, indent)]
    lines.append(f"{indent}- name: {name}")
    body_indent = indent + "  "
    lines.append(f"{body_indent}strategy: {inference.strategy}")
    if inference.strategy == "faker" and inference.provider:
        lines.append(f"{body_indent}provider: {inference.provider}")
    if inference.strategy in _NAMESPACE_REQUIRED_STRATEGIES:
        lines.append(f"{body_indent}namespace: {name}")
    if inference.strategy == "date_shift":
        lines.append(f"{body_indent}provider_config:")
        lines.append(f"{body_indent}  min_days: -365")
        lines.append(f"{body_indent}  max_days: 365")
        if inference.date_format:
            lines.append(f"{body_indent}  date_format: {_json.dumps(inference.date_format)}")
    elif inference.strategy == "truncate":
        lines.append(f"{body_indent}provider_config:")
        lines.append(f"{body_indent}  length: 3")
    elif inference.strategy == "fpe":
        lines.append(f"{body_indent}provider_config:")
        lines.append(f"{body_indent}  charset: digits")
        lines.append(f"{body_indent}  validate_luhn: true")
    if inference.deterministic:
        lines.append(f"{body_indent}deterministic: true")
    return "\n".join(lines)


def _dump(data: Mapping[str, Any] | list[Mapping[str, Any]], indent: int = 0) -> str:
    text = yaml.safe_dump(data, sort_keys=False, default_flow_style=False, width=10_000)
    return textwrap.indent(text, " " * indent)


def _check_names(config: Mapping[str, Any]) -> None:
    """Every name and path the scaffold prints. Dialect values (a tab delimiter) are not names."""
    for block in ("sources", "targets"):
        for name, entry in config[block].items():
            check_text(name, entry.get("path"))
    for table in config["tables"]:
        check_text(table["name"], *(c["name"] for c in table["columns"]))


def render_scaffold(
    config: Mapping[str, Any], notes: Mapping[tuple[str, str], str], *, header: str
) -> str:
    """The scan scaffold YAML: `header` comment lines, then each block of `config` in order.

    A column entry is preceded by its `# REVIEW:` note, a table by its `(table, "")` note.
    Raises `UnsafeNameError` when any name, value or note holds a control character.
    """
    _check_names(config)
    for note in notes.values():
        check_text(note)
    out = [header, "\n", _dump({"version": config["version"]}), "\n"]
    out += [_dump({"global_settings": config["global_settings"]}), "\n"]
    out += [_dump({"sources": config["sources"]}), "\n", "tables:\n"]
    for table in config["tables"]:
        name = table["name"]
        if (name, "") in notes:
            out.append(wrap_review_comment(notes[(name, "")], "  ") + "\n")
        out.append("  - " + _dump({"name": name}).lstrip())
        out.append("    columns:\n")
        for entry in table["columns"]:
            review = notes.get((name, entry["name"]))
            if review:
                out.append(wrap_review_comment(review, "      ") + "\n")
            out.append(_dump([dict(entry)], 6))
    out.append("\n")
    if config.get("relationships"):
        out += [_dump({"relationships": config["relationships"]}), "\n"]
    out.append(_dump({"targets": config["targets"]}))
    return "".join(out)
