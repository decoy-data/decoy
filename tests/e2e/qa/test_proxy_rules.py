"""AT-25: the stock Squid image with the checked-in config, from a client on each network.

The real proxy is started by the `argv` table. A client in a container on `qa-internal` is inside
the source ACL, and one on `qa-egress` is outside it. Each case asks for one status code: 200 for
the single allowed CONNECT, 403 for every refusal, so a proxy that is down or cannot resolve the
model host (503, no answer) fails the allow case instead of passing a refusal case by accident.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from scripts.qa.sandbox import argv

from tests.e2e.qa import _node
from tests.e2e.qa._node import STATUS_LIB, Node

pytestmark = _node.DELL_ONLY

HOST = _node.TOPO.model_host
PORT = _node.TOPO.proxy_port

CLIENT = (
    STATUS_LIB
    + """
import sys
host, port, kind, target = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
if kind == "get":
    print(status(host, port, f"GET {target} HTTP/1.1\\nHost: {target.split('/')[2]}\\nConnection: close"))
else:
    print(connect(host, port, target))
"""
)


@pytest.fixture(scope="module")
def node(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Node]:
    stub = {"claude": "#!/bin/sh\nexit 0\n"}
    with _node.qa_node(tmp_path_factory.mktemp("qa-proxy"), stub, real_proxy=True) as made:
        yield made


def ask(node: Node, network: str, proxy: str, kind: str, target: str) -> int:
    return int(_node.run_python(node, network, CLIENT, proxy, str(PORT), kind, target).strip())


def test_connect_to_the_model_host_on_443_is_allowed(node: Node) -> None:
    assert ask(node, argv.NET_INTERNAL, node.proxy_address, "connect", f"{HOST}:443") == 200


@pytest.mark.parametrize(
    ("kind", "target"),
    [
        ("connect", "example.com:443"),  # another domain
        ("connect", f"{HOST}:80"),  # the model host on another port
        ("connect", "1.1.1.1:443"),  # an IPv4 literal
        ("connect", "[2606:4700:4700::1111]:443"),  # an IPv6 literal
        ("get", f"http://{HOST}:443/"),  # a plain request to the allowed port, not a CONNECT
    ],
)
def test_every_other_request_from_the_internal_network_is_refused(
    node: Node, kind: str, target: str
) -> None:
    assert ask(node, argv.NET_INTERNAL, node.proxy_address, kind, target) == 403


def test_a_client_outside_the_source_acl_is_refused_even_for_the_allowed_connect(
    node: Node,
) -> None:
    outside = _node.egress_address()
    assert ask(node, argv.NET_EGRESS, outside, "connect", f"{HOST}:443") == 403
