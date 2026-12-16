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

Save the block as a script and run it with `bash`. It starts with `set -euo pipefail`, so any failed step ends the run with a non-zero exit. Do not paste it into a login shell, where `set -e` would close the shell.

```bash
set -euo pipefail

# 1. Clean checkout at the recorded G3 SHA.
G3_SHA=<recorded G3 SHA>
RELEASE_VERSION=<intended CLI release version>
# From the readiness record (g3.engine_tag and g3.engine_commit), never from a fresh lookup.
ENGINE_TAG=<g3.engine_tag>
ENGINE_COMMIT=<g3.engine_commit>
ENGINE_VERSION="${ENGINE_TAG#v}"
git clone https://github.com/decoy-data/decoy.git
cd decoy
git checkout "$G3_SHA"
test "$(git rev-parse HEAD)" = "$G3_SHA"

# 2. Build the wheel in a build venv (a clean system Python can refuse a base install).
python -m venv .build
.build/bin/python -m pip install --upgrade pip build
.build/bin/python -m build --wheel

# 3. Create a clean install venv, separate from the build venv. It is NOT
#    activated; we call into it directly so the shell environment is irrelevant.
python -m venv .smoke

# 4. Install the engine from the sibling repo (pre-publish window).
#    Once OSS.7 lands the publish pipeline, swap to:
#       .smoke/bin/pip install decoy-engine
.smoke/bin/pip install --upgrade pip
.smoke/bin/pip install "git+https://github.com/decoy-data/decoy-engine@v0.28.17"

# 5. Install the freshly-built decoy wheel.
.smoke/bin/pip install dist/*.whl

# 6. Release identity, read after the final install.
test "$(git rev-parse HEAD)" = "$G3_SHA"
TAG_COMMIT=$(git ls-remote https://github.com/decoy-data/decoy-engine "refs/tags/${ENGINE_TAG}^{}" | cut -f1)
test -n "$TAG_COMMIT"
INSTALLED_COMMIT=$(.smoke/bin/python -I -c 'import importlib.metadata as m, json; print(json.loads(m.distribution("decoy-engine").read_text("direct_url.json"))["vcs_info"]["commit_id"])')
test "$TAG_COMMIT" = "$ENGINE_COMMIT"
test "$INSTALLED_COMMIT" = "$ENGINE_COMMIT"
ENGINE_INSTALLED=$(.smoke/bin/python -I -c 'import importlib.metadata as m; print(m.version("decoy-engine"))')
test "$ENGINE_INSTALLED" = "$ENGINE_VERSION"
CLI_INSTALLED=$(.smoke/bin/decoy --version)
test "$CLI_INSTALLED" = "decoy $RELEASE_VERSION"

# 7. Smoke cells (each must exit 0).
.smoke/bin/decoy demo --json
.smoke/bin/decoy list templates --json

# 8. Canonical run cell. Use the bundled minimal template (NOT the
#    repo's examples/, which are repo-only and not in the wheel).
#    A pip wheel has no native companion, so the run opts out with --no-native.
mkdir -p smoke_run
printf 'first_name,last_name,email,ssn,account_status\nAda,Lovelace,ada@example.com,000-00-0000,active\n' > smoke_run/input.csv
.smoke/bin/decoy show template minimal --yaml > smoke_run/pipeline.yaml
cd smoke_run
# The minimal template masks with faker, which needs a mask secret.
export DECOY_MASK_SECRET=$(python -c 'import secrets;print(secrets.token_hex(32))')
../.smoke/bin/decoy run --no-native pipeline.yaml
# Run outputs land in out/pipeline/<run id>/, and LATEST names the newest run.
test -s "out/pipeline/$(cat out/pipeline/LATEST)/output.csv"
ls "out/pipeline/$(cat out/pipeline/LATEST)/"
cd ..
```

Inspect `smoke_run/out/pipeline/<LATEST>/output.csv`: the email column should be a faker-generated value, not `ada@example.com`. List the run directory and read the other files it holds.

## Steps (Windows PowerShell)

Run the block as a script file. `$ErrorActionPreference` stops on any cmdlet error, `Step` and `Capture` throw on a non-zero native exit code, and the cell throws on a missing or empty `output.csv`.

```powershell
$ErrorActionPreference = "Stop"
function Step { param([scriptblock]$Cmd) & $Cmd; if ($LASTEXITCODE -ne 0) { throw "step failed ($LASTEXITCODE): $Cmd" } }
function Capture { param([scriptblock]$Cmd) $out = & $Cmd; if ($LASTEXITCODE -ne 0) { throw "step failed ($LASTEXITCODE): $Cmd" }; ($out | Out-String).Trim() }

# 1. Clean checkout at the recorded G3 SHA.
$G3Sha = "<recorded G3 SHA>"
$ReleaseVersion = "<intended CLI release version>"
# From the readiness record (g3.engine_tag and g3.engine_commit), never from a fresh lookup.
$EngineTag = "<g3.engine_tag>"
$EngineCommit = "<g3.engine_commit>"
$EngineVersion = $EngineTag.TrimStart("v")
Step { git clone https://github.com/decoy-data/decoy.git }
Set-Location decoy
Step { git checkout $G3Sha }
if ((Capture { git rev-parse HEAD }) -ne $G3Sha) { throw "HEAD is not the G3 SHA" }

# 2. Build the wheel in a build venv.
Step { python -m venv .build }
Step { .\.build\Scripts\python.exe -m pip install --upgrade pip build }
Step { .\.build\Scripts\python.exe -m build --wheel }

# 3. Create a clean install venv, separate from the build venv.
Step { python -m venv .smoke }

# 4. Install the engine from the sibling repo (pre-publish window).
Step { .\.smoke\Scripts\pip.exe install --upgrade pip }
Step { .\.smoke\Scripts\pip.exe install "git+https://github.com/decoy-data/decoy-engine@v0.28.17" }

# 5. Install the freshly-built decoy wheel.
$wheel = Get-ChildItem dist\*.whl | Select-Object -First 1
if (-not $wheel) { throw "no wheel in dist" }
Step { .\.smoke\Scripts\pip.exe install $wheel.FullName }

# 6. Release identity, read after the final install.
if ((Capture { git rev-parse HEAD }) -ne $G3Sha) { throw "HEAD is not the G3 SHA" }
$tagCommit = ((Capture { git ls-remote https://github.com/decoy-data/decoy-engine "refs/tags/$EngineTag^{}" }) -split "\s+")[0]
if (-not $tagCommit) { throw "the D-4 tag did not peel to a commit" }
$installedCommit = Capture { .\.smoke\Scripts\python.exe -I -c "import importlib.metadata as m, json; print(json.loads(m.distribution('decoy-engine').read_text('direct_url.json'))['vcs_info']['commit_id'])" }
if ($tagCommit -ne $EngineCommit) { throw "the tag now peels to $tagCommit, not the recorded $EngineCommit" }
if ($installedCommit -ne $EngineCommit) { throw "engine commit $installedCommit is not the recorded $EngineCommit" }
$engineInstalled = Capture { .\.smoke\Scripts\python.exe -I -c "import importlib.metadata as m; print(m.version('decoy-engine'))" }
if ($engineInstalled -ne $EngineVersion) { throw "engine version $engineInstalled is not $EngineVersion" }
$cliInstalled = Capture { .\.smoke\Scripts\decoy.exe --version }
if ($cliInstalled -ne "decoy $ReleaseVersion") { throw "CLI version '$cliInstalled' is not decoy $ReleaseVersion" }

# 7. Smoke cells.
Step { .\.smoke\Scripts\decoy.exe demo --json }
Step { .\.smoke\Scripts\decoy.exe list templates --json }

# 8. Canonical run cell.
New-Item -ItemType Directory -Force smoke_run | Out-Null
"first_name,last_name,email,ssn,account_status`nAda,Lovelace,ada@example.com,000-00-0000,active" | Set-Content smoke_run\input.csv -Encoding utf8
Step { .\.smoke\Scripts\decoy.exe show template minimal --yaml | Set-Content smoke_run\pipeline.yaml -Encoding utf8 }
Set-Location smoke_run
Step { ..\.smoke\Scripts\decoy.exe run --no-native pipeline.yaml }
$latest = (Get-Content out\pipeline\LATEST).Trim()
$csv = "out\pipeline\$latest\output.csv"
if (-not (Test-Path $csv)) { throw "output.csv is missing" }
if ((Get-Item $csv).Length -le 0) { throw "output.csv is empty" }
Get-ChildItem "out\pipeline\$latest"
Set-Location ..
```

## Recording the run

After a successful run, write the G3 SHA, the CLI and engine versions, the installed engine commit, the wheel digest and the result of each step into the dated QA record. Only a signed-candidate summary from `python scripts/release/record_smoke.py` goes into the "Release candidate smoke" table of [`docs/release/smoke-log.md`](smoke-log.md). A wheel run does not.

## Failure modes seen in practice

- **Engine resolution timeout**: the `git+https://github.com/decoy-data/decoy-engine@v0.28.17` install step hits a transient GitHub error. Re-run; this is not a real failure.
- **Wheel build fails on Python 3.13+**: out of scope; OSS.1 pins 3.10-3.12.
- **`decoy show template minimal` writes color codes to stdout**: raw output (the default `.decoy` body, or YAML with `--yaml`) -- Rich highlighting is intentionally skipped so the output pipes cleanly to a file (see the command's docstring in `src/decoy/cli/templates.py`). There is no `--raw` flag; do not add `--raw` to the command (Typer will reject it with "No such option"; this was a real bug in this runbook + `release-smoke.yml` until the S3 fresh-install-smoke gate caught it by actually running the flow). If default-mode output still carries color codes, the bug is in `decoy show template`; file an issue and do not work around with `sed`.
- **`decoy show template minimal --json` doesn't decode as plain YAML**: `--json` wraps the body in a JSON envelope (`{"command": ..., "body": "<yaml>"}`); it is not a substitute for the raw mode. Use `--yaml` with no `--json` for the smoke's pipeline.yaml redirect.
- **`decoy run pipeline.yaml` exits 3 ("runtime error")**: read stderr. Common causes are a missing engine module, a wrong dependency version pinned upstream, or a real engine bug. Do not paper over with `--quiet`.
