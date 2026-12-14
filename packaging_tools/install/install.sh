#!/bin/sh
# Decoy CLI installer: self-hosted, signed, per-platform bundle.
#
# Lays down a managed, self-contained runtime (bundled CPython + matched
# engine/native/CLI wheels) under ~/.decoy and a `decoy` launcher on PATH. The user
# brings no Python of their own.
#
# Trust model (config-secrets-and-supply-chain + security): this script arrives over
# TLS from the Decoy host and PINS the release public key inline. It verifies the
# hosted version document's Ed25519 signature AND the bundle's Ed25519 signature AND a
# SHA-256 checksum against the signed document BEFORE anything is laid down. The
# signature is the raw Ed25519 signature produced by `decoy.distribution.signing` /
# `packaging_tools.sign_release`, so `openssl pkeyutl -verify -rawin` checks the exact same
# bytes `decoy upgrade` checks. A failed signature OR checksum is a HARD REFUSAL, never
# a warning-and-continue. Established methodology: Ed25519 via openssl; no hand-rolled
# verification.
#
# Freshness (TUF-style timestamp "version"/"expires"): the signed document carries a
# monotonic `serial` and an `expires` deadline. An expired document is refused, and the
# highest accepted serial / newest latest are kept in $DECOY_HOME/trust_state.json (shared
# with `decoy upgrade`, decoy.distribution.installer) so a replayed older signed document
# cannot freeze or downgrade a client.
#
# Usage:
#   curl -LsSf https://trydecoy.com/cli/install.sh | sh
#   sh install.sh [--version X.Y.Z] [--replace] [uninstall]
#
# --replace installs a new runtime beside an existing one (the recovery `decoy upgrade` names
# when the update channel changes format or its key). It deletes nothing: retained versions,
# settings.json and a valid trust_state.json stay as they are.
#
# Env overrides (also used by the test harness):
#   DECOY_HOME            install root (default: ~/.decoy)
#   DECOY_BIN_DIR         launcher dir on PATH (default: ~/.local/bin)
#   DECOY_NO_MODIFY_PATH  set to 1 to leave your shell startup files alone and only print the
#                         PATH line (default: add one marked block when the dir is not on PATH)
#   DECOY_VERSION_URL     version document URL (default: the hosted endpoint)
#   DECOY_BUNDLE_BASE     base for pinned (non-latest) bundles: <base>/v<version>/decoy-<version>-<target>.tar.gz
#                         (default: the GitHub release downloads of decoy-data/decoy)
#   DECOY_RELEASE_PUBKEY_FILE  override the pinned key (dev/test builds ONLY: honored solely
#                         while PINNED_PUBKEY below is still the placeholder, with a loud
#                         warning; ignored with a warning once a release injects the real key)
#   DECOY_LOCAL_BUNDLE    install from a local tarball instead of downloading (offline)
set -eu

DEFAULT_VERSION_URL="https://trydecoy.com/cli/version.json"
DEFAULT_BUNDLE_BASE="https://github.com/decoy-data/decoy/releases/download"
DECOY_HOME="${DECOY_HOME:-$HOME/.decoy}"
DECOY_BIN_DIR="${DECOY_BIN_DIR:-$HOME/.local/bin}"
DECOY_VERSION_URL="${DECOY_VERSION_URL:-$DEFAULT_VERSION_URL}"

# --- pinned release public key -------------------------------------------------
# DEV/PLACEHOLDER key. Replaced at launch with the real release key's public half
# (generated once in the release secret store; see packaging_tools/README.md). The matching
# private key signs the version document and every bundle.
PINNED_PUBKEY='-----BEGIN PUBLIC KEY-----
__DECOY_RELEASE_PUBLIC_KEY__
-----END PUBLIC KEY-----'

# Same release key as PINNED_PUBKEY, as the base64 ssh-ed25519 blob that ssh-keygen -Y verify
# reads (it cannot import the PEM). `packaging_tools/sign_release.py inject-keys` fills both and
# `check-keys` proves they are one key.
PINNED_SSH_PUBKEY='__DECOY_RELEASE_SSH_PUBLIC_KEY__'

# Known answer for the SSHSIG route: a throwaway key (private half discarded) signed the one
# byte 0x72 in namespace decoy-release. A verifier that accepts it and rejects 0x73 is real.
KAT_SSH_PUBKEY='AAAAC3NzaC1lZDI1NTE5AAAAIH7vnyAF/LccI7MtEWXzWlBQ2gudYsUsOWkcHtw5FX25'
KAT_SSHSIG='-----BEGIN SSH SIGNATURE-----
U1NIU0lHAAAAAQAAADMAAAALc3NoLWVkMjU1MTkAAAAgfu+fIAX8txwjsy0RZfNaUFDaC5
1ixSw5aRwe3DkVfbkAAAANZGVjb3ktcmVsZWFzZQAAAAAAAAAGc2hhNTEyAAAAUwAAAAtz
c2gtZWQyNTUxOQAAAEB+iuN19bqZQ1G1GtU7swHFU6KZmfoimlg1V+XtaVZ0Sl2l+VEFk8
8E3UhqgWQjknqU9A958r4mZ/pn8MmDXyUC
-----END SSH SIGNATURE-----'

die() { printf 'decoy install: %s\n' "$*" >&2; exit 1; }
info() { printf 'decoy install: %s\n' "$*" >&2; }
need() { command -v "$1" >/dev/null 2>&1 || die "required tool not found: $1"; }

detect_target() {
  _os=$(uname -s 2>/dev/null || echo unknown)
  _arch=$(uname -m 2>/dev/null || echo unknown)
  case "$_arch" in
    x86_64|amd64) _arch=x86_64 ;;
    aarch64) _arch=aarch64 ;;
    arm64) _arch=arm64 ;;
  esac
  case "$_os" in
    Linux)
      case "$_arch" in
        x86_64) echo linux-x86_64 ;;
        aarch64) echo linux-aarch64 ;;
        *) echo "" ;;
      esac ;;
    Darwin)
      case "$_arch" in
        arm64) echo macos-arm64 ;;
        # macOS Intel is intentionally unsupported at launch (not in the matrix).
        *) echo "" ;;
      esac ;;
    # Windows is gated off the advertised matrix this cycle (POSIX-shaped managed
    # runtime; the Windows lifecycle is unverified). Refuse rather than install an
    # unrunnable path. See docs/distribution/decisions/2026-10-26-windows-target-gated.md.
    MINGW*|MSYS*|CYGWIN*|Windows_NT) echo "" ;;
    *) echo "" ;;
  esac
}

fetch() {
  # fetch URL OUTFILE -- curl or wget, failing loudly on HTTP error.
  if command -v curl >/dev/null 2>&1; then
    curl -LsSf "$1" -o "$2"
  elif command -v wget >/dev/null 2>&1; then
    wget -q "$1" -O "$2"
  else
    die "need curl or wget to download"
  fi
}

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | cut -d' ' -f1
  else
    shasum -a 256 "$1" | cut -d' ' -f1
  fi
}

verify_sig() {
  # verify_sig DATA_FILE SIG_B64_FILE PUBKEY_PEM -- raw detached Ed25519 via openssl.
  # Returns non-zero on any failure; the caller turns that into a hard refusal.
  _raw="$(mktemp)"
  openssl base64 -d -A -in "$2" -out "$_raw" 2>/dev/null || { rm -f "$_raw"; return 1; }
  if openssl pkeyutl -verify -pubin -inkey "$3" -rawin -in "$1" -sigfile "$_raw" >/dev/null 2>&1; then
    rm -f "$_raw"; return 0
  fi
  rm -f "$_raw"; return 1
}

# Whitespace-tolerant so it reads both the signed canonical document and the Python-written
# trust_state.json whatever its spacing; an unmatched field is empty and callers fail closed.
json_top_number() { grep -oE "\"$2\"[[:space:]]*:[[:space:]]*[0-9]+" "$1" | head -n1 | sed 's/.*://;s/[[:space:]]//g'; }
# Extract one string field from CANONICAL (sorted, compact) JSON. Safe because the
# document is emitted by decoy.distribution.version_document in canonical form and the values
# (version strings, hex, URLs) contain no '"' or '}'.
json_top_string() { grep -o "\"$2\":\"[^\"]*\"" "$1" | head -n1 | sed 's/.*":"//;s/"$//'; }
json_artifact_field() {
  # json_artifact_field FILE TARGET FIELD
  grep -o "\"$2\":{[^}]*}" "$1" | head -n1 \
    | grep -o "\"$3\":\"[^\"]*\"" | head -n1 | sed 's/.*":"//;s/"$//'
}

# --- PATH setup through our own env files (rustup pattern) ----------------------------
# Install writes $DECOY_HOME/env (POSIX sh) and $DECOY_HOME/env.fish. They put the launcher dir on
# PATH, and only when it is missing. Each shell startup file gets ONE appended line that loads the
# env file. `rc_append` is the only code that writes a startup file, and it only appends with `>>`:
# no rename, rewrite, delete or mode change, so a user's links, modes and lines stay as they are.
# Uninstall never writes a startup file; it names the files that hold the line. No function here
# calls `exit`: a failure is reported and the caller prints the manual PATH line.
NL="$(printf '\n_')"; NL="${NL%_}"
FISH_CONF="${XDG_CONFIG_HOME:-${HOME:-}/.config}/fish/conf.d/decoy.fish"

# abs_path P: P as an absolute path, without needing it to exist.
abs_path() { case "$1" in /*) printf '%s' "$1" ;; *) printf '%s/%s' "$PWD" "${1#./}" ;; esac; }
# sq / fq: quote one string for a POSIX / fish single-quoted word.
sq() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }
fq() { printf "'%s'" "$(printf '%s' "$1" | sed "s/[\\\\']/\\\\&/g")"; }

path_env_init() {
  ENV_BIN="$(abs_path "$DECOY_BIN_DIR")"
  ENV_SH="$(abs_path "$DECOY_HOME")/env"
  ENV_FISH="$(abs_path "$DECOY_HOME")/env.fish"
}

# path_safe: 0 when every input is safe to put in a startup file or a line-based scan.
path_safe() {
  case "${HOME:-}" in /*) ;; *) info "HOME is empty or not absolute"; return 1 ;; esac
  # The raw values come first: $(...) in abs_path drops a trailing newline from the derived ones.
  for _v in "$HOME" "${ZDOTDIR:-}" "${XDG_CONFIG_HOME:-}" "$DECOY_HOME" "$DECOY_BIN_DIR" "$ENV_SH" "$ENV_FISH" "$ENV_BIN"; do
    case "$_v" in *"$NL"*) info "a path has a newline in it"; return 1 ;; esac
  done
}

# env_text sh|fish|conf: the exact text of a file we own. sh and fish are the env files for the
# launcher dir $ENV_BIN; conf is the fish startup file that loads env.fish.
env_text() {
  if [ "$1" = conf ]; then
    printf '%s\n' "$(profile_line fish)"
  elif [ "$1" = fish ]; then
    printf 'if not contains -- %s $PATH\n    set -gx PATH %s $PATH\nend\n' "$(fq "$ENV_BIN")" "$(fq "$ENV_BIN")"
  else
    printf '#!/bin/sh\ncase ":${PATH}:" in\n    *:%s:*) ;;\n    *) export PATH=%s:"$PATH" ;;\nesac\n' \
      "$(sq "$ENV_BIN")" "$(sq "$ENV_BIN")"
  fi
}
# profile_line sh|fish: the one line a startup file gets. It is a no-op once the env file is gone.
profile_line() {
  if [ "$1" = fish ]; then printf 'test -f %s; and source %s' "$(fq "$ENV_FISH")" "$(fq "$ENV_FISH")"
  else printf "if [ -f %s ]; then . %s; fi" "$(sq "$ENV_SH")" "$(sq "$ENV_SH")"; fi
}

# put_owned KIND FILE: make FILE hold env_text KIND. Absent: write a temp file beside it and link
# it in (`ln` never replaces anything). Present: fine only when the bytes already match.
# Anything else is left alone and named in $OWNED_BAD; the caller then prints only the manual step.
put_owned() {
  if [ ! -e "$2" ] && [ ! -L "$2" ]; then
    _d="$(dirname "$2")"
    mkdir -p "$_d" 2>/dev/null || { OWNED_BAD="$2"; return 1; }
    _t="$(mktemp "$_d/.decoy-own.XXXXXX" 2>/dev/null)" || { OWNED_BAD="$2"; return 1; }
    env_text "$1" > "$_t" 2>/dev/null && chmod 644 "$_t" 2>/dev/null && ln "$_t" "$2" 2>/dev/null
    _r=$?
    rm -f "$_t"
    [ "$_r" = 0 ] || [ -e "$2" ] || { OWNED_BAD="$2"; return 1; }
  fi
  env_text "$1" | cmp -s - "$2" 2>/dev/null || { info "left $2 alone: it is not the file we write"; OWNED_BAD="$2"; return 1; }
}

# rc_append FILE: the ONLY writer of a startup file. Present line = done. Otherwise append the
# line (after a newline if the last byte is not one) with `>>`, creating an absent file.
rc_append() {
  _line="$(profile_line sh)"; _lead=""
  if [ -e "$1" ] || [ -L "$1" ]; then
    [ -f "$1" ] || { info "skipped $1: not a regular file"; return 1; }
    { [ -r "$1" ] && [ -w "$1" ]; } || { info "cannot read and write $1"; return 1; }
    if grep -qxF -- "$_line" "$1" 2>/dev/null; then return 0; fi
    if [ -s "$1" ] && [ -n "$(tail -c1 "$1" 2>/dev/null)" ]; then _lead="$NL"; fi
  else
    mkdir -p "$(dirname "$1")" 2>/dev/null || { info "could not create the folder for $1"; return 1; }
  fi
  printf '%s%s\n' "$_lead" "$_line" >> "$1" 2>/dev/null || { info "could not write $1"; return 1; }
}

# profile_each SHELL CALLBACK: call CALLBACK with each startup file SHELL reads, one quoted
# argument per call. The only list of candidate files.
profile_each() {
  case "$1" in
    zsh) "$2" "${ZDOTDIR:-$HOME}/.zshrc" ;;
    bash) "$2" "$HOME/.bashrc"
          if [ -f "$HOME/.bash_profile" ]; then "$2" "$HOME/.bash_profile"
          elif [ -f "$HOME/.bash_login" ]; then "$2" "$HOME/.bash_login"
          else "$2" "$HOME/.profile"; fi ;;
    fish) "$2" "$FISH_CONF" ;;
    *)    "$2" "$HOME/.profile" ;;
  esac
}

# install_one FILE: one startup file; a failure is recorded in $PATH_FAILED, never fatal.
install_one() {
  if [ "$1" = "$FISH_CONF" ]; then put_owned conf "$1" || PATH_FAILED="$PATH_FAILED $1"
  else rc_append "$1" || PATH_FAILED="$PATH_FAILED $1"; fi
  return 0
}

# setup_path: 0 only when the env files exist and every chosen startup file holds the line.
setup_path() {
  path_safe || return 1
  PATH_FAILED=""; OWNED_BAD=""
  put_owned sh "$ENV_SH" && put_owned fish "$ENV_FISH" || { PATH_FAILED="$OWNED_BAD"; return 1; }
  _sn="${SHELL:-}"; profile_each "${_sn##*/}" install_one
  [ -z "$PATH_FAILED" ] || { info "could not set up:$PATH_FAILED"; return 1; }
  info "added $DECOY_BIN_DIR to your PATH through $ENV_SH"
  info "open a new shell to use it. DECOY_NO_MODIFY_PATH=1 skips this."
}

# print_path_hint: the manual step, quoted for the user's shell.
print_path_hint() {
  info "add $DECOY_BIN_DIR to your PATH, then restart your shell:"
  case "${SHELL:-}" in
    */fish) info "  set -gx PATH $(fq "$ENV_BIN") \$PATH" ;;
    *)      info "  export PATH=$(sq "$ENV_BIN"):\"\$PATH\"" ;;
  esac
}

# report_one FILE: uninstall names a startup file that still holds our line; it never edits it.
# The fish startup file is ours only when its bytes match, and then it is removed.
report_one() {
  case "$_seen" in *"|$1|"*) return 0 ;; esac
  _seen="$_seen|$1|"
  if [ "$1" = "$FISH_CONF" ]; then
    if [ -f "$1" ] && env_text conf | cmp -s - "$1" 2>/dev/null; then rm -f "$1" 2>/dev/null && info "removed $1"; fi
  elif [ -f "$1" ] && grep -qxF -- "$(profile_line sh)" "$1" 2>/dev/null; then
    printf '%s still has the decoy PATH line. It does nothing now; delete this exact line:\n  %s\n' "$1" "$(profile_line sh)"
  fi
  return 0
}

uninstall() {
  path_env_init
  info "removing $DECOY_HOME and $DECOY_BIN_DIR/decoy"
  rm -f "$DECOY_BIN_DIR/decoy"
  rm -rf "$DECOY_HOME"
  if path_safe; then
    _seen=""
    for _s in bash zsh fish sh; do profile_each "$_s" report_one; done
  fi
  info "uninstalled."
  exit 0
}

ACTION=install
PIN_VERSION=""
REPLACE=0
while [ $# -gt 0 ]; do
  case "$1" in
    uninstall) ACTION=uninstall ;;
    --replace) REPLACE=1 ;;
    --version) shift; PIN_VERSION="${1:-}" ;;
    --version=*) PIN_VERSION="${1#--version=}" ;;
    -h|--help) printf 'usage: install.sh [--version X.Y.Z] [--replace] [uninstall]\n'; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
  shift
done

# uninstall deletes the whole home: never as a side effect of the flag that keeps it.
if [ "$ACTION" = uninstall ] && [ "$REPLACE" = 1 ]; then
  die "--replace cannot be combined with uninstall"
fi
[ "$ACTION" = uninstall ] && uninstall

need openssl
need tar
need mktemp

FRESHNESS_DOC=""
TARGET=$(detect_target)
[ -n "$TARGET" ] || die "unsupported platform ($(uname -s)/$(uname -m)). Supported: linux-x86_64, linux-aarch64, macos-arm64. (macOS Intel and Windows are not supported at launch.)"
info "target: $TARGET"

# First-install-only bootstrap (Cam decision). This script lays down a FRESH runtime and
# REFUSES to replace an existing one: it never moves aside, deletes, or overwrites a
# managed runtime, so it has no backup/restore/signal-trap recovery to get wrong. All
# same-version repair and every upgrade go through `decoy upgrade`, which stages a fresh
# version dir and flips `current` atomically (decoy.distribution.installer). Refuse early,
# before any download or extraction, so an existing install is never even partially touched.
VERSIONS="$DECOY_HOME/versions"
has_version_dir() {
  [ -d "$VERSIONS" ] || return 1
  for _d in "$VERSIONS"/*/; do
    # A glob with no match leaves the literal pattern, which -d rejects; default globbing
    # also excludes dot dirs, so .incoming/.staging never count as an existing install.
    if [ -d "$_d" ]; then
      return 0
    fi
  done
  return 1
}
EXISTING=0
if [ -e "$DECOY_HOME/current" ] || [ -L "$DECOY_HOME/current" ] || has_version_dir; then
  EXISTING=1
fi
# --replace is the one way to install over an existing home. It still deletes nothing (the new
# runtime lands in a fresh slot and `current` flips), and it needs a runtime to replace.
if [ "$REPLACE" = 1 ] && [ "$EXISTING" = 0 ]; then
  die "replace_no_existing_install: no existing Decoy install; run this installer without --replace for a normal install"
fi
if [ "$EXISTING" = 1 ] && [ "$REPLACE" = 0 ]; then
  info "an existing Decoy runtime is installed at $DECOY_HOME."
  info "this bootstrap installs only; it will NOT replace an existing runtime."
  info "to install this release over it and keep your settings, run:  sh install.sh --replace"
  # Print a command that runs NOW: an interrupted first install can leave versions/<v>
  # with no `current` and no PATH launcher, where a bare `decoy upgrade` is not found.
  RECOVER=""
  if [ -x "$DECOY_HOME/current/decoy" ]; then
    RECOVER="$DECOY_HOME/current/decoy"
  else
    for _d in "$VERSIONS"/*/; do
      if [ -x "${_d}decoy" ]; then RECOVER="${_d}decoy"; break; fi
    done
  fi
  if [ -n "$RECOVER" ]; then
    info "to upgrade, run:  \"$RECOVER\" upgrade"
    info "to repair, run:   \"$RECOVER\" upgrade --force"
  else
    info "no runnable runtime was found under $VERSIONS; remove it first with: sh install.sh uninstall"
  fi
  info "to remove it first, run:    sh install.sh uninstall"
  die "refusing to overwrite an existing install"
fi

WORK=$(mktemp -d)
INCOMING=""
cleanup() {
  # First-install-only: nothing existing is ever moved aside, so cleanup just drops the
  # temp workdir and any quarantine dir. There is no backup/restore window to recover, so
  # an EXIT-only trap is enough -- an interruption can at worst leak a temp dir, never
  # strand `current` (which is only ever changed by the single atomic flip below).
  rm -rf "$WORK" "${INCOMING:-/nonexistent}"
}
trap cleanup EXIT

# Pinned key -> PEM file (test override allowed).
# The marker is split so the release step's placeholder substitution cannot rewrite this test.
PUBKEY="$WORK/pub.pem"
case "$PINNED_PUBKEY" in
  *"__DECOY_RELEASE_PUBLIC""_KEY__"*) KEY_IS_PLACEHOLDER=1 ;;
  *) KEY_IS_PLACEHOLDER=0 ;;
esac
if [ -n "${DECOY_RELEASE_PUBKEY_FILE:-}" ] && [ "$KEY_IS_PLACEHOLDER" = 1 ]; then
  info "WARNING: trusting the release key from DECOY_RELEASE_PUBKEY_FILE=$DECOY_RELEASE_PUBKEY_FILE instead of a pinned key. This is a dev/test build; never do this with a real install."
  cp "$DECOY_RELEASE_PUBKEY_FILE" "$PUBKEY"
else
  if [ -n "${DECOY_RELEASE_PUBKEY_FILE:-}" ]; then
    info "WARNING: DECOY_RELEASE_PUBKEY_FILE is set but IGNORED: this installer pins its release key and an environment variable cannot replace the trust anchor."
  fi
  printf '%s\n' "$PINNED_PUBKEY" > "$PUBKEY"
fi

pin_fingerprint() {
  # pin_fingerprint PEM_FILE -- print the key id `decoy.distribution.signing.fingerprint` gives:
  # sha256 of the raw 32-byte Ed25519 key. Portable (GNU and BSD/LibreSSL): no `openssl pkey`, no
  # pipeline that could hide a failed stage. Each step writes a file and its own status is
  # checked, because `set -e` only sees the last command of a pipeline. The DER must be exactly
  # the 44-byte Ed25519 SubjectPublicKeyInfo: a 12-byte fixed prefix, then the key.
  _b64="$WORK/pin.b64"; _der="$WORK/pin.der"; _head="$WORK/pin.head"; _hex="$WORK/pin.hex"; _key="$WORK/pin.key"
  sed -e '/^-----/d' -e 's/[[:space:]]//g' "$1" > "$_b64" || return 1
  openssl base64 -d -A -in "$_b64" -out "$_der" 2>/dev/null || return 1
  _len=$(wc -c < "$_der") || return 1
  _len=$(printf '%s' "$_len" | tr -d ' ') || return 1
  [ "$_len" = 44 ] || return 1
  dd if="$_der" of="$_head" bs=1 count=12 2>/dev/null || return 1
  od -An -tx1 "$_head" > "$_hex" || return 1
  _prefix=$(tr -d ' \n' < "$_hex") || return 1
  [ "$_prefix" = 302a300506032b6570032100 ] || return 1
  dd if="$_der" of="$_key" bs=1 skip=12 count=32 2>/dev/null || return 1
  _fp=$(sha256_of "$_key") || return 1
  case "$_fp" in *[!0-9a-f]*) return 1 ;; esac
  [ "${#_fp}" = 64 ] || return 1
  printf '%s\n' "$_fp"
}

refuse_if_pin_revoked() {
  # --replace only: the home records the keys it revoked, so an installer that pins one of them
  # is out of date. Refuse before any download. Only the "revoked_keys" array is searched, so
  # the same text elsewhere in the file (another field) does not match.
  [ -e "$DECOY_HOME/trust_state.json" ] || return 0
  _fp=$(pin_fingerprint "$PUBKEY") || die "cannot read the pinned release key; download the latest installer"
  _arr="$WORK/revoked.txt"
  if grep -o '"revoked_keys"[[:space:]]*:[[:space:]]*\[[^]]*\]' "$DECOY_HOME/trust_state.json" > "$_arr"; then
    :
  else
    # grep exits 1 when the array is absent (nothing revoked); any other status is a real error.
    [ "$?" = 1 ] || die "could not read $DECOY_HOME/trust_state.json"
    return 0
  fi
  _line=$(sed -n '1p' "$_arr") || die "could not read $DECOY_HOME/trust_state.json"
  case "$_line" in
    *"\"$_fp\""*) die "this installer is out of date; download the latest installer" ;;
  esac
}
[ "$REPLACE" = 0 ] || refuse_if_pin_revoked

# Base URL for pinned bundles: release assets, independent of where the version document is served.
BASE_URL="${DECOY_BUNDLE_BASE:-$DEFAULT_BUNDLE_BASE}"
BASE_SET="${DECOY_BUNDLE_BASE:-}"
conv_url() { printf '%s' "${BASE_URL%"${BASE_URL##*[!/]}"}/v$VERSION/decoy-$VERSION-$TARGET.tar.gz"; }

if [ -n "${DECOY_LOCAL_BUNDLE:-}" ]; then
  # Offline / air-gapped: install from a local tarball + its .sig + .sha256 sidecars.
  TARBALL="$DECOY_LOCAL_BUNDLE"
  SIGFILE="$DECOY_LOCAL_BUNDLE.sig"
  SHAFILE="$DECOY_LOCAL_BUNDLE.sha256"
  [ -f "$TARBALL" ] && [ -f "$SIGFILE" ] && [ -f "$SHAFILE" ] || die "offline install needs $TARBALL plus .sig and .sha256 sidecars"
  VERSION="${PIN_VERSION:-local}"
  EXPECT_SHA=$(cut -d' ' -f1 < "$SHAFILE")
else
  # Fetch + verify the signed version document.
  VDOC="$WORK/version.json"
  fetch "$DECOY_VERSION_URL" "$VDOC" || die "could not fetch version document: $DECOY_VERSION_URL"
  fetch "$DECOY_VERSION_URL.sig" "$VDOC.sig" || die "could not fetch version-document signature"
  verify_sig "$VDOC" "$VDOC.sig" "$PUBKEY" || die "version-document signature INVALID -- refusing (possible tampering)"
  info "version document signature verified"

  # The signature only proves WHO signed it; refuse a document of any other schema, as
  # `decoy upgrade` does (version_document.parse_document).
  [ "$(json_top_string "$VDOC" schema_version)" = "cli-version-document/v1" ] \
    || die "version document has an unexpected schema_version -- refusing"

  # Freshness: refuse an expired or replayed (lower-serial) signed document.
  SERIAL=$(json_top_number "$VDOC" serial)
  EXPIRES=$(json_top_string "$VDOC" expires)
  [ -n "$SERIAL" ] || die "version document has no valid 'serial' -- refusing"
  case "$EXPIRES" in
    [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9]Z) ;;
    *) die "version document has no valid 'expires' -- refusing" ;;
  esac
  # UTC timestamps in this fixed format compare as 14-digit integers.
  EXP_N=$(printf '%s' "$EXPIRES" | tr -dc '0-9')
  NOW_N=$(date -u +%Y%m%d%H%M%S)
  [ "$NOW_N" -lt "$EXP_N" ] || die "version document expired at $EXPIRES -- refusing (stale or replayed)"
  TRUST_STATE="$DECOY_HOME/trust_state.json"
  # Fast refusal only. The authoritative read-compare-write runs in first_install under the
  # install lock; this script never writes trust_state.json. An existing state file whose
  # serial cannot be read is a refusal, never "nothing seen".
  #
  # The fast check is skipped when the stored serial may belong to an older key epoch: in replace
  # mode, and when the document carries a rotation statement (the exact canonical token below;
  # the statement is one opaque base64 string, so no nested field can fake it). The epoch-aware
  # check runs in first_install.
  HAS_ROTATION=0
  if grep -q '"key_rotation":"' "$VDOC"; then HAS_ROTATION=1; fi
  if [ -e "$TRUST_STATE" ] && [ "$REPLACE" = 0 ]; then
    # A state file that cannot be read is a refusal in a normal install, rotation or not: only
    # --replace may recover it, and first_install decides that.
    SEEN_SERIAL=$(json_top_number "$TRUST_STATE" serial || true)
    [ -n "$SEEN_SERIAL" ] || die "$TRUST_STATE exists but has no readable 'serial' -- refusing"
    if [ "$HAS_ROTATION" = 0 ] && [ "$SERIAL" -lt "$SEEN_SERIAL" ]; then
      die "version document serial $SERIAL is older than the newest accepted ($SEEN_SERIAL) -- refusing (rollback/replay)"
    fi
  fi

  LATEST=$(json_top_string "$VDOC" latest)
  [ -n "$LATEST" ] || die "version document has no 'latest'"
  VERSION="${PIN_VERSION:-$LATEST}"
  # Yank enforcement (parity with installer.install_version / is_yanked): a version the
  # SIGNED document lists as yanked is refused, whether it is latest or an explicit pin.
  # The version is constrained to a PEP 440-safe charset first so it is a literal in the
  # membership test below, never a pattern.
  case "$VERSION" in
    ''|*[!0-9A-Za-z.+!_-]*) die "invalid version string: $VERSION" ;;
  esac
  YANKED_LIST=$(grep -o '"yanked":\[[^]]*\]' "$VDOC" | head -n1 || true)
  case "$YANKED_LIST" in
    *"\"$VERSION\""*) die "version $VERSION is yanked -- refusing" ;;
  esac

  FRESHNESS_DOC="$VDOC"

  if [ "$VERSION" = "$LATEST" ]; then
    URL=$(json_artifact_field "$VDOC" "$TARGET" url)
    EXPECT_SHA=$(json_artifact_field "$VDOC" "$TARGET" sha256)
    SIGURL=$(json_artifact_field "$VDOC" "$TARGET" sig)
    [ -n "$URL" ] && [ -n "$EXPECT_SHA" ] && [ -n "$SIGURL" ] || die "version document lists no bundle for $TARGET"
    if [ -n "$BASE_SET" ]; then
      # A configured base (mirror, allowlist) wins for latest too; the signed sha256 still applies.
      URL=$(conv_url)
      SIGURL="$URL.sig"
    fi
  else
    # Pinned to a non-latest version: the signed version document carries only the
    # latest release's checksum, so construct URLs by convention and take the checksum
    # from the published .sha256 sidecar below. That sidecar is UNSIGNED, so for a pin
    # the Ed25519 signature (verified against the pinned key, always) is the sole trust
    # anchor; the sidecar is only a best-effort corruption check and is skipped if its
    # fetch fails. "flipped byte refuses on checksum" is therefore a guarantee of the
    # latest path (signed checksum); on a pin, a flipped byte refuses on SIGNATURE.
    # Likewise the offline DECOY_LOCAL_BUNDLE path has no version document: its mandatory
    # .sha256 sidecar is unsigned corruption detection only, and yank status cannot be
    # checked (no network by design) -- the pinned-key signature is still enforced.
    URL=$(conv_url)
    SIGURL="$URL.sig"
    EXPECT_SHA=""
  fi

  TARBALL="$WORK/decoy-$VERSION-$TARGET.tar.gz"
  SIGFILE="$TARBALL.sig"
  fetch "$URL" "$TARBALL" || die "could not download bundle: $URL"
  fetch "$SIGURL" "$SIGFILE" || die "could not download bundle signature: $SIGURL"
  if [ -z "$EXPECT_SHA" ]; then
    fetch "$URL.sha256" "$TARBALL.sha256" 2>/dev/null && EXPECT_SHA=$(cut -d' ' -f1 < "$TARBALL.sha256") || true
  fi
fi

# 1) checksum (corruption + the signed checksum when we have it)
if [ -n "$EXPECT_SHA" ]; then
  GOT_SHA=$(sha256_of "$TARBALL")
  [ "$GOT_SHA" = "$EXPECT_SHA" ] || die "bundle checksum MISMATCH (expected $EXPECT_SHA got $GOT_SHA) -- refusing"
  info "bundle checksum verified"
fi
# 2) signature (the trust anchor) -- hard refusal on failure
verify_sig "$TARBALL" "$SIGFILE" "$PUBKEY" || die "bundle signature INVALID -- refusing (possible tampering)"
info "bundle signature verified"

# 3) quarantine-extract, then promote. Nothing is laid down live until every check
#    above passed and the native self-check below passes. ($VERSIONS was set above, where
#    the first-install-only guard already refused any existing runtime.)
mkdir -p "$VERSIONS"
INCOMING="$VERSIONS/.incoming.$$"
rm -rf "$INCOMING"; mkdir -p "$INCOMING"
# -o is "do not restore owner" on extract in GNU tar, bsdtar and busybox tar (the long
# --no-same-owner form is not in every busybox build). As root in a rootless container the
# archive's uid cannot be set, and without -o every file fails with "Invalid argument".
tar -xzof "$TARBALL" -C "$INCOMING"
# The archive holds a single top-level dir decoy-<version>-<target>/.
BUNDLE_ROOT=$(find "$INCOMING" -mindepth 1 -maxdepth 1 -type d | head -n1)
[ -n "$BUNDLE_ROOT" ] || die "bundle archive is malformed (no top-level dir)"
PYBIN="$BUNDLE_ROOT/python/bin/python3"
[ -x "$PYBIN" ] || die "bundle is missing its interpreter"

# The bundled interpreter runs IMPORT-ISOLATED and bytecode-free (-I -B):
#  -I drops the CWD and PYTHONPATH/PYTHON* env from sys.path, so this bootstrap -- which
#     the user may curl|sh from inside any directory -- cannot be tricked into importing a
#     planted decoy/decoy_engine package from a hostile working dir and forging a passing
#     verify/self-check. Imports resolve only from the bundle's own site.
#  -B keeps bytecode writes off: the manifest does not sign caches and the verifier rejects
#     any found on disk, so these install-time checks must not leave an unsigned __pycache__
#     behind. -I ignores the env var, so the explicit -B flag is what guarantees this; the
#     export is kept to shield any non-isolated child. (See decoy.distribution.manifest.)
export PYTHONDONTWRITEBYTECODE=1

# 3a) manifest verify (defense in depth: the signature already established trust; this
#     catches a truncated/altered extraction OR a planted bytecode cache). Reuses the
#     shipped verifier.
"$PYBIN" -I -B -m decoy.distribution.verify_extracted "$BUNDLE_ROOT" || die "bundle manifest verification FAILED -- refusing"

# 3b) identity check (HIGH: a validly-signed but wrong-version/target bundle served at a
#     pinned URL must NOT be installed as if it were the requested one). Compare the
#     bundle's DECLARED version + target (BUNDLE_INFO.json, signed into the manifest)
#     against what was requested, BEFORE the bundle's interpreter runs its self-check and BEFORE any slot is created. A mismatch refuses, having
#     laid down nothing.
BINFO="$BUNDLE_ROOT/BUNDLE_INFO.json"
[ -f "$BINFO" ] || die "bundle is missing BUNDLE_INFO.json; cannot verify its identity -- refusing"
DECLARED_VERSION=$(json_top_string "$BINFO" version)
DECLARED_TARGET=$(json_top_string "$BINFO" target)
[ -n "$DECLARED_VERSION" ] && [ -n "$DECLARED_TARGET" ] || die "bundle BUNDLE_INFO.json has no version/target -- refusing"
[ "$DECLARED_TARGET" = "$TARGET" ] || die "refusing: bundle declares target '$DECLARED_TARGET' but this host is '$TARGET' -- nothing installed"
# When a specific version was requested (every path except an offline bundle with no
# --version, where VERSION is the literal 'local'), the bytes must declare it.
if [ "$VERSION" != "local" ]; then
  [ "$DECLARED_VERSION" = "$VERSION" ] || die "refusing: bundle declares version '$DECLARED_VERSION' but '$VERSION' was requested (resolution mismatch) -- versions/$VERSION left untouched"
fi

# 3c) native-present self-check: LOUD refusal if the companion is missing/mismatched.
"$PYBIN" -I -B -m decoy.distribution.selfcheck || die "native companion self-check FAILED -- refusing this install"

# 4) place the fresh runtime + flip `current` + write the PATH launcher, all under the SAME
#    per-installation lock `decoy upgrade` takes (decoy.distribution.lock), so a bootstrap
#    and an upgrade/repair can never interleave. The shell has no portable flock, so the
#    bundled interpreter runs the critical section: under the lock it re-checks that no
#    runtime exists (the early guard above is only a fast refusal), renames the verified
#    bundle into versions/$VERSION, flips `current` atomically, and writes the launcher by
#    temp-file + rename. Nothing existing is ever replaced; an interruption before the flip
#    leaves nothing live and after it the new runtime live. (Same-version repair + upgrade
#    are `decoy upgrade`'s job: it stages a fresh versions/<version>+<build> and flips.)
DEST="$VERSIONS/$VERSION"
# first_install takes the signed document AND its signature, and resolves the trust decision
# itself (key rotation, revocation, epoch-aware serial). --replace places the bundle in a fresh
# slot beside the existing runtime and never removes a retained version.
# The call form comes from the SELECTED bundle: an older bundle (`--version <old>`) ships a helper
# that takes `<bundle> <version> [doc]` and answers anything else with a usage error. The probe has
# no side effects and an old helper refuses it, so it tells the two apart. A refused real call is
# never retried in the other form.
if "$PYBIN" -I -B -m decoy.distribution.first_install --probe >/dev/null 2>&1; then
  if [ "$REPLACE" = 1 ]; then set -- --replace; else set --; fi
  DECOY_HOME="$DECOY_HOME" DECOY_BIN_DIR="$DECOY_BIN_DIR" \
    "$PYBIN" -I -B -m decoy.distribution.first_install "$@" "$BUNDLE_ROOT" "$VERSION" ${FRESHNESS_DOC:+"$FRESHNESS_DOC" "$FRESHNESS_DOC.sig"} \
    || die "could not install $VERSION (existing runtime, concurrent install, or placement failure) -- nothing was replaced"
else
  [ "$REPLACE" = 0 ] || die "this bundle's installer cannot replace an existing install; use a newer --version"
  # An old helper rewrites trust_state.json with only `latest` and `serial`, which would drop the
  # key epoch and the revoked keys. One real JSON parse (the bundle's own interpreter) decides, on
  # the top-level fields only. Only the exact word "clean" lets the old call run: rotation data, an
  # unreadable file and a failing interpreter all stop here, before anything is written.
  OLD_STATE="$DECOY_HOME/trust_state.json"
  if [ -e "$OLD_STATE" ]; then
    OLD_VERDICT=$("$PYBIN" -I -B -c '
import json, sys
try:
    with open(sys.argv[1], encoding="utf-8") as f:
        state = json.load(f)
    epoch, revoked = state.get("key_epoch", 1), state.get("revoked_keys", [])
    serial = state.get("serial")
    if type(serial) is not int or serial < 0 or type(epoch) is not int or not isinstance(revoked, list):
        print("unreadable")
    else:
        print("clean" if epoch == 1 and not revoked else "rotated")
except Exception:
    print("unreadable")
' "$OLD_STATE" 2>/dev/null) || OLD_VERDICT=""
    [ "$OLD_VERDICT" = clean ] || die "this older release cannot keep the key-rotation state of this install; install a current version"
  fi
  DECOY_HOME="$DECOY_HOME" DECOY_BIN_DIR="$DECOY_BIN_DIR" \
    "$PYBIN" -I -B -m decoy.distribution.first_install "$BUNDLE_ROOT" "$VERSION" ${FRESHNESS_DOC:+"$FRESHNESS_DOC"} \
    || die "could not install $VERSION (existing runtime, concurrent install, or placement failure) -- nothing was replaced"
fi
rm -rf "$INCOMING"

[ "$REPLACE" = 0 ] || DEST="$DECOY_HOME/current"
info "installed decoy $VERSION -> $DEST"
info "launcher: $DECOY_BIN_DIR/decoy"
path_env_init
case ":$PATH:" in
  *":$DECOY_BIN_DIR:"* | *":$ENV_BIN:"*) : ;;
  *) if [ "${DECOY_NO_MODIFY_PATH:-}" = 1 ]; then print_path_hint
     else setup_path || print_path_hint; fi ;;
esac
info "done. run: decoy --version"
