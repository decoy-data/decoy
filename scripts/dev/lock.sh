#!/usr/bin/env bash
# Write or check requirements-dev.lock, the exact closure bootstrap.sh installs, ci/ci-tools.lock,
# the hashed wheel-only closure of the CI linters in ci/ci-tools.in, and the release locks in
# packaging_tools/locks: one hashed wheel-only runtime closure per bundle target and build.lock.
# Usage: scripts/dev/lock.sh [--check | --release]
#   --check    exit 1 if a lock is missing or stale against its inputs (pyproject.toml /
#              lock_version.sh for the dev lock, ci/ci-tools.in for the tools lock,
#              pyproject.toml and packaging_tools/release_inputs.toml for the release locks)
#   --release  write only the release locks
# Inputs: pyproject [dev,otel] for the dev lock and [all,otel] plus the spaCy range of the bundled
# NER model for the release locks, and the engine git ref (locked to its commit) and ruff pin that
# scripts/dev/lock_version.sh owns. Profile: CPython (lock_version.sh --python-minor) on x86_64 Linux, with hashes.
# Stale means a re-resolve that prefers the current pins (pip-compile style) changes
# the file. pyproject.toml is never edited here.
set -uo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT" || exit 2
LOCK=requirements-dev.lock
TOOLS_IN=ci/ci-tools.in
TOOLS_LOCK=ci/ci-tools.lock
PROFILE=scripts/dev/lock_version.sh
ENGINE_SPEC=$(bash "$PROFILE" --engine-spec)
RUFF_PIN=$(bash "$PROFILE" --ruff-pin)
PROFILE_MINOR=$(bash "$PROFILE" --python-minor)
INPUTS=packaging_tools/release_inputs.toml
BUILD_REQS='build==1.2.2\nhatchling>=1.29.0\n'   # build is the version CI installs; hatchling is pyproject's build-system floor
fail() { echo "LOCK FAIL: $1" >&2; echo "  fix: $2" >&2; exit 1; }
[ -n "$ENGINE_SPEC" ] && [ -n "$RUFF_PIN" ] && [ -n "$PROFILE_MINOR" ] || fail "cannot read the engine spec, ruff pin or python minor from $PROFILE" "report it"
command -v uv >/dev/null || fail "uv not on PATH" "install uv, https://docs.astral.sh/uv/"

compile() {  # $1 output file (its pins are kept where still valid), rest: extra uv flags
  local out=$1; shift
  printf 'decoy-engine @ %s\nruff==%s\n' "$ENGINE_SPEC" "$RUFF_PIN" |
    uv pip compile -q pyproject.toml - --extra dev --extra otel --python-version "$PROFILE_MINOR" \
      --python-platform x86_64-unknown-linux-gnu --generate-hashes \
      --custom-compile-command scripts/dev/lock.sh "$@" -o "$out"
}

compile_tools() {  # same contract as compile; --no-build refuses any sdist-only package
  local out=$1; shift
  uv pip compile -q "$TOOLS_IN" --generate-hashes --no-build --python-version 3.12 \
    --python-platform x86_64-unknown-linux-gnu --custom-compile-command scripts/dev/lock.sh \
    "$@" -o "$out"
}

# The release locks hold the third-party wheels only: the engine is built from its pinned commit
# and the native companion comes from its signed release, so neither belongs in a hashed lock.
# The bundled CPython minor is the `python` pin in release_inputs.toml, the one place it is written.
py_minor() { awk -F'"' '/^python[[:space:]]*=/ { split($2, v, "."); print v[1] "." v[2]; exit }' "$INPUTS"; }

# The spaCy range the bundled NER model was built for, the one `spacy_range` in release_inputs.toml.
# The release locks pin it so a spaCy the model cannot load never passes the lock.
spacy_range() { awk -F'"' '/^spacy_range[[:space:]]*=/ { print $2; exit }' "$INPUTS"; }

compile_release() {  # $1 uv python-platform, $2 output file, rest: extra uv flags
  local plat=$1 out=$2 minor spacy; shift 2
  minor=$(py_minor)
  [ -n "$minor" ] || fail "no python pin in $INPUTS" "restore the python = \"x.y.z\" line"
  spacy=$(spacy_range)
  [ -n "$spacy" ] || fail "no spacy_range in $INPUTS" "restore the spacy_range line of [ner_model]"
  printf 'decoy-engine @ %s\nspacy%s\n' "$ENGINE_SPEC" "$spacy" |
    uv pip compile -q pyproject.toml - --extra all --extra otel \
      --python-version "$minor" --python-platform "$plat" \
      --generate-hashes --no-build --no-emit-package decoy-engine \
      --custom-compile-command "scripts/dev/lock.sh (--python-platform $plat --python-version $minor)" \
      "$@" -o "$out"
}
compile_linux_x86_64() { compile_release x86_64-unknown-linux-gnu "$@"; }
compile_linux_aarch64() { compile_release aarch64-unknown-linux-gnu "$@"; }
compile_macos_arm64() { compile_release aarch64-apple-darwin "$@"; }

compile_build() {  # same contract as compile; pure-Python wheels, so one platform serves every runner
  local out=$1 minor; shift
  minor=$(py_minor)
  printf '%b' "$BUILD_REQS" |
    uv pip compile -q - --python-version "$minor" --python-platform x86_64-unknown-linux-gnu \
      --generate-hashes --no-build \
      --custom-compile-command "scripts/dev/lock.sh (--python-version $minor)" "$@" -o "$out"
}

write_release() {
  mkdir -p packaging_tools/locks
  compile_linux_x86_64 packaging_tools/locks/runtime-linux-x86_64.lock || fail "uv pip compile failed for the linux-x86_64 lock" "read the uv error above"
  compile_linux_aarch64 packaging_tools/locks/runtime-linux-aarch64.lock || fail "uv pip compile failed for the linux-aarch64 lock" "read the uv error above"
  compile_macos_arm64 packaging_tools/locks/runtime-macos-arm64.lock || fail "uv pip compile failed for the macos-arm64 lock" "read the uv error above"
  compile_build packaging_tools/locks/build.lock || fail "uv pip compile failed for build.lock" "read the uv error above"
}

check_one() {  # $1 lock, $2 compile function, $3 what the lock is stale against
  local lock=$1 fn=$2 against=$3
  [ -f "$lock" ] || fail "$lock is missing" "git checkout $lock (regenerate only with scripts/dev/lock.sh)"
  cp "$lock" "$tmp/lock"
  # Offline first so a warm cache needs no network; a git tag still has to be resolved online.
  if ! "$fn" "$tmp/lock" --offline 2>/dev/null; then
    cp "$lock" "$tmp/lock"
    "$fn" "$tmp/lock" 2>"$tmp/err" ||
      fail "cannot re-resolve $lock: $(tail -n 1 "$tmp/err")" "check network and engine repo access, then rerun"
  fi
  diff -u "$lock" "$tmp/lock" >"$tmp/diff" ||
    fail "$lock is stale against $against: $(grep -c '^[-+][a-z]' "$tmp/diff") changed line(s)" \
      "do not edit the lock on a worker branch; report it (owner regenerates with scripts/dev/lock.sh)"
}

case ${1:-} in
  "") compile "$LOCK" || fail "uv pip compile failed" "read the uv error above"
      compile_tools "$TOOLS_LOCK" || fail "uv pip compile failed for $TOOLS_LOCK" "read the uv error above"
      write_release
      echo "lock.sh: wrote $LOCK, $TOOLS_LOCK and the release locks" >&2 ;;
  --release) write_release; echo "lock.sh: wrote the release locks" >&2 ;;
  --check)
    tmp=$(mktemp -d "${TMPDIR:-/tmp}/lock.XXXXXX"); trap 'rm -rf -- "$tmp"' EXIT
    check_one "$LOCK" compile "pyproject.toml / $PROFILE"
    check_one "$TOOLS_LOCK" compile_tools "$TOOLS_IN"
    check_one packaging_tools/locks/runtime-linux-x86_64.lock compile_linux_x86_64 "pyproject.toml / $INPUTS"
    check_one packaging_tools/locks/runtime-linux-aarch64.lock compile_linux_aarch64 "pyproject.toml / $INPUTS"
    check_one packaging_tools/locks/runtime-macos-arm64.lock compile_macos_arm64 "pyproject.toml / $INPUTS"
    check_one packaging_tools/locks/build.lock compile_build "$INPUTS"
    echo "LOCK OK: $LOCK, $TOOLS_LOCK and the release locks re-resolve unchanged from pyproject.toml, $PROFILE, $TOOLS_IN and $INPUTS" ;;
  *) sed -n 2,9p "$0"; exit 2 ;;
esac
