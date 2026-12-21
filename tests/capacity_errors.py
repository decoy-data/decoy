"""An `ExecutionError` for any engine capacity code, including the sealed linked-job ones.

Engine 0.28.18 (#1115) lets only `fk_capacity_refusal` build the linked-job capacity codes
(`ExecutionError(code=...)` raises `TypeError` for them). A test that feeds the CLI one error per
capacity code needs the CLI's view of it only: the type and `.code`. `.message` is the registry
summary of the code (engine 0.28.19 makes it a read-only property and drops the `message`
argument). So a sealed code gets an instance built without the constructor, the way
`tests/unit/test_exit_code_for.py` does."""

from __future__ import annotations

from decoy_engine.execution import ExecutionError


def capacity_error(code: str, message: str) -> ExecutionError:
    try:
        return ExecutionError(code=code, message=message)
    except TypeError:
        error = ExecutionError.__new__(ExecutionError)
        Exception.__init__(error, f"[{code}] {message}")
        error.code = code
        error.column = None
        return error
