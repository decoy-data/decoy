"""Run the real CLI in this process, holding at named points until the test lets go.

`python _child.py SPEC CLI-ARGS...` patches the functions SPEC names and then calls the process
entry point, `decoy.__main__:app`. Each hold writes `<label> <pid>` to the ready FIFO and waits
for one byte on the release FIFO, so a test signals a process that is known to be at that point.
Nothing here is a product switch: the test hands its own values to the child in SPEC.
"""

from __future__ import annotations

import importlib
import json
import os
import select
import sys
from pathlib import Path


def _wait_for_release(spec: dict, label: str) -> None:
    release = os.open(spec["release"], os.O_RDONLY | os.O_NONBLOCK)
    try:
        ready = os.open(spec["ready"], os.O_WRONLY)
        os.write(ready, f"{label} {os.getpid()}\n".encode())
        os.close(ready)
        while True:
            # Short waits, so a pending signal handler runs promptly on either system.
            if select.select([release], [], [], 0.05)[0] and os.read(release, 1):
                return
    finally:
        os.close(release)


def _replacement(original, point: dict):
    """A constant of the test's own (or a function that returns it), or the function itself
    leaving a file behind when it is called."""
    if "fail_for" in point or "interrupt" in point:  # fail on one file's call, or interrupt it

        def broken(*args, **kwargs):
            if point.get("interrupt"):
                raise KeyboardInterrupt
            if Path(args[1]).name == point["fail_for"]:
                raise OSError(5, "made to fail")
            return original(*args, **kwargs)

        return broken
    if "lock_folder" in point:  # nothing in the folder can be removed, then the call fails

        def locked(*args, **kwargs):
            Path(point["lock_folder"]).chmod(0o500)
            raise OSError(5, "made to fail")

        return locked
    if "raises" in point:  # return the failure a write would have raised
        from decoy._atomic import ATOMIC_WRITE_FAILED, AtomicWriteError

        failure = AtomicWriteError(ATOMIC_WRITE_FAILED, point["raises"])
        return lambda *a, **k: failure
    if "value" in point:
        value = point["value"]
        return (lambda *a, **k: value) if callable(original) else value

    def marked(*args, **kwargs):
        Path(point["mark"]).touch()
        return original(*args, **kwargs)

    return marked


def _hold(spec: dict, point: dict) -> None:
    module_name, attribute = point["target"].split(":")
    module = importlib.import_module(module_name)
    while "." in attribute:  # a method: `Class.name`
        owner, attribute = attribute.split(".", 1)
        module = getattr(module, owner)
    original = getattr(module, attribute)
    if {"value", "mark", "raises", "fail_for", "interrupt", "lock_folder"} & point.keys():
        setattr(module, attribute, _replacement(original, point))
        return
    state = {"done": False, "skip": point.get("skip", 0)}

    def held(*args, **kwargs):
        if state["done"] or state["skip"]:
            state["skip"] = max(0, state["skip"] - 1)
            return original(*args, **kwargs)
        if point.get("fail"):
            raise OSError("made to fail")
        state["done"] = True
        if point.get("when") == "before":
            _wait_for_release(spec, point["label"])
            return original(*args, **kwargs)
        result = original(*args, **kwargs)
        try:
            _wait_for_release(spec, point["label"])
        except KeyboardInterrupt:
            swallow = point.get("swallow")
            if swallow == "raise":  # what DuckDB does with an interrupt during a query
                raise RuntimeError("Query interrupted") from None
            if swallow != "return":
                raise
        return result

    setattr(module, attribute, held)


def install(spec: dict) -> None:
    for point in spec["holds"]:
        _hold(spec, point)
    if spec.get("hold_in_children"):
        from decoy.cli.project import _run_all

        child = {"holds": spec["hold_in_children"], **{k: spec[k] for k in ("ready", "release")}}
        _run_all._CHILD_BOOT = (
            "import sys, json\n"
            f"sys.path.append({str(Path(__file__).parent)!r})\n"
            "import _child\n"
            f"_child.install(json.loads({json.dumps(child)!r}))\n"
        ) + _run_all._CHILD_BOOT


def main() -> None:
    install(json.loads(sys.argv[1]))
    sys.argv = ["decoy", "--no-update-check", *sys.argv[2:]]
    from decoy import _console_script

    _console_script()


if __name__ == "__main__":
    main()
