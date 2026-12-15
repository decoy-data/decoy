"""Delivery-side modules of `cli/io`: the engine-facing sink and the placers.

`TargetSink` is the only name other packages import; the placers are private to the delivery sink.
"""

from decoy.cli.io.delivery._engine_sink import TargetSink as TargetSink

__all__ = ["TargetSink"]
