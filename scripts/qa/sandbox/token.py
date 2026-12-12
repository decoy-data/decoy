"""The subscription token on a node: copy it over `ssh` on stdin and remove it (plan 10a.4).

Reading and checking the master file is `scripts/qa/tokenfile.py`; it is re-exported here so the
launcher has one name for the token.
"""

from __future__ import annotations

from scripts.qa.sandbox import Run, SandboxError, argv
from scripts.qa.tokenfile import MAX_BYTES as MAX_BYTES
from scripts.qa.tokenfile import TOKEN_PATH as TOKEN_PATH
from scripts.qa.tokenfile import read_token as read_token


def copy_to_node(run: Run, node: str, token: str) -> None:
    """K1: send the token to a node over `ssh` on stdin, never in an argument."""
    if run(argv.ssh_token_copy(node), stdin=token.encode("utf-8"), timeout=60).code != 0:
        raise SandboxError("the token could not be sent to the node")


def remove_from_node(run: Run, node: str) -> None:
    """K2: remove the token file from the node. Run at pass end and in recovery."""
    if run(argv.ssh_token_remove(node), timeout=60).code != 0:
        raise SandboxError("the token could not be removed on the node")
