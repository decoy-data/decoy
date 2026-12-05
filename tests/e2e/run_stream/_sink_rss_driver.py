"""One `decoy run --json` in its own process, with or without the target sink, for AT-S1b.

Usage: python _sink_rss_driver.py CONFIG sink|nosink. Prints one JSON line: exit code, the
peak anonymous resident memory (`RssAnon`, KiB, sampled every 20 ms), the process peak RSS
(`ru_maxrss`, KiB, recorded only), the tables the sink streamed, the rows `run_pipeline` handed
back per table, and the run's `/result/route/sink`. The engine is told to chunk at CHUNK_ROWS
whatever the file size, so both sizes run the same streamed lane.
"""

from __future__ import annotations

import json
import resource
import sys
import threading
import time
from typing import Any

CHUNK_ROWS = 100_000
NOSINK_CODE = "run.sink_unused.vault"  # any registered code: the arm's value is not under test


def _anon_kib() -> int:
    with open("/proc/self/status", encoding="ascii") as status:
        for line in status:
            if line.startswith("RssAnon:"):
                return int(line.split()[1])
    return 0


def _sample_anon(peak: list[int], stop: threading.Event) -> None:
    """Track the high-water mark of heap memory. The publication step maps each delivered file
    to hash it, and those file-backed pages count in `ru_maxrss` although they are neither the
    sink's nor reclaimable-by-nothing; `RssAnon` leaves them out."""
    while not stop.is_set():
        peak[0] = max(peak[0], _anon_kib())
        time.sleep(0.02)


def main() -> None:
    config, mode = sys.argv[1], sys.argv[2]
    import decoy_engine
    from typer.testing import CliRunner

    import decoy.cli.run._sink_policy as policy
    from decoy.__main__ import app
    from decoy.cli.io import TargetSink

    seen: dict[str, Any] = {"streamed": [], "output_rows": {}}
    real_run = decoy_engine.run_pipeline
    real_write = TargetSink.write_batches

    def run_pipeline(cfg: Any, sources: Any, **kwargs: Any) -> Any:
        kwargs.update(chunk_size_rows=CHUNK_ROWS, auto_chunk_threshold_rows=1)
        result = real_run(cfg, sources, **kwargs)
        seen["output_rows"] = {name: len(table) for name, table in result.outputs.items()}
        return result

    def write_batches(self: TargetSink, table: str, *args: Any, **kwargs: Any) -> Any:
        seen["streamed"].append(table)
        return real_write(self, table, *args, **kwargs)

    decoy_engine.run_pipeline = run_pipeline
    TargetSink.write_batches = write_batches  # type: ignore[method-assign]
    if mode == "nosink":
        policy.sink_unused_reason = lambda ctx: NOSINK_CODE  # type: ignore[assignment]
    anon, stop = [0], threading.Event()
    sampler = threading.Thread(target=_sample_anon, args=(anon, stop), daemon=True)
    sampler.start()
    result = CliRunner().invoke(app, ["run", config, "--json", "--no-native"])
    stop.set()
    sampler.join()
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    document = json.loads(result.output[result.output.index("{") :])["result"]
    print(
        json.dumps(
            {
                "exit": result.exit_code,
                "peak_anon": anon[0],
                "peak_rss": peak,
                "streamed": seen["streamed"],
                "output_rows": seen["output_rows"],
                "sink": document["route"].get("sink"),
            }
        )
    )


if __name__ == "__main__":
    main()
