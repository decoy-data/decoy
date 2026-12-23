Status: proposal

# TNR-CLI-COMMANDS stub: one refusal path and smaller command bodies

This is a stub, not a plan. It is not ready for review or for a builder. It holds the FRAME for row
TNR-CLI-COMMANDS ([health group](../../roadmap/groups/health.md)) and an outline for the plan author, who turns it into a full plan in
`docs/plans/` and has that plan reviewed alone. Counts are from engine `2e1a8bd` and CLI `22d343a`
and must be measured again on fresh `main`. Source: the [structure review record](../../records/2026-12-23-structure-review-pass-2.md). Repo:
CLI. Paths: `E:` is `decoy-engine/src/decoy_engine/`, `C:` is `decoy/src/decoy/`.

## FRAME

**Problem.** Command bodies are scripts of 200 to 500 lines: `fit` (`C:cli/fit/_command.py`, 647 lines in
the file), `tokenize` (709), `unmask` (369), `init` (734). `raise typer.Exit` appears at more than 200
sites under `C:cli/`, usually right after a call that prints the error. Five commands define a local
`_emit_error` (for example `C:cli/unmask.py`). `C:__main__.py` is 760 lines; about 30 register
commands, and the rest shallow-copies Click commands and rebinds `make_context` and
`resolve_command`.

**Done when.** A command refuses by raising one typed exception that carries the code, the safe text and the
exit code. The root group prints it and exits, in one place. Each command is parse, do and render.
The Click guard is a group and command subclass in its own module, and `__main__.py` is
registration.

**Boundaries.** No message text, exit code, `--json` envelope or help text changes. No command is added or
renamed.

**Risk.** R2: every command's error path, which is also the value-free output boundary.

**Rules to read.** dev-rules `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md`, `refactoring.md`, `proportionality.md`, `reuse-first.md`, `testing.md`, `cross-cutting-concerns.md`, `security.md`, `api-and-compatibility.md`.

**Reuse checked.** The one-error-emitter sentry and its baseline (`tests/sentry/cli_text/`) already list the
parallel error writers that F31-AUDIT left for later; this row empties that baseline. The exit-code
table from PRE-FREEZE is the source of the codes. Click's documented extension points are
`Group` and `Command` subclasses.

## PLAN outline

**Approach.**

1. Tests only: for each command, one refusal per exit code, asserting stderr, `--json` and the
   code. The parameter and exit matrix sentry covers part of this already.
2. The typed refusal and its handler in the root group. No call site changes yet.
3. Move call sites one command per slice: `emit` followed by `raise typer.Exit` becomes one `raise`.
   The local `_emit_error` copies go.
4. Split `fit`, `tokenize`, `unmask` and `init` into parse, do and render, one command per slice.
5. Move the guard out of `__main__.py` into a subclass pair.

**Must not change.** The step-1 refusals. No traceback reaches the user. No rejected value appears in any error
text.

**Failure modes.**

- An exception raised inside a `with` block now unwinds through cleanup that the early exit
  skipped, or the reverse. Each moved site is checked for an enclosing context manager.
- `--json` mode printed the envelope at the call site; the handler must know the mode.
- Click needs the patched copies for a reason a subclass cannot meet. Then step 5 documents the reason
  and stops.

**Acceptance tests.**

- The step-1 refusals at every slice.
- The no-traceback and safe-text sentries pass with no baseline growth.

**Prevention (choke point and guard).** Rule: only the root handler exits the process for a refusal. Guard: a shrink-only count of
`raise typer.Exit` outside the handler module, and the one-error-emitter baseline at zero. Mutation
that must turn it red: add `raise typer.Exit(code=2)` to a command.

**Size and placement.** Touches most modules under `C:cli/` a few lines each, the four large commands and
`C:__main__.py`. Adds two modules. Expected: `__main__.py` 760 to under 100; 600 to 900 lines removed
overall (estimate). 8 or more small slices.

**Open questions for the plan.**

- Should the refusal type live in the CLI or reuse an engine error type?
- TNR-CLI-RUN-STATE is listed first. Is that order needed, or only convenient for `run`?

**Still owed by the full plan.** The "Rules consulted" line, the established-solutions search, the
placement table against CODEMAP, line counts before and after for each file, and design notes.
