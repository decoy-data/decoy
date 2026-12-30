"""AT-OW: the release tooling has one owner for the network and one for `gh`.

Under `scripts/release/` and `packaging_tools/`, only `release_net.py` uses a network client.
References are found by the scanner of `tests/sentry/io_policy/outbound` (import aliases,
`urllib.request` through a parent import, `asyncio` connections, literal dynamic imports). On top of
it, no other file imports a server or TLS module, except
the smoke harnesses, which may import `http.server` for their loopback hosts, and the channel of the
signed-document checks, which also imports `ssl` because its loopback host speaks HTTPS. Only `_rel_gh.py` names
the `gh` program. The scan targets the spellings a person would write; a module name built at run
time is not seen.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from tests.sentry.io_policy.outbound.test_outbound_choke_point import network_sites

ROOT = Path(__file__).resolve().parents[4]
TOPS = ("scripts/release", "packaging_tools")
NET_OWNER = "packaging_tools/release_net.py"
GH_OWNER = "scripts/release/_rel_gh.py"
LOOPBACK = {
    "packaging_tools/smoke_install.py": frozenset({"http.server"}),
    "packaging_tools/smoke_extras.py": frozenset({"http.server"}),
    "packaging_tools/_test_channel.py": frozenset({"http.server", "ssl"}),
}
NETWORK = (
    "aiohttp",
    "ftplib",
    "http.client",
    "http.server",
    "httpx",
    "httpx2",
    "requests",
    "smtplib",
    "socket",
    "socketserver",
    "ssl",
    "urllib.request",
    "urllib3",
    "xmlrpc",
)
# A bare `import urllib` or `import http` reaches the network sub-module through an attribute.
PARENTS = ("http", "urllib")


def _is_network(name: str) -> bool:
    return any(name == net or name.startswith(net + ".") for net in NETWORK)


def network_uses(source: str) -> set[str]:
    """The network modules one file imports or names through its parent package."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _is_network(alias.name) or alias.name in PARENTS:
                    found.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if _is_network(node.module):
                found.add(node.module)
            else:
                joined = (f"{node.module}.{alias.name}" for alias in node.names)
                found.update(name for name in joined if _is_network(name))
    return found


def names_gh(source: str) -> bool:
    """A string that is the `gh` program, a path to it, or a command line that starts it."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            words = node.value.split(" ")
            if words[0].rsplit("/", 1)[-1] == "gh":
                return True
    return False


def sources(root: Path = ROOT) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): path.read_text(encoding="utf-8")
        for top in TOPS
        for path in sorted((root / top).rglob("*.py"))
        if "__pycache__" not in path.parts
    }


def network_findings(files: dict[str, str]) -> list[str]:
    found: list[str] = []
    for path, source in sorted(files.items()):
        if path == NET_OWNER:
            continue
        imported = network_uses(source) - LOOPBACK.get(path, frozenset())
        found += [f"{path}: {name}" for name in sorted(imported)]
        found += [f"{path}: a call in {scope}" for scope in sorted(network_sites(source, path))]
    return found


def gh_findings(files: dict[str, str]) -> list[str]:
    return [p for p, source in sorted(files.items()) if p != GH_OWNER and names_gh(source)]


def test_only_the_network_reader_opens_a_connection() -> None:
    files = sources()
    assert network_uses(files[NET_OWNER]), "the owner must be seen by the scan"
    assert network_sites(files[NET_OWNER], NET_OWNER), "and by the shared reference scan"
    assert set(LOOPBACK) <= set(files)
    assert network_findings(files) == []


def test_only_the_gh_runner_names_gh() -> None:
    files = sources()
    assert names_gh(files[GH_OWNER]), "the owner must be seen by the scan"
    assert gh_findings(files) == []


@pytest.mark.parametrize(
    "source",
    [
        "import urllib.request",
        "import urllib.request as web",
        "from urllib import request",
        "from urllib.request import urlopen",
        "from http import client",
        "import http.client",
        "import urllib",
        "import socket",
        "import requests",
        "def f():\n    import ssl",
        "import urllib.parse\nurllib.request.urlopen(url)",
        "import asyncio\nasyncio.open_connection(host, 443)",
        "from asyncio import open_connection as oc\noc(host, 443)",
        "import importlib\nimportlib.import_module('socket')",
        "MOD = 'urllib.request'\n__import__(MOD)",
    ],
)
def test_a_second_opener_is_found(source: str) -> None:
    assert network_findings({"packaging_tools/other.py": source})
    assert network_findings({"scripts/release/rel_commands/other.py": source})


def test_a_loopback_server_may_not_become_a_client() -> None:
    path = "packaging_tools/smoke_install.py"
    assert network_findings({path: "import http.server"}) == []
    assert network_findings({path: "import urllib.request"}) == [f"{path}: urllib.request"]
    assert network_findings({path: "import asyncio\nasyncio.open_connection(h, 1)"})


@pytest.mark.parametrize(
    "source",
    ["from urllib.parse import urlsplit", "import urllib.parse", "from http import HTTPStatus"],
)
def test_a_parser_is_not_a_network_use(source: str) -> None:
    assert network_findings({"packaging_tools/other.py": source}) == []


@pytest.mark.parametrize(
    "source",
    ['run(["gh", "release"])', 'which("gh")', 'run("/usr/bin/gh")', 'run("gh release list")'],
)
def test_a_second_gh_start_is_found(source: str) -> None:
    assert gh_findings({"scripts/release/other.py": source}) == ["scripts/release/other.py"]


@pytest.mark.parametrize("source", ['x = "ghp"', 'x = "through"', 'x = "high gh"'])
def test_another_word_is_not_gh(source: str) -> None:
    assert gh_findings({"scripts/release/other.py": source}) == []
