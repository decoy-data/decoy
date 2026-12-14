# Fresh-install smoke runbook

This is the human-runnable version of `.github/workflows/release-smoke.yml`. Run it on a fresh Windows, macOS, or Linux box before tagging a release candidate. The OS matrix lives in OSS.7's publish pipeline (which extends this runbook to Windows + macOS CI); until then, this is what the human does by hand.

## What this proves

The OSS-CLI launch README §8 calls out R2 as the highest-impact unmitigated risk: "canonical smoke run has zero recorded executions on a fresh `pip install`." This runbook plus the CI workflow retires R2 by producing a recorded green run on a fresh venv at every release.

A green run end-to-end means:

1. The wheel builds via `hatchling`.
2. The wheel installs into a clean venv (no source tree visible to Python).
3. The console script `decoy` is wired (the `[project.scripts]` entry).
4. `decoy --version` runs and prints.
5. `decoy demo --json` runs end-to-end and exits 0.
6. `decoy list templates --json` returns the bundled set (5 entries, no `graph`).
7. `decoy run` against the bundled `minimal` template + a tmp CSV writes a masked output file.

Steps 5 + 6 + 7 exercise the engine import path; if `decoy-engine` is broken on the target Python version, steps 5-7 fail visibly and the release is held.

## Prerequisites

- Python 3.10, 3.11, or 3.12 installed and on `PATH`.
- `pip` and `venv` available.
- Network access to GitHub (for the pre-publish engine install via `git+https`).
- The recorded G3 SHA for the release (see `docs/release/gates.md`). The wheel is always built from that commit in a clean checkout.
- The engine spec is the one `scripts/dev/lock_version.sh --engine-spec` prints. Every install line below must carry exactly that string.

## Steps (Linux + macOS)

```bash
# 1. Clean checkout at the recorded G3 SHA.
G3_SHA=<recorded G3 SHA>
git clone https://github.com/decoy-data/decoy.git
cd decoy
git checkout "$G3_SHA"
test "$(git rev-parse HEAD)" = "$G3_SHA"

# 2. Build the wheel.
python -m pip install --upgrade pip build
python -m build --wheel

# 3. Create a clean install venv (NOT activated; we call into it
#    directly so the shell environment is irrelevant).
python -m venv .smoke

# 4. Install the engine from the sibling repo (pre-publish window).
#    Once OSS.7 lands the publish pipeline, swap to:
#       .smoke/bin/pip install decoy-engine
.smoke/bin/pip install --upgrade pip
.smoke/bin/pip install "git+https://github.com/decoy-data/decoy-engine@v0.28.16"

# 4b. At G3 the installed engine commit must equal the peeled D-4 tag.
ENGINE_TAG=v0.28.16
INSTALLED_COMMIT=$(.smoke/bin/python -I -c 'import importlib.metadata as m, json; print(json.loads(m.distribution("decoy-engine").read_text("direct_url.json"))["vcs_info"]["commit_id"])')
TAG_COMMIT=$(git ls-remote https://github.com/decoy-data/decoy-engine "refs/tags/${ENGINE_TAG}^{}" | cut -f1)
test -n "$TAG_COMMIT" && test "$INSTALLED_COMMIT" = "$TAG_COMMIT"

# 5. Install the freshly-built decoy wheel.
.smoke/bin/pip install dist/*.whl

# 6. Smoke cells (each must exit 0).
.smoke/bin/decoy --version
.smoke/bin/decoy demo --json
.smoke/bin/decoy list templates --json

# 6b. The CLI version is the release version and the installed engine is the pinned one.
test "$(.smoke/bin/decoy --version)" = "decoy $(.smoke/bin/python -I -c 'import decoy; print(decoy.__version__)')"
.smoke/bin/python -I -c 'import importlib.metadata as m; print("decoy-engine", m.version("decoy-engine"))'

# 7. Canonical run cell. Use the bundled minimal template (NOT the
#    repo's examples/, which are repo-only and not in the wheel).
#    A pip wheel has no native companion, so the run opts out with --no-native.
mkdir -p smoke_run
printf 'first_name,last_name,email,ssn,account_status\nAda,Lovelace,ada@example.com,000-00-0000,active\n' > smoke_run/input.csv
.smoke/bin/decoy show template minimal --yaml > smoke_run/pipeline.yaml
cd smoke_run
../.smoke/bin/decoy run --no-native pipeline.yaml
# Run outputs land in out/pipeline/<run id>/, and LATEST names the newest run.
test -s "out/pipeline/$(cat out/pipeline/LATEST)/output.csv" && echo "OK: output.csv written"
ls "out/pipeline/$(cat out/pipeline/LATEST)/"
cd ..
```

Inspect `smoke_run/out/pipeline/<LATEST>/output.csv`: the email column should be a faker-generated value, not `ada@example.com`. List the run directory and read the other files it holds.

## Steps (Windows PowerShell)

```powershell
# 1. Clean checkout at the recorded G3 SHA.
$G3Sha = "<recorded G3 SHA>"
git clone https://github.com/decoy-data/decoy.git
Set-Location decoy
git checkout $G3Sha

# 2. Build the wheel.
python -m pip install --upgrade pip build
python -m build --wheel

# 3. Create a clean install venv.
python -m venv .smoke

# 4. Install the engine from the sibling repo (pre-publish window).
.\.smoke\Scripts\pip.exe install --upgrade pip
.\.smoke\Scripts\pip.exe install "git+https://github.com/decoy-data/decoy-engine@v0.28.16"

# 5. Install the freshly-built decoy wheel.
Get-ChildItem dist\*.whl | ForEach-Object {
    .\.smoke\Scripts\pip.exe install $_.FullName
}

# 6. Smoke cells.
.\.smoke\Scripts\decoy.exe --version
.\.smoke\Scripts\decoy.exe demo --json
.\.smoke\Scripts\decoy.exe list templates --json

# 7. Canonical run cell.
New-Item -ItemType Directory -Force smoke_run | Out-Null
"first_name,last_name,email,ssn,account_status`nAda,Lovelace,ada@example.com,000-00-0000,active" | Set-Content smoke_run\input.csv -Encoding utf8
.\.smoke\Scripts\decoy.exe show template minimal --yaml | Set-Content smoke_run\pipeline.yaml -Encoding utf8
Set-Location smoke_run
..\.smoke\Scripts\decoy.exe run --no-native pipeline.yaml
$latest = (Get-Content out\pipeline\LATEST).Trim()
if ((Get-Item "out\pipeline\$latest\output.csv").Length -gt 0) { Write-Output "OK: output.csv written" }
Get-ChildItem "out\pipeline\$latest"
Set-Location ..
```

## Recording the run

After a successful run, write the G3 SHA, the CLI and engine versions, the installed engine commit, the wheel digest and the result of each step into the dated QA record. Only a signed-candidate summary from `python scripts/release/record_smoke.py` goes into the "Release candidate smoke" table of [`docs/release/smoke-log.md`](smoke-log.md). A wheel run does not.

## Failure modes seen in practice

- **Engine resolution timeout**: the `git+https://github.com/decoy-data/decoy-engine@v0.28.16` install step hits a transient GitHub error. Re-run; this is not a real failure.
- **Wheel build fails on Python 3.13+**: out of scope; OSS.1 pins 3.10-3.12.
- **`decoy show template minimal` writes color codes to stdout**: raw output (the default `.decoy` body, or YAML with `--yaml`) -- Rich highlighting is intentionally skipped so the output pipes cleanly to a file (see the command's docstring in `src/decoy/cli/templates.py`). There is no `--raw` flag; do not add `--raw` to the command (Typer will reject it with "No such option"; this was a real bug in this runbook + `release-smoke.yml` until the S3 fresh-install-smoke gate caught it by actually running the flow). If default-mode output still carries color codes, the bug is in `decoy show template`; file an issue and do not work around with `sed`.
- **`decoy show template minimal --json` doesn't decode as plain YAML**: `--json` wraps the body in a JSON envelope (`{"command": ..., "body": "<yaml>"}`); it is not a substitute for the raw mode. Use `--yaml` with no `--json` for the smoke's pipeline.yaml redirect.
- **`decoy run pipeline.yaml` exits 3 ("runtime error")**: read stderr. Common causes are a missing engine module, a wrong dependency version pinned upstream, or a real engine bug. Do not paper over with `--quiet`.
