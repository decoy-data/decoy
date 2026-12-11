"""The one argv table (plan 10a.5).

No other module builds a `podman`, `tart`, `ssh`, `squid`, `security` or `defaults` command. Every
address and port comes from `scripts/qa/proxy/topology.toml`. A builder takes only values that
passed a grammar here, and none takes a secret: the token reaches a sandbox as a read-only file
mount (Linux) or on stdin (Mac), never in an argument.

Paths inside the container are fixed constants, so the image's entrypoint and this table agree.

The entry contract (plan 10a.2 and 10a.3) is defined once, here, and `qa-entry.sh` follows it:

    qa-entry <brief-file> <issued-id>...

The brief is a file at a fixed read-only path (`brief_path`). The issued ids come from the
arguments only, and the entry sets `QA_FINDING_IDS` and `QA_INBOX` itself, so no second source
can disagree. The image already has `ENTRYPOINT qa-entry`, so Linux passes only these arguments
after the image; macOS names `ENTRY` because `tart exec` runs a bare command.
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

from scripts.qa import submission
from scripts.qa.findings import PASS_ID
from scripts.qa.sandbox import SandboxError

TOPOLOGY = Path(__file__).resolve().parents[1] / "proxy" / "topology.toml"

NET_INTERNAL = "qa-internal"
NET_EGRESS = "qa-egress"
PROXY_NAME = "qa-proxy"
BASE_VM = "qa-macos15-base"
ENTRY = "/usr/local/bin/qa-entry"
PF_CONF = "/etc/pf.qa.conf"
GUEST_USER = "qa"
GUEST_HOME = "/Users/qa"
KEYCHAIN_ACCOUNT = "decoy-qa"
KEYCHAIN_SERVICE = "decoy-qa-keychain-probe"
VMNET_PLIST = "/Library/Preferences/SystemConfiguration/com.apple.vmnet.plist"
VMNET_KEYS = ("Shared_Net_Address", "Shared_Net_Mask")
TOKEN_REMOTE = "~/.config/decoy-qa/agent-token"
# What a node runs to take the token on stdin: a 0700 folder, a private temporary file, then a
# rename, so a reader never sees half a token.
TOKEN_COPY = (
    "umask 077 && mkdir -p ~/.config/decoy-qa && "
    'tmp=$(mktemp ~/.config/decoy-qa/.agent-token.XXXXXX) && cat > "$tmp" && '
    f'mv "$tmp" {TOKEN_REMOTE}'
)

# Mount points inside the tester container. `qa-entry` reads the same names.
IN_BUNDLE = "/opt/qa/bundle"
IN_DOCS = "/opt/qa/docs"
IN_CORPUS = "/opt/qa/corpus"
IN_EVIDENCE = "/opt/qa/evidence"
IN_INBOX = "/work/inbox"
IN_TOKEN = "/run/qa/agent-token"
# `tart run --dir=qa-ro:...` shows the one read-only share at this path inside a guest.
GUEST_SHARE = "/Volumes/My Shared Files/qa-ro"
# Where the image and the base VM keep their exact copies of `io.py` and `submission.py` (AT-17).
IMAGE_MODULES = "/opt/qa"
GUEST_MODULES = "/usr/local/lib/qa"
MODULE_NAMES = ("io.py", "submission.py")

MEMORY = "4g"
PIDS = "512"
STOP_SECONDS = "30"
STOP_GUEST_SECONDS = "60"

_BY_DIGEST = re.compile(r"[a-z0-9][a-z0-9./_-]*@sha256:[0-9a-f]{64}")
_TARGET = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_CHARTER = re.compile(r"[a-z0-9][a-z0-9-]{1,63}")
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
    if PASS_ID.fullmatch(pass_id) is None or PASS_ID.fullmatch(tester) is None:
        raise SandboxError("the pass id or the tester id is not valid")


def container_name(pass_id: str, tester: str) -> str:
    check_ids(pass_id, tester)
    return f"qa-{pass_id}-{tester}"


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
    return [
        "podman", "run", "-d", "--name", PROXY_NAME,
        "--network", f"{NET_INTERNAL},{NET_EGRESS}",
        "--read-only", "--cap-drop=ALL", "--cap-add=SETUID,SETGID",
        "--volume", _mount(conf, "/etc/squid/squid.conf"),
        _by_digest(image),
    ]  # fmt: skip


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
    name = container_name(spec.pass_id, spec.tester)
    if min(spec.uid, 1) < 1 or spec.gid < 0 or _CHARTER.fullmatch(spec.charter) is None:
        raise SandboxError("the user or the charter is not valid")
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
    cmd = [
        "podman", "run", "--rm", "--name", name,
        "--network", NET_INTERNAL, "--userns=keep-id", "--user", f"{spec.uid}:{spec.gid}",
        "--read-only", "--cap-drop=ALL", "--security-opt", "no-new-privileges",
        "--memory", MEMORY, "--pids-limit", PIDS,
        "--label", f"qa.pass={spec.pass_id}", "--label", f"qa.tester={spec.tester}",
        "--tmpfs", "/work:size=2g", "--workdir", "/work", "--env", "HOME=/work",
    ]  # fmt: skip
    if spec.fault:
        cmd += ["--tmpfs", "/fault:size=64m"]
    for volume in volumes:
        cmd += ["--volume", volume]
    cmd += ["--env", f"HTTPS_PROXY={proxy_url(spec.proxy_address, topo)}"]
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


def ps(pass_id: str, tester: str | None = None) -> list[str]:
    check_ids(pass_id, tester or pass_id)
    filters = ["--filter", f"label=qa.pass={pass_id}"]
    if tester is not None:
        filters += ["--filter", f"label=qa.tester={tester}"]
    return ["podman", "ps", "-a", "-q", *filters]


# H1: the Mac host preflight.
def keychain_probe() -> list[str]:
    return [
        "security",
        "find-generic-password",
        "-a",
        KEYCHAIN_ACCOUNT,
        "-s",
        KEYCHAIN_SERVICE,
        "-w",
    ]


def vmnet_read(key: str) -> list[str]:
    if key not in VMNET_KEYS:
        raise SandboxError("a vmnet key is not one the preflight reads")
    return ["defaults", "read", VMNET_PLIST, key]


# T1 to T6: the Tart guest.
def tart_clone(clone: str) -> list[str]:
    return ["tart", "clone", BASE_VM, _target(clone)]


def tart_run(clone: str, share: Path) -> list[str]:
    return ["tart", "run", "--no-graphics", f"--dir=qa-ro:{_path(share)}:ro", _target(clone)]


def _exec(clone: str, *rest: str, interactive: bool = False) -> list[str]:
    return ["tart", "exec", *(["-i"] if interactive else []), _target(clone), *rest]


def exec_true(clone: str) -> list[str]:
    return _exec(clone, "true")


def exec_gateway(clone: str) -> list[str]:
    return _exec(clone, "route", "-n", "get", "default")


def exec_shasum(clone: str) -> list[str]:
    return _exec(clone, "sudo", "-n", "shasum", "-a", "256", PF_CONF)


def exec_pf_enable(clone: str) -> list[str]:
    return _exec(clone, "sudo", "-n", "pfctl", "-E", "-f", PF_CONF)


def exec_pf_info(clone: str) -> list[str]:
    return _exec(clone, "sudo", "-n", "pfctl", "-s", "info")


def exec_direct_probe(clone: str, topo: Topology) -> list[str]:
    """A direct HTTPS call to the model host as `qa` with every proxy variable unset: must fail."""
    unset = ["-u", "HTTPS_PROXY", "-u", "https_proxy", "-u", "ALL_PROXY", "-u", "all_proxy"]
    return _exec(
        clone, "sudo", "-n", "-u", GUEST_USER, "-H", "env", *unset,
        "curl", "--silent", "--noproxy", "*", "--max-time", "10", "--output", "/dev/null",
        f"https://{topo.model_host}:{topo.model_port}/",
    )  # fmt: skip


def exec_run(clone: str, charter: str, ids: tuple[str, ...], topo: Topology) -> list[str]:
    if _CHARTER.fullmatch(charter) is None or not all(submission.ID.fullmatch(i) for i in ids):
        raise SandboxError("the charter or an issued id is not valid")
    proxy = f"HTTPS_PROXY={proxy_url(topo.mac_proxy_address, topo)}"
    return _exec(
        clone, "sudo", "-n", "-u", GUEST_USER, "-H", "env", proxy, ENTRY,
        *entry_args(charter, ids, GUEST_SHARE), interactive=True,
    )  # fmt: skip


def exec_module_hash(clone: str) -> list[str]:
    return _exec(clone, "shasum", "-a", "256", *[f"{GUEST_MODULES}/{n}" for n in MODULE_NAMES])


def exec_export(clone: str) -> list[str]:
    return _exec(clone, "sudo", "-n", "tar", "-C", GUEST_HOME, "-cf", "-", "inbox")


def tart_stop(clone: str) -> list[str]:
    return ["tart", "stop", "--timeout", STOP_GUEST_SECONDS, _target(clone)]


def tart_delete(clone: str) -> list[str]:
    return ["tart", "delete", _target(clone)]


def tart_list() -> list[str]:
    return ["tart", "list"]


# S1: Squid on the Mac host.
def squid_run(checkout: Path) -> list[str]:
    return ["squid", "-N", "-f", f"{checkout}/scripts/qa/proxy/squid.conf"]


# K1 and K2: the token on a node.
def _node(node: str) -> str:
    if _NODE.fullmatch(node) is None:
        raise SandboxError("a node name is not valid")
    return node


def ssh_token_copy(node: str) -> list[str]:
    return ["ssh", "--", _node(node), TOKEN_COPY]


def ssh_token_remove(node: str) -> list[str]:
    return ["ssh", "--", _node(node), f"rm -f {TOKEN_REMOTE}"]
