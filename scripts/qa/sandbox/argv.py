"""The one argv table (plan 10a.5).

No other module builds a `podman` or `ssh` command. Every address and port comes from
`scripts/qa/proxy/topology.toml`. A builder takes only values that passed a grammar here, and none
takes a secret: the token reaches a sandbox as a read-only file mount, never in an argument.

Paths inside the container are fixed constants, so the image's entrypoint and this table agree.

The entry contract (plan 10a.2 and 10a.3) is defined once, here, and `qa-entry.sh` follows it:

    qa-entry <brief-file> <issued-id>...

The brief is a file at a fixed read-only path (`brief_path`). The issued ids come from the
arguments only, and the entry sets `QA_FINDING_IDS` and `QA_INBOX` itself, so no second source
can disagree. The image already has `ENTRYPOINT qa-entry`, so Linux passes only these arguments
after the image.
"""

from __future__ import annotations

import ipaddress
import re
import sys
from dataclasses import dataclass
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

from scripts.qa import derived_ids, session_record, submission
from scripts.qa.findings import PASS_ID, TESTER_ID, VERSION
from scripts.qa.sandbox import SandboxError

TOPOLOGY = Path(__file__).resolve().parents[1] / "proxy" / "topology.toml"
PROXY_CONF = Path(__file__).resolve().parents[1] / "proxy" / "squid.conf"
PROXY_CONF_DEST = "/etc/squid/squid.conf"

NET_INTERNAL = "qa-internal"
NET_EGRESS = "qa-egress"
PROXY_NAME = "qa-proxy"
ENTRY = "/usr/local/bin/qa-entry"
TOKEN_REMOTE = "~/.config/decoy-qa/agent-token"
# What a node runs to take the token on stdin: a 0700 folder, a private temporary file, then a
# rename, so a reader never sees half a token.
TOKEN_COPY = (
    "umask 077 && mkdir -p ~/.config/decoy-qa && "
    'tmp=$(mktemp ~/.config/decoy-qa/.agent-token.XXXXXX) && cat > "$tmp" && '
    f'mv "$tmp" {TOKEN_REMOTE}'
)

# Mount points inside the tester container. `qa-entry` reads the same names.
# The guest layout, defined once. `IN_BUNDLE` is the folder that holds the release builder's
# `decoy` launcher and `python/`, so it leads the clean PATH that both the entry preflight and the
# agent use. `IN_DIST` holds the signed release inputs P1 installs from.
IN_BUNDLE = "/opt/qa/bundle"
IN_DIST = "/qa/dist"
GUEST_PATH = f"{IN_BUNDLE}:/usr/local/bin:/usr/bin:/bin"
IN_DOCS = "/opt/qa/docs"
IN_CORPUS = "/opt/qa/corpus"
IN_EVIDENCE = "/opt/qa/evidence"
IN_INBOX = "/work/inbox"
IN_FAULT = "/fault"  # the size-capped volume P5 gets; qa-entry names it in QA_FAULT_DIR
IN_TOKEN = "/run/qa/agent-token"
# Where the image keeps its exact copies of `io.py` and `submission.py` (AT-17).
IMAGE_MODULES = "/opt/qa"
MODULE_NAMES = ("io.py", "submission.py")

MEMORY = "4g"
PIDS = "512"
STOP_SECONDS = "30"
STOP_GUEST_SECONDS = "60"

_BY_DIGEST = re.compile(r"[a-z0-9][a-z0-9./_-]*@sha256:[0-9a-f]{64}")
_TARGET = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
CHARTER = session_record.CHARTER  # one grammar for the argv and the saved session file
_NODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


@dataclass(frozen=True)
class Topology:
    proxy_port: int
    linux_subnet: str
    mac_subnet: str
    mac_proxy_address: str
    model_host: str
    model_port: int


_FIELDS = {f: t for f, t in Topology.__annotations__.items()}


def _port_ok(value: object) -> bool:
    return type(value) is int and 0 < value < 65536


def load_topology(path: Path = TOPOLOGY) -> Topology:
    """Read the descriptor strictly: exact members, exact types, valid networks and ports."""
    bad = None
    try:
        doc = tomllib.loads(Path(path).read_text(encoding="utf-8"))
        if set(doc) != set(_FIELDS):
            bad = "the topology descriptor has the wrong members"
        elif not (_port_ok(doc["proxy_port"]) and _port_ok(doc["model_port"])):
            bad = "a topology port is not valid"
        elif not all(
            isinstance(doc[k], str) for k in _FIELDS if k not in ("proxy_port", "model_port")
        ):
            bad = "a topology value has the wrong type"
        else:
            ipaddress.ip_network(doc["linux_subnet"])
            ipaddress.ip_network(doc["mac_subnet"])
            ipaddress.ip_address(doc["mac_proxy_address"])
            if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,252}", doc["model_host"]):
                bad = "the model host is not a host name"
    except (OSError, ValueError):
        bad = "the topology descriptor cannot be read"
    if bad is not None:
        raise SandboxError(bad)
    return Topology(**doc)


def check_ids(pass_id: str, tester: str) -> None:
    """The pass and tester ids must fit the finding grammar: they become container and clone names."""
    if PASS_ID.fullmatch(pass_id) is None or TESTER_ID.fullmatch(tester) is None:
        raise SandboxError("the pass id or the tester id is not valid")


def container_name(pass_id: str, tester: str, session: str) -> str:
    check_ids(pass_id, session)
    check_ids(pass_id, tester)
    return derived_ids.container_name(pass_id, tester, session)


def proxy_url(address: str, topo: Topology) -> str:
    try:
        ipaddress.ip_address(address)
    except ValueError:
        raise SandboxError("the proxy address is not an address") from None
    return f"http://{address}:{topo.proxy_port}"


def _target(name: str) -> str:
    if _TARGET.fullmatch(name) is None:
        raise SandboxError("a container or clone name is not valid")
    return name


def _path(path: Path) -> str:
    text = str(path)
    if ":" in text or not text.startswith("/"):
        raise SandboxError("a mount path is not an absolute path without a colon")
    return text


def _mount(source: Path, dest: str, mode: str = "ro") -> str:
    return f"{_path(source)}:{dest}" + (f":{mode}" if mode else "")


def _by_digest(image: str) -> str:
    if _BY_DIGEST.fullmatch(image) is None:
        raise SandboxError("an image must be named by its digest")
    return image


# N1 to N3: the Dell network and the proxy container.
def network_internal(topo: Topology) -> list[str]:
    return [
        "podman",
        "network",
        "create",
        "--internal",
        "--disable-dns",
        "--subnet",
        topo.linux_subnet,
        NET_INTERNAL,
    ]


def network_egress() -> list[str]:
    return ["podman", "network", "create", NET_EGRESS]


def proxy_run(image: str, conf: Path) -> list[str]:
    """Start the proxy with `conf` mounted. `conf` is a copy made at proxy start: mounting the
    repository file itself would let a later edit change what the proxy reads, and a preflight
    that hashes the mount source would then compare the file with itself."""
    if Path(conf).resolve() == PROXY_CONF.resolve():
        raise SandboxError("the proxy must mount a copy of its config, not the repository file")
    return [
        "podman", "run", "-d", "--name", PROXY_NAME,
        "--network", f"{NET_INTERNAL},{NET_EGRESS}",
        "--read-only", "--cap-drop=ALL", "--cap-add=SETUID,SETGID",
        "--volume", _mount(conf, PROXY_CONF_DEST),
        _by_digest(image),
    ]  # fmt: skip


def inspect_proxy_running() -> list[str]:
    return ["podman", "inspect", "--format", "{{.State.Running}}", PROXY_NAME]


def inspect_proxy_conf_source() -> list[str]:
    """The host path mounted at the proxy's config: the file the running proxy actually read."""
    fmt = '{{range .Mounts}}{{if eq .Destination "%s"}}{{.Source}}{{end}}{{end}}' % PROXY_CONF_DEST
    return ["podman", "inspect", "--format", fmt, PROXY_NAME]


def inspect_proxy_address() -> list[str]:
    fmt = '{{(index .NetworkSettings.Networks "%s").IPAddress}}' % NET_INTERNAL
    return ["podman", "inspect", "--format", fmt, PROXY_NAME]


def inspect_image_digest(image: str) -> list[str]:
    return ["podman", "image", "inspect", "--format", "{{.Digest}}", _by_digest(image)]


@dataclass(frozen=True)
class TesterSpec:
    """Everything one tester container needs. Every field is checked in `tester_run`."""

    pass_id: str
    tester: str
    image: str
    uid: int
    gid: int
    proxy_address: str
    ids: tuple[str, ...]
    bundle: Path
    docs: Path
    corpus: tuple[Path, ...]
    inbox: Path
    token_file: Path
    charter: str
    brief: Path  # the host file `<charter>.md`, mounted read-only at `brief_path`
    session: str = "s1"
    cli_version: str = "0.0.0"  # the trusted version `qa-entry` compares with `decoy --version`
    dist: Path | None = None  # P1 only: the signed release inputs, mounted at `IN_DIST`
    evidence: Path | None = None  # P3 only: sanitized evidence of a hosted workflow run
    fault: bool = False  # P5 only: the 64 MiB volume


def brief_path(charter: str, root: str) -> str:
    """Where a sandbox finds its brief: `<root>/briefs/<charter>.md`, a read-only path."""
    return f"{root}/briefs/{charter}.md"


def entry_args(charter: str, ids: tuple[str, ...], share: str) -> list[str]:
    """The arguments of `qa-entry`: the brief file, then every issued id. Nothing else."""
    return [brief_path(charter, share), *ids]


# N4: one tester container.
def tester_run(spec: TesterSpec, topo: Topology) -> list[str]:
    name = container_name(spec.pass_id, spec.tester, spec.session)
    if min(spec.uid, 1) < 1 or spec.gid < 0 or CHARTER.fullmatch(spec.charter) is None:
        raise SandboxError("the user or the charter is not valid")
    if VERSION.fullmatch(spec.cli_version) is None:
        raise SandboxError("the expected CLI version is not valid")
    if not all(submission.ID.fullmatch(i) for i in spec.ids):
        raise SandboxError("an issued id is not valid")
    volumes = [
        _mount(spec.bundle, IN_BUNDLE),
        _mount(spec.docs, IN_DOCS),
        _mount(spec.brief, brief_path(spec.charter, IMAGE_MODULES)),
        *(_mount(item, f"{IN_CORPUS}/{item.name}") for item in spec.corpus),
        _mount(spec.inbox, IN_INBOX, ""),
        _mount(spec.token_file, IN_TOKEN),
    ]
    if spec.evidence is not None:
        volumes.append(_mount(spec.evidence, IN_EVIDENCE))
    if spec.dist is not None:
        volumes.append(_mount(spec.dist, IN_DIST))
    cmd = [
        "podman", "run", "--rm", "--name", name,
        "--network", NET_INTERNAL, "--userns=keep-id", "--user", f"{spec.uid}:{spec.gid}",
        "--read-only", "--cap-drop=ALL", "--security-opt", "no-new-privileges",
        "--memory", MEMORY, "--pids-limit", PIDS,
        "--label", f"qa.pass={spec.pass_id}", "--label", f"qa.tester={spec.tester}",
        "--label", f"qa.session={spec.session}",
        "--tmpfs", "/work:size=2g", "--workdir", "/work", "--env", "HOME=/work",
    ]  # fmt: skip
    if spec.fault:
        cmd += ["--tmpfs", f"{IN_FAULT}:size=64m"]
    for volume in volumes:
        cmd += ["--volume", volume]
    cmd += ["--env", f"HTTPS_PROXY={proxy_url(spec.proxy_address, topo)}"]
    cmd += ["--env", f"QA_CLI_VERSION={spec.cli_version}"]
    # The image's ENTRYPOINT is `qa-entry`, so only its arguments follow the image.
    return [*cmd, _by_digest(spec.image), *entry_args(spec.charter, spec.ids, IMAGE_MODULES)]


def image_hash(image: str) -> list[str]:
    """N7: hash the image's two module copies, with no network and no mount."""
    paths = [f"{IMAGE_MODULES}/{n}" for n in MODULE_NAMES]
    return [
        "podman", "run", "--rm", "--network", "none", "--read-only", "--cap-drop=ALL",
        "--entrypoint", "sha256sum", _by_digest(image), *paths,
    ]  # fmt: skip


# N5 and N6: stop, remove and find containers.
def stop(target: str) -> list[str]:
    return ["podman", "stop", "--time", STOP_SECONDS, _target(target)]


def rm(target: str) -> list[str]:
    return ["podman", "rm", "-f", _target(target)]


def ps(pass_id: str, tester: str, session: str) -> list[str]:
    """The containers of one session, stopped ones included: the final check before intake."""
    check_ids(pass_id, tester)
    check_ids(pass_id, session)
    filters = [
        f"label=qa.pass={pass_id}",
        f"label=qa.tester={tester}",
        f"label=qa.session={session}",
    ]
    return ["podman", "ps", "-a", "-q", *[a for f in filters for a in ("--filter", f)]]


def ps_labelled() -> list[str]:
    """Every tester container of this user, stopped ones included: the startup sweep."""
    return ["podman", "ps", "-a", "-q", "--filter", "label=qa.tester"]


# K1 and K2: the token on a node.
def _node(node: str) -> str:
    if _NODE.fullmatch(node) is None:
        raise SandboxError("a node name is not valid")
    return node


def ssh_token_copy(node: str) -> list[str]:
    return ["ssh", "--", _node(node), TOKEN_COPY]


def ssh_token_remove(node: str) -> list[str]:
    return ["ssh", "--", _node(node), f"rm -f {TOKEN_REMOTE}"]
