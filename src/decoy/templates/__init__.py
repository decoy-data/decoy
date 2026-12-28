"""Starter pipeline templates bundled with the decoy CLI.

Each template is a `.decoy` file and a `.yaml` file of the same name in
this directory. They compile to the same config; a test proves each pair.
The set is exposed via `decoy list templates`, dumped to stdout via
`decoy show template <name>` (`.decoy`, or YAML with `--yaml`) and offered
as a preset by `decoy init`.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources


@dataclass(frozen=True)
class Template:
    name: str
    summary: str
    body: str  # the YAML text
    decoy_body: str  # the `.decoy` text of the same config


# Order is the listing order in `decoy list templates`. Summaries echo into
# the listing table and the `decoy init` preset prompt.
_REGISTRY: tuple[tuple[str, str], ...] = (
    ("minimal", "Bare-bones redaction of name, email and SSN. Runs with no secret."),
    (
        "hipaa",
        "HIPAA identifiers provides example masking rules for 21 patient-data columns. Review your data for additional identifiers listed in 45 CFR 164.514(b)(2). Dates are shifted, not reduced to the year. Ages over 89 are not grouped. Not a Safe Harbor certification.",
    ),
    (
        "pci",
        "PCI DSS card-data masking: PAN via Luhn-valid format-preserving encryption, CVV redacted, deterministic transaction ids.",
    ),
    ("gdpr", "GDPR personal-data masking: name, email, phone, IP address, location."),
    ("generate", "Synthetic-data generation pipeline; no input file required."),
    (
        "generate-healthcare",
        "Synthetic healthcare data: patients, visits and claims, linked by foreign keys.",
    ),
    (
        "generate-banking",
        "Synthetic banking data: customers, accounts and transactions, linked by foreign keys.",
    ),
    (
        "generate-insurance",
        "Synthetic insurance data: policyholders, policies and claims, linked by foreign keys.",
    ),
    (
        "generate-retail",
        "Synthetic retail data: customers, orders and order lines, linked by foreign keys.",
    ),
    (
        "generate-telecom",
        "Synthetic telecom data: subscribers, lines and call records, linked by foreign keys.",
    ),
    (
        "generate-hr",
        "Synthetic HR data: departments, employees and payroll, linked by foreign keys.",
    ),
    # CLI.3 (2026-06-02): graph template removed. V1 `mode: graph` was
    # retired; the V2 graph
    # builder UI emits a `version: 2` PipelineConfig from node settings
    # instead of authoring graph-mode YAML by hand.
)


def list_templates() -> list[Template]:
    """Return every bundled template, in registry order."""
    out: list[Template] = []
    for name, summary in _REGISTRY:
        out.append(_build(name, summary))
    return out


def template_names() -> list[str]:
    """Just the names -- used by tab completion."""
    return [name for name, _ in _REGISTRY]


def get_template(name: str) -> Template | None:
    """Look up a single template by name. None if unknown."""
    for n, summary in _REGISTRY:
        if n == name:
            return _build(n, summary)
    return None


def _build(name: str, summary: str) -> Template:
    return Template(
        name=name, summary=summary, body=_load(name, "yaml"), decoy_body=_load(name, "decoy")
    )


def _load(name: str, suffix: str) -> str:
    """Read one bundled template file (`yaml` or `decoy`) using importlib.resources.

    Going through `resources` keeps templates working when the package
    is installed as a wheel rather than from source.
    """
    return resources.files(__package__).joinpath(f"{name}.{suffix}").read_text(encoding="utf-8")
