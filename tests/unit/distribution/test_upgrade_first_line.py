"""`decoy upgrade` on the first release line: 0.1.0 to 0.1.1 and back."""

from __future__ import annotations

import json

from tests.unit.distribution._channel import Channel, skip_without_lock

from decoy.cli import upgrade as upgrade_mod


@skip_without_lock
def test_upgrade_from_0_1_0_to_0_1_1_and_back(channel: Channel, monkeypatch) -> None:
    monkeypatch.setattr(upgrade_mod, "__version__", "0.1.0")
    channel.publish(channel.pins.k1, version="0.1.0", serial=5)
    assert channel.run("--force").exit_code == 0
    assert channel.current() == "0.1.0"
    assert json.loads(channel.run("--check", json_out=True).stdout)["newer_available"] is False

    channel.publish(channel.pins.k1, version="0.1.1", serial=6)
    assert json.loads(channel.run("--check", json_out=True).stdout)["newer_available"] is True
    result = channel.run()
    assert result.exit_code == 0, result.output
    assert channel.current() == "0.1.1"

    # The older release is still on disk, so going back needs no channel.
    channel.served.clear()
    assert channel.run("--version", "0.1.0").exit_code == 0
    assert channel.current() == "0.1.0"
