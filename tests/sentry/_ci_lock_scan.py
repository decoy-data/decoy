"""Scanner behind the CI lock-install sentry (CI-L1a): what a hosted CLI job may install, and how.

Mirror of the engine's tests/sentry/_ci_lock_scan.py (CI-E1); the tests are in
test_ci_lock_installs.py and the policy is ci/install-policy.toml.
The shell parsing (command splitting, basename and option normalisation, pip install arguments,
uv run checks) is not here: it lives in ci_scan/_shell_tokens.py, one byte-identical file the engine
adopts too, so the two scanners parse alike. Differences from the engine scanner, each
deliberate, and every rule the CLI drops is listed with its reason:
- CLI policy in ci/install-policy.toml: three lock files, a per-job install route, engine spec and
  the drift-canary event only at registered sites, release binaries only through
  scripts/dev/fetch_ci_binary.py with a checked sha256.
- Dropped, stricter in the CLI: the wheel-variable rule (`pip install "$WHEEL"` is a finding here),
  pinned-tool allowance (uvx, `uv tool` and pipx fetches are all findings), `uv lock --check` and
  `uv sync --frozen` (every uv sync or lock is a finding; bootstrap.sh owns the install).
- Dropped, retired (2026-12-13): the certified-profile install gates (certified-engine-wheel,
  certified-closure) and the `certified` engine site, with requirements-certified.txt. The DP
  bundle check replaces that job.
- Dropped, no such job in the CLI: pip-audit matrix rules, pyarrow parity-smoke, the Mac gate
  exemption, and the CodSpeed `with.run` step text.
- Replaced: the inline-lock-parsing target (`requirements-dev.lock` and the other registered lock
  files instead of `uv.lock`) and the write-scope allowlist (policy `write_scope`).
- Discovery is bounded to .github/workflows and .github/actions. Customer templates under
  integrations/ are shipped product and are never scanned.
Order is checked by step index, not data flow.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

import yaml
from packaging.requirements import InvalidRequirement, Requirement
from packaging.version import InvalidVersion, Version
from tests.sentry.ci_scan._shell_tokens import (
    _PIP_GLOBAL_VALUE,
    EXACT_PIN,
    InstallArgs,
    _skip_options,
    base,
    code_lines,
    commands,
    env_mapping_index_names,
    index_env_names,
    is_pip,
    parse_install_args,
    pip_install_args,
    tool_fetch,
    uv_run_findings,
    uv_subcommands,
)

ROOT = Path(__file__).resolve().parents[2]
POLICY_FILE = ROOT / "ci" / "install-policy.toml"
LOCK_ENV_USES = "./.github/actions/lock-env"
SETUP_UV_USES = "./.github/actions/setup-uv"
VERSION = re.compile(r"\d+\.\d+\.\d+")
SETUP_UV_SHA = re.compile(r"astral-sh/setup-uv@[0-9a-f]{40}")
LOCAL_WHEEL = re.compile(r"(\./)?dist/[^/\s]+\.whl")
FETCH_SCRIPT = "fetch_ci_binary.py"
# uv subcommands that resolve or edit outside the lock.
UV_REFRESH = {"sync", "add", "remove", "lock", "pip sync"}
ENGINE_URL = re.compile(r"git\+https://[^\s\"']*decoy-engine@[^\s\"']+")
ENV_NAMES = ("UV_PROJECT_ENVIRONMENT", "DECOY_VENV", "DECOY_PYTHON")
_HIDES = re.compile(r"\|\|\s*(true|:|exit(\s+0)?)\b|\bset\s+(\+e\b|\+o\s+errexit)|\bexit\s+0\b")
_RUFF = re.compile(r"\bruff(\[[^\]]*\])?==|\buvx?\b[^\n]*\bruff\b")
# Lock key in the policy -> the install gate `-r <that file>` provides. Every release_* lock
# (the build tools and each bundle target) provides release-locks; see requirement_gates.
REQ_GATES = {
    "ci_tools": "ci-tools",
}
# The release locks under [locks]: one per bundle target, plus the build tools.
RELEASE_LOCK_PREFIX = "release_"
RELEASE_PLATFORM = {
    "release_linux_x86_64": "x86_64-unknown-linux-gnu",
    "release_linux_aarch64": "aarch64-unknown-linux-gnu",
    "release_macos_arm64": "aarch64-apple-darwin",
}
# `pip download` options that take a value and name no package.
_DOWNLOAD_VALUE = {"-d", "--dest", "--platform", "--python-version", "--implementation", "--abi"}
OWN_PACKAGES = {"decoy-engine", "decoy-cli", "decoy-engine-native"}
CERT_KINDS = {"drift-canary": "drift-canary"}


def load_policy(path: Path = POLICY_FILE) -> dict[str, Any]:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _is_consumer(cmd: list[str], consumers: list[str]) -> bool:
    if pip_install_args(cmd) is not None or FETCH_SCRIPT in map(base, cmd):
        return False
    return any(base(t) in consumers or t.endswith(tuple(consumers)) for t in cmd)


def requirement_gates(locks: dict[str, str]) -> dict[str, str]:
    """Registered lock file -> the install gate that `-r <file>` provides."""
    gates = {locks[k]: g for k, g in REQ_GATES.items()}
    gates.update(
        {v: "release-locks" for k, v in locks.items() if k.startswith(RELEASE_LOCK_PREFIX)}
    )
    return gates


def classify_install(args: list[str], policy: dict[str, Any]) -> tuple[str | None, list[str]]:
    """The gate one pip install provides (constrained-wheel, drift-canary, ci-tools,
    release-locks, or None for a constrained tool install) and its findings."""
    locks = policy["locks"]
    dev = locks["dev"]
    parsed = parse_install_args(args)
    cons, reqs, flags = parsed.constraints, parsed.requirements, parsed.flags
    found = [f"package index override ({o})" for o in parsed.index_overrides]
    found += [f"project install by pip (-e {e})" for e in parsed.editables]
    wheels = engines = 0
    bare = False
    for arg in parsed.positionals:
        if ENGINE_URL.fullmatch(arg):
            engines += 1
        elif LOCAL_WHEEL.fullmatch(arg):
            wheels += 1
        elif arg.startswith((".", "/", "$", "~")) or ("/" in arg and "==" not in arg):
            found.append(f"project install by pip ({arg})")
        elif not EXACT_PIN.fullmatch(arg):
            found.append(f"requirement is not an exact == pin ({arg})")
        else:
            bare = True
    nodeps = "--no-deps" in flags
    if "--no-binary" in parsed.values or "--no-binary" in flags:
        found.append("source builds (--no-binary) resolve unpinned build dependencies")
    found += [f"unregistered constraint file ({c})" for c in cons if c != dev]
    closures = requirement_gates(locks)
    found += [f"unregistered requirements file ({r})" for r in reqs if r not in closures]
    gate: str | None = None
    exact_pair = engines == 1 and wheels == 1 and not bare and not (cons or reqs)
    if len(reqs) == 1 and reqs[0] in closures and not (cons or wheels or engines or bare):
        gate = closures[reqs[0]]
        if gate == "ci-tools" and "--require-hashes" not in flags:
            found.append("the ci-tools lock must be installed with --require-hashes")
        if gate == "ci-tools" and parsed.values.get("--only-binary") != [":all:"]:
            found.append("the ci-tools lock must be installed with --only-binary :all:")
        if gate == "release-locks":
            found += _release_flag_findings(parsed)
    elif exact_pair:
        gate = "drift-canary"
    elif engines:
        found.append("engine spec outside the exact engine-plus-wheel canary install")
    elif cons == [dev] and not reqs:
        gate = "constrained-wheel" if wheels else None
    else:
        found.append(f"install without -c {dev}")
    if nodeps and gate != "release-locks":
        found.append("--no-deps outside a release-lock install")
    return gate, found


def _release_flag_findings(parsed: InstallArgs) -> list[str]:
    """What every use of a release lock must carry: hashes, wheels only, no dependency resolution."""
    found = []
    flags, values = parsed.flags, parsed.values
    if "--require-hashes" not in flags:
        found.append("a release lock must be used with --require-hashes")
    if values.get("--only-binary") != [":all:"] and "--only-binary=:all:" not in flags:
        found.append("a release lock must be used with --only-binary :all:")
    if "--no-deps" not in flags:
        found.append("a release lock must be used with --no-deps")
    if "--dry-run" in flags:
        found.append("a release lock must not be used with --dry-run (nothing is installed)")
    if (
        "--no-binary" in values
        or "--no-binary" in flags
        or any(f.startswith("--no-binary") for f in flags)
    ):
        found.append("source builds (--no-binary) resolve unpinned build dependencies")
    found += [f"package index override ({o})" for o in parsed.index_overrides]
    found += [f"constraint file ({c}) beside a release lock" for c in parsed.constraints]
    found += [f"positional requirement ({p}) beside a release lock" for p in parsed.positionals]
    found += [f"project install by pip (-e {e})" for e in parsed.editables]
    return found


_SHAPE_FLAGS = {"--require-hashes", "--no-deps"}
_SHAPE_DOWNLOAD_VALUES = {
    "-d",
    "--dest",
    "--platform",
    "--python-version",
    "--implementation",
    "--abi",
}
_PYTHON = re.compile(r"python[0-9.]*")
# `lock-env` makes a venv with no pip, so a release job installs the build lock with uv, into that
# venv and nothing else. `commands()` reduces the interpreter path to `python`, so the exact path
# is read from the step's own text.
_UV_INSTALL = 'uv pip install --python "$DECOY_VENV/bin/python" '
_UV_HEAD = ["uv", "pip", "install", "--python", "python"]


def _shape_option(
    rest: list[str], k: int, verb: str, registered: set[str]
) -> tuple[str, int] | None:
    """The allowed option at rest[k] as (name, tokens used), or None when it is not allowed."""
    tok, nxt = rest[k], rest[k + 1 : k + 2]
    if tok in _SHAPE_FLAGS:
        return tok, 1
    if tok == "--only-binary=:all:":
        return "--only-binary", 1
    if tok == "--only-binary" and nxt == [":all:"]:
        return tok, 2
    if tok in {"-r", "--requirement"} and nxt and nxt[0] in registered:
        return "-r", 2
    if verb == "download" and tok in _SHAPE_DOWNLOAD_VALUES and nxt and not nxt[0].startswith("-"):
        return tok, 2
    return None


def release_command_shape(cmd: list[str], registered: set[str], text: str = "") -> str | None:
    """`install` or `download` when `cmd` is exactly one allowed release-lock command, else None.
    An allowlist, not a parser of every pip option: `pip|python -m pip`, the verb straight after,
    then only --require-hashes, --no-deps, --only-binary :all:, (download only) -d/--platform/
    --python-version/--implementation/--abi with a value, and one `-r <registered lock>`. Each at
    most once. Any global option, extra word or other flag makes the command not allowed. The one
    other form is `install` through `_UV_INSTALL`, when the step's ``text`` starts with it."""
    if cmd[: len(_UV_HEAD)] == _UV_HEAD and text.startswith(_UV_INSTALL):
        i = 2
    elif len(cmd) > 3 and _PYTHON.fullmatch(base(cmd[0])) and cmd[1:3] == ["-m", "pip"]:
        i = 3
    elif cmd and is_pip(base(cmd[0])):
        i = 1
    else:
        return None
    if i >= len(cmd) or cmd[i] not in {"install", "download"}:
        return None
    verb, rest, seen, k = cmd[i], cmd[i + 1 :], [], 0
    if cmd[: len(_UV_HEAD)] == _UV_HEAD:
        rest = cmd[len(_UV_HEAD) :]
    while k < len(rest):
        used = _shape_option(rest, k, verb, registered)
        if used is None or used[0] in seen:
            return None
        seen.append(used[0])
        k += used[1]
    return verb if {"--require-hashes", "--no-deps", "--only-binary", "-r"} <= set(seen) else None


def _mentions_release_lock(cmd: list[str], policy: dict[str, Any]) -> bool:
    """Any step command that names a release lock or runs `pip ... download` must then be exactly
    an allowed shape; this is what keeps unknown pip option forms from slipping past."""
    locks = [v for k, v in policy["locks"].items() if k.startswith(RELEASE_LOCK_PREFIX)]
    if any(lock in tok for tok in cmd for lock in locks):
        return True
    pip_at = [i for i, t in enumerate(cmd) if is_pip(base(t))]
    return bool(pip_at) and "download" in cmd[pip_at[0] + 1 :]


def _mask_findings(step: dict[str, Any], job: dict[str, Any]) -> list[str]:
    """Why a step or job that supplies release-locks could pass while the install did not run or
    failed: any continue-on-error value, an `if:`, or a run text that is not one command."""
    found = []
    for where, node in (("step", step), ("job", job)):
        if node.get("continue-on-error") not in (None, False, "false"):
            found.append(
                f"continue-on-error on the {where} that supplies release-locks keeps the gate"
                " after a failure"
            )
        if node.get("if") is not None:
            found.append(f"an if: on the {where} that supplies release-locks can skip the install")
    text = str(step.get("run", ""))
    one_line = " ".join(code_lines(text))
    if len(commands(text)) != 1 or re.search(r"[;&|`]|\$\(", one_line) or _HIDES.search(text):
        found.append("the step that supplies release-locks must run exactly one allowed command")
    return found


def _pip_download_args(cmd: list[str]) -> list[str] | None:
    """Arguments after `pip download`, with pip's global options (`pip -q download`) skipped the
    way pip_install_args skips them before `install`; None when `cmd` is not a download."""
    for i, tok in enumerate(cmd):
        if not is_pip(tok):
            continue
        rest = cmd[i + 1 :]
        j = _skip_options(rest, 0, _PIP_GLOBAL_VALUE)
        if j < len(rest) and rest[j] == "download":
            return rest[j + 1 :]
    return None


def release_download_gate(cmd: list[str], policy: dict[str, Any]) -> tuple[str | None, list[str]]:
    """The `release-locks` gate one `pip download` provides, or (None, []) when `cmd` is not one.
    The core scanner only parses `pip install`, so the verb is read here; the arguments are then
    sorted by the same shared parser."""
    rest = _pip_download_args(cmd)
    if rest is None:
        return None, []
    kept: list[str] = []
    skip = False
    for arg in rest:
        if skip:
            skip = False
        elif arg in _DOWNLOAD_VALUE:
            skip = True
        else:
            kept.append(arg)
    parsed = parse_install_args(kept)
    registered = {v for k, v in policy["locks"].items() if k.startswith(RELEASE_LOCK_PREFIX)}
    found = _release_flag_findings(parsed)
    found += [
        f"unregistered requirements file ({r})" for r in parsed.requirements if r not in registered
    ]
    if len(parsed.requirements) != 1 or parsed.requirements[0] not in registered:
        found.append("pip download needs exactly one registered release lock")
    return "release-locks", found


_SHA256 = re.compile(r"sha256:[0-9a-f]{64}")
_COMMENT = re.compile(r"(^|\s+)#.*$")


def lock_logical_lines(text: str) -> list[str]:
    """pip's logical requirement lines: backslash continuations joined, comments dropped."""
    out: list[str] = []
    pending = ""
    for raw in text.splitlines():
        if raw.lstrip().startswith("#"):
            if pending:
                out.append(pending)
                pending = ""
            continue
        line = raw.rstrip()
        if line.endswith("\\"):
            pending += line[:-1] + " "
            continue
        out.append(pending + line)
        pending = ""
    if pending:
        out.append(pending)
    return [m for ln in out if (m := _COMMENT.sub("", ln).strip())]


def _lock_entry_findings(line: str) -> list[str]:
    """One logical requirement of a release lock: exactly one `==` with a valid version, at least
    one hash and every hash a full sha256 digest, and not one of our own packages."""
    label = re.split(r"[\s=\[@;<>~!]", line, maxsplit=1)[0] or line
    if line.startswith("-"):
        return [f"{label}: an option line is not a requirement"]
    req_text, *hashes = re.split(r"\s+--hash=", line)
    hashes = [h.strip() for h in hashes]
    try:
        req = Requirement(req_text)
    except InvalidRequirement:
        return [f"{label} is not an exact pin (not a valid requirement)"]
    found = []
    specs = list(req.specifier)
    try:
        exact = len(specs) == 1 and specs[0].operator == "==" and bool(Version(specs[0].version))
    except InvalidVersion:
        exact = False
    if req.url or not exact:
        found.append(f"{req.name} is not an exact pin")
    if not hashes:
        found.append(f"{req.name} has no hash")
    found += [
        f"{req.name} has a hash that is not a full sha256 digest"
        for h in hashes
        if not _SHA256.fullmatch(h)
    ]
    if re.sub(r"[-_.]+", "-", req.name.lower()) in OWN_PACKAGES:
        found.append(f"{req.name} is one of our own packages")
    return found


def release_lock_findings(root: Path, policy: dict[str, Any]) -> list[str]:
    """Each registered release lock exists, pins every package exactly with hashes, names its
    platform, and leaves out our own packages; no other lock file sits beside them."""
    found: list[str] = []
    registered = {k: v for k, v in policy["locks"].items() if k.startswith(RELEASE_LOCK_PREFIX)}
    for key, rel in registered.items():
        path = root / rel
        if not path.is_file():
            found.append(f"{key}: {rel} is missing")
            continue
        text = path.read_text(encoding="utf-8")
        if platform := RELEASE_PLATFORM.get(key):
            if f"--python-platform {platform}" not in text:
                found.append(f"{key}: the lock header does not name --python-platform {platform}")
        for entry in lock_logical_lines(text):
            found += [f"{key}: {m}" for m in _lock_entry_findings(entry)]
    folder = {(root / r).parent for r in registered.values()}
    for directory in folder:
        for stray in sorted(directory.glob("*.lock")):
            if stray.relative_to(root).as_posix() not in registered.values():
                found.append(
                    f"{stray.relative_to(root).as_posix()} is not registered under [locks]"
                )
    return found


def _is_site(policy: dict[str, Any], name: str, job: str, step: dict[str, Any], kind: str) -> bool:
    key = (name, job, str(step.get("name", "")), kind)
    return any(
        (s["workflow"], s["job"], s["step"], s["kind"]) == key for s in policy["engine_site"]
    )


def canary_event(policy: dict[str, Any], name: str, job: str) -> str | None:
    """The event the job's registered drift canary runs on; the policy is the only source."""
    return next(
        (
            s.get("event")
            for s in policy["engine_site"]
            if s["kind"] == "drift-canary" and (s["workflow"], s["job"]) == (name, job)
        ),
        None,
    )


def _event_if(event: str | None, op: str) -> str:
    return f"github.event_name {op} '{event}'"


def _release_command(
    cmd: list[str], policy: dict[str, Any], text: str
) -> tuple[bool, list[str], list[str]]:
    """One command's release-lock handling: (handled, findings, gates). A command that names a
    release lock or runs `pip download` but is not an allowed shape is a finding and provides
    no gate; a `pip download` or such an install needs nothing further from the generic path."""
    registered = {v for k, v in policy["locks"].items() if k.startswith(RELEASE_LOCK_PREFIX)}
    # The uv form installs the build tools only, so it may name no other release lock.
    if cmd[: len(_UV_HEAD)] == _UV_HEAD:
        registered = {policy["locks"]["release_build"]}
    shape = release_command_shape(cmd, registered, " ".join(code_lines(text)))
    bad = _mentions_release_lock(cmd, policy) and not shape
    out = ["a release-lock command is not one of the allowed pip command shapes"] if bad else []
    gate, found = release_download_gate(cmd, policy)
    if gate:
        return True, out + found, [] if bad else [gate]
    args = pip_install_args(cmd)
    if bad and args is not None:
        install_gate, install_found = classify_install(args, policy)
        keep = [install_gate] if install_gate and install_gate != "release-locks" else []
        return True, out + install_found, keep
    return False, out, []


def _step_findings(
    name: str, job: str, step: dict[str, Any], ctx: dict[str, Any]
) -> tuple[list[str], list[str]]:
    """Findings that need only one step, and the install gates the step provides."""
    policy, route = ctx["policy"], ctx["route"]
    text, out, gates = str(step.get("run", "")), [], []
    if ctx["role"] == "workflow" and (
        re.search(rf"({'|'.join(ENV_NAMES)})=.*GITHUB_ENV", text)
        or any(n in (step.get("env") or {}) for n in ENV_NAMES)
    ):
        out.append(f"copies the venv env block; use {LOCK_ENV_USES}")
    literal = ENGINE_URL.search(text)
    if literal and not any(_is_site(policy, name, job, step, k) for k in CERT_KINDS.values()):
        out.append("engine spec literal outside the registered install sites")
    if _RUFF.search(text):
        out.append(f"ruff must come from {LOCK_ENV_USES}, not a literal pin or uvx")
    out += [
        f"index environment variable ({n}) in env" for n in env_mapping_index_names(step.get("env"))
    ]
    for cmd in commands(text):
        out += uv_run_findings(cmd, frozen_env=ctx["frozen"])
        out += [f"index environment variable ({n})" for n in index_env_names(cmd)]
        if refresh := [sub for sub in uv_subcommands(cmd) if sub in UV_REFRESH]:
            out.append(f"uv {refresh[0]} re-resolves outside the lock")
        if fetch := tool_fetch(cmd):
            out.append(f"{fetch[0]} fetches a tool from the index; use the lock")
        if any(base(t) in {"curl", "wget"} for t in cmd):
            out.append(f"downloads must go through {FETCH_SCRIPT} (sha256-checked)")
        if FETCH_SCRIPT in map(base, cmd):
            gates.append("tool-binary")
            tool = cmd[list(map(base, cmd)).index(FETCH_SCRIPT) + 1 :][:1]
            if not tool or tool[0] not in {t["name"] for t in policy.get("binary_tool", [])}:
                out.append(f"{FETCH_SCRIPT} names a tool the policy does not register")
        handled, rel_out, rel_gates = _release_command(cmd, policy, text)
        out += rel_out
        gates += rel_gates
        if handled:
            continue
        args = pip_install_args(cmd)
        if args is None:
            if any(lk in tok for tok in cmd for lk in policy["locks"].values()):
                out.append("inline lock parsing; use scripts/dev/lock_version.sh")
            if ctx["role"] == "workflow" and any(base(t) == "bootstrap.sh" for t in cmd):
                out.append(f"installs outside {LOCK_ENV_USES}")
            continue
        gate, found = classify_install(args, policy)
        out += found
        if gate:
            gates.append(gate)
        if gate in CERT_KINDS and not _is_site(policy, name, job, step, CERT_KINDS[gate]):
            out.append(f"{gate} install is not a registered engine site")
        event = canary_event(policy, name, job)
        want = {"drift-canary": "==", "constrained-wheel": "!="}.get(gate or "")
        if want and (gate == "drift-canary" or "drift-canary" in route):
            if event is None or step.get("if") != _event_if(event, want):
                out.append(f"the {gate} install must run under `{_event_if(event, want)}`")
    if "release-locks" in gates and (masks := _mask_findings(step, ctx["job_node"])):
        out += masks
        gates = [g for g in gates if g != "release-locks"]
    return [f"{job}: {m}" for m in out], gates


def scan_workflow(
    wf: dict[str, Any],
    *,
    policy: dict[str, Any] | None = None,
    role: str = "workflow",
    name: str = "",
) -> list[str]:
    """Every lock-install violation in one parsed workflow or action, as `job: message` strings.

    `role` is "lock-env" or "setup-uv" for that action itself; `name` is the workflow file name
    (or `actions/<dir>`), which keys the routes and engine sites in the policy."""
    policy = load_policy() if policy is None else policy
    findings: list[str] = []
    if role == "workflow" and any(n in (wf.get("env") or {}) for n in ENV_NAMES):
        findings.append("workflow: copies the venv env block; use " + LOCK_ENV_USES)
    findings += [
        f"workflow: index environment variable ({n}) in env"
        for n in env_mapping_index_names(wf.get("env"))
    ]
    for job_name, job in (wf.get("jobs") or {}).items():
        steps = job.get("steps") or []
        entry = next(
            (r for r in policy["route"] if (r["workflow"], r["job"]) == (name, job_name)), None
        )
        route = entry["gates"] if entry else []
        frozen = any(
            str((e or {}).get("UV_FROZEN")) == "1" for e in (wf.get("env"), job.get("env"))
        )
        ctx = {"policy": policy, "role": role, "route": route, "frozen": frozen, "job_node": job}
        gate_at: dict[str, int] = {}
        installs = consumer_seen = False
        uses = [str(s.get("uses", "")) for s in steps]
        findings += [
            f"{job_name}: index environment variable ({n}) in env"
            for n in env_mapping_index_names(job.get("env"))
        ]
        if role == "workflow" and any(n in (job.get("env") or {}) for n in ENV_NAMES):
            findings.append(f"{job_name}: copies the venv env block; use {LOCK_ENV_USES}")
        for index, step in enumerate(steps):
            if uses[index] == LOCK_ENV_USES:
                gate_at.setdefault("lock-env", index)
            found, gates = _step_findings(name, job_name, step, ctx)
            findings += found
            for gate in gates:
                gate_at.setdefault(gate, index)
            cmds = commands(str(step.get("run", "")))
            installs = installs or bool(gates) or any(pip_install_args(c) is not None for c in cmds)
            if role == "workflow" and not {LOCK_ENV_USES, SETUP_UV_USES} & set(uses):
                if any(t in {"uv", "uvx"} for c in cmds for t in c):
                    findings.append(f"{job_name}: runs uv without the setup-uv or lock-env action")
            if not any(_is_consumer(c, policy["consumers"]) for c in cmds):
                continue
            consumer_seen = True
            if not route:
                findings.append(
                    f"{job_name}: consumer step {index} but no install route in the policy"
                )
            findings += [
                f"{job_name}: step {index} runs a consumer before {g}"
                for g in route
                if g not in gate_at or gate_at[g] >= index
            ]
            if step.get("continue-on-error") not in (None, False, "false") or _HIDES.search(
                str(step.get("run", ""))
            ):
                findings.append(f"{job_name}: step {index} can hide a consumer failure")
        if consumer_seen and job.get("continue-on-error") not in (None, False, "false"):
            findings.append(f"{job_name}: job-level continue-on-error can hide a consumer failure")
        if installs and not route:
            findings.append(f"{job_name}: installs packages but has no route in the policy")
        order = [gate_at[g] for g in route if g in gate_at]
        if order != sorted(order):
            findings.append(f"{job_name}: install gates run out of the registered order")
        for step in steps:
            ref = str(step.get("uses", ""))
            if not ref.startswith("astral-sh/setup-uv"):
                continue
            if not VERSION.fullmatch(str((step.get("with") or {}).get("version", ""))):
                findings.append(f"{job_name}: setup-uv version is not an exact x.y.z")
            if not SETUP_UV_SHA.fullmatch(ref):
                findings.append(f"{job_name}: setup-uv is not pinned to a commit SHA")
            if role != "setup-uv":
                findings.append(f"{job_name}: raw setup-uv; use {SETUP_UV_USES}")
    return sorted(set(findings))


def real_files(root: Path = ROOT) -> dict[str, tuple[dict[str, Any], str]]:
    """Every workflow and composite action under .github, found by walking: name -> (doc, role)."""
    files: dict[str, tuple[dict[str, Any], str]] = {}
    for p in sorted((root / ".github" / "workflows").glob("*.y*ml")):
        files[p.name] = (yaml.safe_load(p.read_text(encoding="utf-8")), "workflow")
    for p in sorted((root / ".github" / "actions").glob("**/action.y*ml")):
        steps = (yaml.safe_load(p.read_text(encoding="utf-8")).get("runs") or {}).get("steps") or []
        role = p.parent.name if p.parent.name in {"lock-env", "setup-uv"} else "workflow"
        files[f"actions/{p.parent.name}"] = ({"jobs": {p.parent.name: {"steps": steps}}}, role)
    return files


def scan_repo(root: Path = ROOT, policy: dict[str, Any] | None = None) -> dict[str, list[str]]:
    policy = load_policy(root / "ci" / "install-policy.toml") if policy is None else policy
    scanned = {
        n: scan_workflow(d, policy=policy, role=r, name=n) for n, (d, r) in real_files(root).items()
    }
    return {n: found for n, found in scanned.items() if found}


def engine_literals(root: Path = ROOT) -> list[tuple[str, str, str, str]]:
    """(file, job, step name, spec) for every engine spec literal in any scanned step."""
    return [
        (n, j, str(s.get("name", "")), m)
        for n, (d, _) in real_files(root).items()
        for j, job in (d.get("jobs") or {}).items()
        for s in job.get("steps") or []
        for m in ENGINE_URL.findall(str(s.get("run", "")))
    ]


def policy_findings(policy: dict[str, Any]) -> list[str]:
    """Every engine site, binary tool and write scope names a reason; a drift canary also names its event and
    no other site does. That is what makes each one a decision."""
    found = [
        f"{t} {e.get('workflow') or e.get('name')}/{e.get('job', '')} has no reason"
        for t in ("engine_site", "write_scope", "binary_tool")
        for e in policy.get(t, [])
        if not str(e.get("reason", "")).strip()
    ]
    for site in policy.get("engine_site", []):
        where = f"engine_site {site.get('workflow')}/{site.get('job')}"
        if site.get("kind") not in set(CERT_KINDS.values()):
            found.append(f"{where} has unknown kind {site.get('kind')!r}")
        if (site.get("kind") == "drift-canary") != bool(str(site.get("event", "")).strip()):
            found.append(f"{where}: only a drift-canary names an event, and it must")
    for tool in policy.get("binary_tool", []):
        where = f"binary_tool {tool.get('name')}"
        if not re.fullmatch(r"[0-9a-f]{64}", str(tool.get("sha256", ""))):
            found.append(f"{where}: sha256 is not 64 lowercase hex digits")
        if not (
            str(tool.get("url", "")).startswith("https://")
            and str(tool.get("version", "x")) in str(tool.get("url", ""))
        ):
            found.append(f"{where}: url is not https or does not name the version")
    return found


def permission_findings(name: str, wf: dict[str, Any], policy: dict[str, Any]) -> list[str]:
    """A workflow declares top-level permissions, and only registered places hold write scopes."""
    allow = {(w["workflow"], w["job"]): set(w["scopes"]) for w in policy["write_scope"]}
    places = {"": wf.get("permissions")} | {
        j: job["permissions"] for j, job in (wf.get("jobs") or {}).items() if "permissions" in job
    }
    findings = []
    if not isinstance(places[""], dict):
        findings.append(f"{name}: no top-level permissions mapping (got {places['']!r})")
    for place, perms in places.items():
        if not isinstance(perms, dict):
            findings += [f"{name} {place}: permissions is not a mapping"] if place else []
            continue
        extra = {k for k, v in perms.items() if str(v) not in {"read", "none"}}
        if extra - allow.get((name, place), set()):
            findings.append(
                f"{name} {place or 'workflow'}: write scopes {sorted(extra)} unregistered"
            )
    return findings
