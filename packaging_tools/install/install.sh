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
# SHA-256 checksum against the signed document BEFORE anything is laid down. A failed
# signature OR checksum is a HARD REFUSAL, never a warning-and-continue. Established
# methodology: Ed25519 via a system tool; no hand-rolled verification. The tool is chosen
# once, before any download, and only if it passes a known-answer test (a good signature
# accepted, a changed message rejected):
#   openssl  : the raw Ed25519 signature produced by `decoy.distribution.signing` /
#              `packaging_tools.sign_release` (`<file>.sig`), checked with
#              `openssl pkeyutl -verify -rawin`, the exact bytes `decoy upgrade` checks.
#              Needs OpenSSL 3; LibreSSL 3.3 (stock macOS) and OpenSSL 1.1.1 cannot.
#   sshsig   : the same release key's OpenSSH signature (`<file>.sshsig`, namespace
#              decoy-release), checked with `ssh-keygen -Y verify` against the pinned
#              OpenSSH form of the key. Stock macOS ships a capable ssh-keygen.
# With neither, the script exits 69 ("cannot verify") before downloading anything.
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
#   DECOY_OPENSSL         absolute path of an OpenSSL 3 `openssl` to use. When set it is the only
#                         candidate: if it fails the known answer the install exits 69 and no
#                         other verifier is tried.
set -eu

DEFAULT_VERSION_URL="https://trydecoy.com/cli/version.json"
DEFAULT_BUNDLE_BASE="https://github.com/decoy-data/decoy/releases/download"
DECOY_HOME="${DECOY_HOME-${HOME:-}/.decoy}"
DECOY_BIN_DIR="${DECOY_BIN_DIR-${HOME:-}/.local/bin}"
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

# Known answer for the OpenSSL route: RFC 8032 section 7.1 TEST 2 (SPKI public key body, message
# 0x72, signature as base64 because the real check reads base64 sidecars). 0x73 must fail. Only the
# body is kept here: the release smoke counts PEM blocks in this file and expects exactly the
# release key, so kat_openssl assembles the PEM at run time.
KAT_PEM_BODY='MCowBQYDK2VwAyEAPUAXw+hDiVqStwqnTRt+vJyYLM8uxJaMwM1V8Sr0Zgw='
KAT_SIG_B64='kqAJqfDUyrhyDoILX2QlQKKye1QWUD+Ps3YiI+vbadoIWsHkPhWZbkWPNhPQ8R2MOHsurrQwKu6wDSkWErsMAA=='

SSH_IDENTITY="decoy-release@trydecoy.com"
SSH_NAMESPACE="decoy-release"
# Homebrew, MacPorts and Linuxbrew locations for an OpenSSL 3, tried after PATH. Globs are intended.
OPENSSL_FALLBACKS="/opt/homebrew/opt/openssl@*/bin/openssl /opt/homebrew/opt/openssl/bin/openssl /opt/homebrew/bin/openssl /usr/local/opt/openssl@*/bin/openssl /usr/local/bin/openssl /opt/local/bin/openssl /home/linuxbrew/.linuxbrew/bin/openssl"
SSH_KEYGEN_FALLBACK="/usr/bin/ssh-keygen"

die() { printf 'decoy install: %s\n' "$*" >&2; exit 1; }
info() { printf 'decoy install: %s\n' "$*" >&2; }
need() { command -v "$1" >/dev/null 2>&1 || die "required tool not found: $1"; }
# HOME is the base of both default folders and of every startup file we look at.
[ -n "${HOME:-}" ] || die "HOME is not set; set it to your home folder and run this again"
# Unset means the default; set but empty is a mistake, never a default.
[ -n "$DECOY_HOME" ] || die "DECOY_HOME is set but empty; unset it or name a folder"
[ -n "$DECOY_BIN_DIR" ] || die "DECOY_BIN_DIR is set but empty; unset it or name a folder"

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
  # fetch URL OUTFILE. Tool output is dropped: a mirror URL can hold a password or a signed query.
  if command -v curl >/dev/null 2>&1; then
    curl -LsSf "$1" -o "$2" >/dev/null 2>&1 || { FETCH_WHY="curl exit $?"; return 1; }
  elif command -v wget >/dev/null 2>&1; then
    wget -q "$1" -O "$2" >/dev/null 2>&1 || { FETCH_WHY="wget exit $?"; return 1; }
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

# Low-level checks. Only verify_file (the real checks) and the known-answer tests call them, so the
# probe exercises the same commands the install relies on. stdin is always a named file or
# /dev/null: under `curl | sh` an inherited stdin would let the tool swallow the rest of the script.
verify_sig() {
  # verify_sig OPENSSL DATA_FILE SIG_B64_FILE PUBKEY_PEM -- raw detached Ed25519.
  _raw="$WORK/raw.sig"
  "$1" base64 -d -A -in "$3" -out "$_raw" </dev/null 2>/dev/null || { rm -f "$_raw"; return 1; }
  if "$1" pkeyutl -verify -pubin -inkey "$4" -rawin -in "$2" -sigfile "$_raw" </dev/null >/dev/null 2>&1; then
    rm -f "$_raw"; return 0
  fi
  rm -f "$_raw"; return 1
}

verify_sshsig() {
  # verify_sshsig SSH_KEYGEN ALLOWED_SIGNERS DATA_FILE SIGNATURE_FILE. `-Y verify` binds the pinned
  # key through the allowed-signers file; `-Y check-novalidate` would accept any key.
  "$1" -Y verify -f "$2" -I "$SSH_IDENTITY" -n "$SSH_NAMESPACE" -s "$4" < "$3" >/dev/null 2>&1
}

verify_file() {
  # verify_file DATA_FILE SIDECAR_BASE -- the only signature check. The sidecar is
  # SIDECAR_BASE.sig or SIDECAR_BASE.sshsig and is never derived from DATA_FILE.
  # Anything but a selected verifier plus a present sidecar returns 1.
  case "$VERIFIER_KIND" in
    openssl) [ -f "$2.sig" ] && verify_sig "$VERIFIER_BIN" "$1" "$2.sig" "$PUBKEY" ;;
    sshsig) [ -f "$2.sshsig" ] && verify_sshsig "$VERIFIER_BIN" "$WORK/allowed_signers" "$1" "$2.sshsig" ;;
    *) return 1 ;;
  esac
}

write_allowed_signers() {
  # write_allowed_signers FILE BASE64_KEY_BLOB
  printf '%s namespaces="%s" ssh-ed25519 %s\n' "$SSH_IDENTITY" "$SSH_NAMESPACE" "$2" > "$1"
}

kat_openssl() {
  # Passes only if the binary accepts the RFC 8032 signature on 0x72 and rejects it on 0x73.
  mkdir -p "$WORK/kat" || return 1
  printf '%s\n%s\n%s\n' "-----BEGIN PUBLIC ""KEY-----" "$KAT_PEM_BODY" "-----END PUBLIC ""KEY-----" > "$WORK/kat/pub.pem"
  printf '%s\n' "$KAT_SIG_B64" > "$WORK/kat/sig.b64"
  printf r > "$WORK/kat/good"; printf s > "$WORK/kat/bad"
  verify_sig "$1" "$WORK/kat/good" "$WORK/kat/sig.b64" "$WORK/kat/pub.pem" || return 1
  verify_sig "$1" "$WORK/kat/bad" "$WORK/kat/sig.b64" "$WORK/kat/pub.pem" && return 1
  return 0
}

kat_sshsig() {
  mkdir -p "$WORK/kat" || return 1
  write_allowed_signers "$WORK/kat/allowed_signers" "$KAT_SSH_PUBKEY"
  printf '%s\n' "$KAT_SSHSIG" > "$WORK/kat/sig.sshsig"
  printf r > "$WORK/kat/good"; printf s > "$WORK/kat/bad"
  verify_sshsig "$1" "$WORK/kat/allowed_signers" "$WORK/kat/good" "$WORK/kat/sig.sshsig" || return 1
  verify_sshsig "$1" "$WORK/kat/allowed_signers" "$WORK/kat/bad" "$WORK/kat/sig.sshsig" && return 1
  return 0
}

note_tried() { TRIED="${TRIED}decoy install:   tried: $*
"; }

refuse_unverifiable() {
  # Exit 69 (EX_UNAVAILABLE): the host cannot check signatures. Never says INVALID or tampering,
  # because nothing was found wrong with the release.
  {
    printf 'decoy install: cannot verify Ed25519 signatures: no usable openssl or ssh-keygen was found. Nothing was downloaded or installed.\n'
    printf '%s' "$TRIED"
    printf 'decoy install: macOS: /usr/bin/ssh-keygen ships with macOS; restore it, or brew install openssl@3\n'
    printf 'decoy install: Linux: OpenSSL 3.0 or newer is required (RHEL 8: dnf install openssl3 from EPEL; Ubuntu 20.04 / Debian 10: a newer distro or brew install openssl@3)\n'
    printf 'decoy install: or name one: DECOY_OPENSSL=/path/to/openssl sh install.sh\n'
  } >&2
  exit 69
}

try_openssl() {
  # try_openssl PATH -- selects it if it passes the known answer, else records why not.
  _ver=$("$1" version </dev/null 2>&1 | head -n1 | tr -cd '[:print:]' | cut -c1-80 || true)
  if kat_openssl "$1"; then
    VERIFIER_KIND=openssl; VERIFIER_BIN=$1; VERIFIER_DESC=$_ver
    return 0
  fi
  note_tried "$1 ($_ver): failed the Ed25519 known answer"
  return 1
}

select_verifier() {
  # Runs once, after $WORK exists and before any download. Sets VERIFIER_KIND and VERIFIER_BIN.
  TRIED=""; VERIFIER_KIND=""; VERIFIER_BIN=""; VERIFIER_DESC=""
  if [ -n "${DECOY_OPENSSL:-}" ]; then
    # An explicit choice is never second-guessed: no fallback, so a typo cannot silently verify
    # with a different binary.
    case "$DECOY_OPENSSL" in
      /*) ;;
      *) note_tried "$DECOY_OPENSSL (DECOY_OPENSSL must be an absolute path)"; refuse_unverifiable ;;
    esac
    if [ -f "$DECOY_OPENSSL" ] && [ -x "$DECOY_OPENSSL" ]; then
      try_openssl "$DECOY_OPENSSL" || true
    else
      note_tried "$DECOY_OPENSSL (DECOY_OPENSSL is not an executable file)"
    fi
    [ -n "$VERIFIER_KIND" ] || refuse_unverifiable
  else
    for _c in "$(command -v openssl 2>/dev/null || true)" "$(command -v openssl3 2>/dev/null || true)" $OPENSSL_FALLBACKS; do
      if [ -n "$_c" ] && [ -f "$_c" ] && [ -x "$_c" ] && try_openssl "$_c"; then break; fi
    done
    if [ -z "$VERIFIER_KIND" ]; then
      if [ "$SSH_KEY_IS_PLACEHOLDER" = 1 ]; then
        note_tried "ssh-keygen (the OpenSSH release key is not pinned in this build)"
      else
        for _c in "$(command -v ssh-keygen 2>/dev/null || true)" "$SSH_KEYGEN_FALLBACK"; do
          [ -n "$_c" ] && [ -f "$_c" ] && [ -x "$_c" ] || continue
          if kat_sshsig "$_c"; then
            VERIFIER_KIND=sshsig; VERIFIER_BIN=$_c; VERIFIER_DESC="known answer passed"
            break
          fi
          note_tried "$_c: failed the SSHSIG known answer"
        done
      fi
    fi
    [ -n "$VERIFIER_KIND" ] || refuse_unverifiable
  fi
  if [ "$VERIFIER_KIND" = sshsig ]; then
    write_allowed_signers "$WORK/allowed_signers" "$PINNED_SSH_PUBKEY"
  fi
  info "verifier: $VERIFIER_KIND $VERIFIER_BIN ($VERIFIER_DESC)"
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

# --- uninstall: what may be deleted ---------------------------------------------------
# Uninstall deletes only what Decoy made, entry by entry, and never the whole folder. The only sign
# of an install is a bundle slot under versions/ whose manifest.json names the bundle schema. The
# slots go last, each with its manifest last, so a repeat after an interruption still finds the
# sign and finishes. Anything else stays and is named; the folder goes only with rmdir.
#
# >>> refuse_home
# refuse_home PATH HOME CWD: returns 0, with the reason on stdout, when PATH is empty, cannot be
# resolved, or is the same folder as HOME, the current folder or one of their ancestors (compared
# by identity, so links and letter case do not matter). It deletes nothing.
refuse_home() {
  [ -n "$1" ] || { printf 'is empty'; return 0; }
  _h=$(cd -P -- "$1" 2>/dev/null && pwd -P) || { printf 'cannot be resolved'; return 0; }
  for _a in "$2" "$3"; do
    _a=$(cd -P -- "$_a" 2>/dev/null && pwd -P) || { printf 'cannot be resolved (HOME or the current folder)'; return 0; }
    while :; do
      if [ "$_h" -ef "$_a" ]; then printf 'is, or holds, your home folder or the current folder'; return 0; fi
      [ "$_a" != / ] || break
      _a=$(dirname -- "$_a")
    done
  done
  return 1
}
# <<< refuse_home

# slot_ok DIR: a real folder whose manifest.json is a regular file that names the bundle schema.
slot_ok() {
  [ -d "$1" ] && [ ! -L "$1" ] && [ -f "$1/manifest.json" ] && [ ! -L "$1/manifest.json" ] \
    && grep -Fq '"schema_version":"cli-bundle-manifest/v1"' "$1/manifest.json" 2>/dev/null
}

# has_sign HOME: 0 when HOME holds at least one slot of ours.
has_sign() {
  [ ! -L "$1/versions" ] || return 1
  for _m in "$1"/versions/*; do slot_ok "$_m" && return 0; done
  return 1
}

# pyq STRING: STRING as Python's shlex.quote writes it (the launcher writer uses it).
pyq() {
  case "$1" in
    ""|*[!A-Za-z0-9_@%+=:,./-]*) printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\"'\"'/g")" ;;
    *) printf '%s' "$1" ;;
  esac
}

# launcher_is_ours FILE HOME...: 0 when FILE is a link to HOME/current/decoy or into one of our slots,
# or a file whose complete text is a shim `decoy` has written for HOME: today's (quoted as Python
# quotes) or the older double-quoted one. HOME is tried as given and resolved.
launcher_is_ours() {
  _lf="$1"; shift
  for _hl in "$@"; do
    _hl="${_hl%/}"
    if [ -L "$_lf" ]; then
      _t="$(readlink "$_lf")"
      [ "$_t" != "$_hl/current/decoy" ] || return 0
      case "$_t" in "$_hl/versions/"*) _r="${_t#"$_hl/versions/"}"; slot_ok "$_hl/versions/${_r%%/*}" && return 0 ;; esac
    elif [ -f "$_lf" ]; then
      _got="$(head -n 3 "$_lf" 2>/dev/null; printf x)"
      for _q in "$(pyq "$_hl/current/decoy")" "\"$_hl/current/decoy\""; do
        [ "$_got" != "$(printf '#!/bin/sh\nexec %s "$@"\n' "$_q"; printf x)" ] || return 0
      done
    fi
  done
  return 1
}

# owned_each HOME CALLBACK: call CALLBACK KIND PATH (KIND is rm or rmdir) for everything that
# uninstall removes, in that order: the launcher, env files, single files, staging folders,
# `current`, then each slot: all its entries, its manifest, the slot folder. One list serves both
# the deletion and the advice printed when a folder is refused. path_env_init must have run.
owned_each() {
  if launcher_is_ours "$_bin" "$1" "$_given"; then "$2" rm "$_bin"; fi
  for _e in sh:env fish:env.fish; do
    if [ -f "$1/${_e#*:}" ] && [ ! -L "$1/${_e#*:}" ] && env_text "${_e%%:*}" | cmp -s - "$1/${_e#*:}" 2>/dev/null; then "$2" rm "$1/${_e#*:}"; fi
  done
  for _e in .settings.lock trust_state.json .install.lock cache/update-check.json; do
    if [ -f "$1/$_e" ] && [ ! -L "$1/$_e" ] && [ ! -L "$1/${_e%/*}" ]; then "$2" rm "$1/$_e"; fi
  done
  if [ ! -L "$1/versions" ]; then
    for _e in "$1"/versions/.incoming.*; do
      if [ -d "$_e" ] && [ ! -L "$_e" ]; then "$2" rm "$_e"; fi
    done
  fi
  if [ -L "$1/current" ]; then "$2" rm "$1/current"; fi
  [ ! -L "$1/versions" ] || return 0
  for _s in "$1"/versions/*; do
    slot_ok "$_s" || continue
    for _e in "$_s"/* "$_s"/.[!.]* "$_s"/..?*; do
      [ "${_e##*/}" != manifest.json ] || continue
      if [ -e "$_e" ] || [ -L "$_e" ]; then "$2" rm "$_e"; fi
    done
    "$2" rm "$_s/manifest.json"
    "$2" rmdir "$_s"
  done
}

# remove_owned KIND PATH: the one deletion. A link is removed as a link, never followed.
remove_owned() {
  if [ "$1" = rmdir ]; then rmdir -- "$2"
  elif [ -d "$2" ] && [ ! -L "$2" ]; then rm -rf -- "$2"
  else rm -f -- "$2"; fi
}

# say_by_hand KIND PATH: one line of the advice printed when a folder is refused.
say_by_hand() { info "  $1 $(sq "$2")"; }

# name_left FOLDER: name what stays in FOLDER. A shared folder name (versions, cache, locks) that
# still has entries is opened one level, so the user's own entries are named, not the folder.
name_left() {
  for _l in "$1"/* "$1"/.[!.]* "$1"/..?*; do
    { [ -e "$_l" ] || [ -L "$_l" ]; } || continue
    case "${_l##*/}" in
      versions|cache|locks)
        if [ -d "$_l" ] && [ ! -L "$_l" ]; then
          for _k in "$_l"/* "$_l"/.[!.]*; do
            if [ -e "$_k" ] || [ -L "$_k" ]; then info "left: $_k"; fi
          done
          continue
        fi ;;
    esac
    info "left: $_l"
  done
}

# name_completion: a completion file that `decoy` wrote for a shell, and the startup line that
# loads it. Uninstall names them and changes neither. Fish reads its file by itself.
name_completion() {
  _f="$HOME/.bash_completions/decoy.sh"
  if [ -f "$_f" ]; then
    printf '%s is still there. Delete it if you do not want decoy completion.\n' "$_f"
    _line="source '$_f'"
    if grep -qxF -- "$_line" "$HOME/.bashrc" 2>/dev/null; then
      printf '%s still loads it. Delete this exact line:\n  %s\n' "$HOME/.bashrc" "$_line"
    fi
  fi
  _f="$HOME/.zfunc/_decoy"
  if [ -f "$_f" ]; then
    printf '%s is still there. Delete it if you do not want decoy completion.\n' "$_f"
    _line='fpath+=~/.zfunc; autoload -Uz compinit; compinit'
    if grep -qxF -- "$_line" "$HOME/.zshrc" 2>/dev/null; then
      printf '%s still has the line that reads ~/.zfunc. It is not specific to decoy; delete it only if nothing else needs it:\n  %s\n' "$HOME/.zshrc" "$_line"
    fi
  fi
  _f="$HOME/.config/fish/completions/decoy.fish"
  if [ -f "$_f" ]; then
    printf '%s is still there. Fish loads it by itself; delete it if you do not want decoy completion.\n' "$_f"
  fi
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
  # A newline cannot pass through $(...) unchanged, so the folder would not be the one named.
  case "$DECOY_HOME$DECOY_BIN_DIR" in
    *"$NL"*) info "refusing to uninstall: DECOY_HOME or DECOY_BIN_DIR has a newline in it. Nothing was deleted."; exit 1 ;;
  esac
  path_env_init
  _given="$(abs_path "$DECOY_HOME")"
  _bin="$(abs_path "$DECOY_BIN_DIR")/decoy"
  if [ -e "$_given" ] || [ -L "$_given" ]; then
    _home="$(cd -P -- "$_given" 2>/dev/null && pwd -P)" || { info "refusing to uninstall: $DECOY_HOME cannot be resolved. Nothing was deleted."; exit 1; }
  else
    _home=""
  fi
  if [ -z "$_home" ] || ! has_sign "$_home"; then
    info "no Decoy runtime in $DECOY_HOME. Nothing was deleted."
  elif _why="$(refuse_home "$_home" "$HOME" "$PWD")"; then
    info "refusing to uninstall: $DECOY_HOME $_why. Nothing was deleted."
    info "it holds a Decoy runtime next to other files. To remove the runtime by hand, do these and nothing else:"
    owned_each "$_home" say_by_hand
    exit 1
  else
    owned_each "$_home" remove_owned
    for _d in cache versions; do rmdir "$_home/$_d" 2>/dev/null || true; done
    rmdir "$_home" 2>/dev/null || true
    if [ -e "$_home" ]; then info "$_home stays, with these entries:"; name_left "$_home"; fi
    if [ -e "$_bin" ] || [ -L "$_bin" ]; then info "left: $_bin (Decoy did not write this file)"; fi
  fi
  if path_safe; then
    _seen=""
    for _s in bash zsh fish sh; do profile_each "$_s" report_one; done
    name_completion
  fi
  info "done."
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

# uninstall removes what Decoy put in the home: never as a side effect of the flag that keeps it.
if [ "$ACTION" = uninstall ] && [ "$REPLACE" = 1 ]; then
  die "--replace cannot be combined with uninstall"
fi
[ "$ACTION" = uninstall ] && uninstall

need tar
need mktemp
# Named before any download, so a missing tool is never reported as a checksum mismatch.
command -v sha256sum >/dev/null 2>&1 || command -v shasum >/dev/null 2>&1 \
  || die "required tool not found: sha256sum or shasum"

FRESHNESS_DOC=""
TARGET=$(detect_target)
[ -n "$TARGET" ] || die "unsupported platform ($(uname -s)/$(uname -m)). Supported: linux-x86_64, linux-aarch64, macos-arm64. (macOS Intel and Windows are not supported at launch.)"
info "target: $TARGET"

# First-install-only bootstrap (a decision by the owner). This script lays down a FRESH runtime and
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
    RECOVER="$(sq "$(abs_path "$RECOVER")")"
    info "to upgrade, run:  $RECOVER upgrade"
    info "to repair, run:   $RECOVER upgrade --force"
  else
    info "no runnable runtime was found under $VERSIONS; remove it first with: sh install.sh uninstall"
  fi
  info "to remove it first, run:    sh install.sh uninstall"
  die "refusing to overwrite an existing install"
fi

# A launcher folder that cannot be written is found now, before anything is laid down.
check_launcher_dir() {
  _p="$DECOY_BIN_DIR"
  while [ ! -e "$_p" ] && [ ! -L "$_p" ]; do
    case "$_p" in
      */*) _p="${_p%/*}"; [ -n "$_p" ] || _p="/" ;;
      *) _p="." ;;
    esac
  done
  { [ -d "$_p" ] && [ -w "$_p" ] && [ -x "$_p" ]; } \
    || die "the launcher folder $DECOY_BIN_DIR cannot be written (checked $_p). Set DECOY_BIN_DIR to a folder you can write and run this again. Nothing was installed."
  [ ! -d "$DECOY_BIN_DIR/decoy" ] \
    || die "the launcher path $DECOY_BIN_DIR/decoy is a folder. Move it away or set DECOY_BIN_DIR elsewhere. Nothing was installed."
}
check_launcher_dir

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

# The markers are split so the release step's placeholder substitution cannot rewrite these tests.
PUBKEY="$WORK/pub.pem"
case "$PINNED_PUBKEY" in
  *"__DECOY_RELEASE_PUBLIC""_KEY__"*) KEY_IS_PLACEHOLDER=1 ;;
  *) KEY_IS_PLACEHOLDER=0 ;;
esac
case "$PINNED_SSH_PUBKEY" in
  *"__DECOY_RELEASE_SSH_PUBLIC""_KEY__"*) SSH_KEY_IS_PLACEHOLDER=1 ;;
  *) SSH_KEY_IS_PLACEHOLDER=0 ;;
esac
# One real form and one placeholder is a broken release build, not a dev build.
[ "$KEY_IS_PLACEHOLDER" = "$SSH_KEY_IS_PLACEHOLDER" ] || die "release keys incomplete -- refusing (one pinned key form is still a placeholder)"

# Choose the verifier before the key is written and before anything is fetched.
select_verifier

# Pinned key -> PEM file (test override allowed).
if [ -n "${DECOY_RELEASE_PUBKEY_FILE:-}" ] && [ "$KEY_IS_PLACEHOLDER" = 1 ]; then
  info "WARNING: trusting the release key from DECOY_RELEASE_PUBKEY_FILE=$DECOY_RELEASE_PUBKEY_FILE instead of a pinned key. This is a dev/test build; never do this with a real install."
  cp "$DECOY_RELEASE_PUBKEY_FILE" "$PUBKEY"
else
  if [ -n "${DECOY_RELEASE_PUBKEY_FILE:-}" ]; then
    info "WARNING: DECOY_RELEASE_PUBKEY_FILE is set but IGNORED: this installer pins its release key and an environment variable cannot replace the trust anchor."
  fi
  printf '%s\n' "$PINNED_PUBKEY" > "$PUBKEY"
fi

b64_decode() {
  # b64_decode IN OUT -- decode a base64 file without a bare `openssl`. The OpenSSL route uses the
  # executable that passed the known answer. The SSHSIG route uses the system `base64`
  # (`-d` on GNU and current macOS, `-D` on older BSD). A wrong decode cannot pass: the caller
  # checks the exact 44-byte Ed25519 key structure.
  if [ "$VERIFIER_KIND" = openssl ]; then
    "$VERIFIER_BIN" base64 -d -A -in "$1" -out "$2" 2>/dev/null
  else
    base64 -d < "$1" > "$2" 2>/dev/null || base64 -D < "$1" > "$2" 2>/dev/null
  fi
}

pin_fingerprint() {
  # pin_fingerprint PEM_FILE -- print the key id `decoy.distribution.signing.fingerprint` gives:
  # sha256 of the raw 32-byte Ed25519 key. Portable (GNU and BSD/LibreSSL): no `openssl pkey`, no
  # pipeline that could hide a failed stage. Each step writes a file and its own status is
  # checked, because `set -e` only sees the last command of a pipeline. The DER must be exactly
  # the 44-byte Ed25519 SubjectPublicKeyInfo: a 12-byte fixed prefix, then the key.
  _b64="$WORK/pin.b64"; _der="$WORK/pin.der"; _head="$WORK/pin.head"; _hex="$WORK/pin.hex"; _key="$WORK/pin.key"
  sed -e '/^-----/d' -e 's/[[:space:]]//g' "$1" > "$_b64" || return 1
  b64_decode "$_b64" "$_der" || return 1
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

# Only the sidecar the selected verifier reads is fetched or required.
if [ "$VERIFIER_KIND" = sshsig ]; then SIDEXT=sshsig; else SIDEXT=sig; fi

if [ -n "${DECOY_LOCAL_BUNDLE:-}" ]; then
  # Offline / air-gapped: install from a local tarball + its signature sidecar + .sha256.
  TARBALL="$DECOY_LOCAL_BUNDLE"
  SIDECAR="$DECOY_LOCAL_BUNDLE"
  SHAFILE="$DECOY_LOCAL_BUNDLE.sha256"
  [ -f "$TARBALL" ] && [ -f "$SIDECAR.$SIDEXT" ] && [ -f "$SHAFILE" ] || die "offline install needs $TARBALL plus .$SIDEXT and .sha256 sidecars"
  VERSION="$PIN_VERSION"  # empty: the signed BUNDLE_INFO.json names it in 3b
  EXPECT_SHA=$(cut -d' ' -f1 < "$SHAFILE")
else
  # Fetch + verify the signed version document.
  VDOC="$WORK/version.json"
  fetch "$DECOY_VERSION_URL" "$VDOC" || die "could not fetch version document ($FETCH_WHY)"
  # The raw Ed25519 `.sig` is always fetched: first_install re-checks it through key_rotation, so
  # the shell verifier and the Python record read the same signed document on every route.
  VDOC_SIG="$WORK/vdoc.sig"
  fetch "$DECOY_VERSION_URL.sig" "$VDOC_SIG" || die "could not fetch version-document signature ($FETCH_WHY)"
  [ "$SIDEXT" = sig ] || fetch "$DECOY_VERSION_URL.$SIDEXT" "$WORK/vdoc.$SIDEXT" || die "could not fetch version-document signature ($FETCH_WHY)"
  verify_file "$VDOC" "$WORK/vdoc" || die "version-document signature INVALID -- refusing (possible tampering)"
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
      SIGURL="$URL.$SIDEXT"
    fi
    # The document names only the .sig URL; the .sshsig sits beside the artifact, and the
    # SSHSIG check itself proves the file, so the signed schema needs no new field.
    [ "$SIDEXT" = sig ] || SIGURL="$URL.$SIDEXT"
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
    SIGURL="$URL.$SIDEXT"
    EXPECT_SHA=""
  fi

  TARBALL="$WORK/decoy-$VERSION-$TARGET.tar.gz"
  SIDECAR="$WORK/bundle"
  fetch "$URL" "$TARBALL" || die "could not download bundle ($FETCH_WHY)"
  fetch "$SIGURL" "$SIDECAR.$SIDEXT" || die "could not download bundle signature ($FETCH_WHY)"
  if [ -z "$EXPECT_SHA" ]; then
    fetch "$URL.sha256" "$TARBALL.sha256" && EXPECT_SHA=$(cut -d' ' -f1 < "$TARBALL.sha256") || true
  fi
fi

# 1) checksum (corruption + the signed checksum when we have it)
if [ -n "$EXPECT_SHA" ]; then
  GOT_SHA=$(sha256_of "$TARBALL")
  [ "$GOT_SHA" = "$EXPECT_SHA" ] || die "bundle checksum MISMATCH (expected $EXPECT_SHA got $GOT_SHA) -- refusing"
  info "bundle checksum verified"
fi
# 2) signature (the trust anchor) -- hard refusal on failure
verify_file "$TARBALL" "$SIDECAR" || die "bundle signature INVALID -- refusing (possible tampering)"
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
# Offline with no --version: the declared version, so a rollback by version finds the slot.
VERSION="${VERSION:-$DECLARED_VERSION}"
case "$VERSION" in [!0-9]*|*[!0-9A-Za-z.+!_-]*) die "invalid version string: $VERSION" ;; esac  # it names a folder
[ "$DECLARED_VERSION" = "$VERSION" ] || die "refusing: bundle declares version '$DECLARED_VERSION' but '$VERSION' was requested (resolution mismatch) -- versions/$VERSION left untouched"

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
    "$PYBIN" -I -B -m decoy.distribution.first_install "$@" "$BUNDLE_ROOT" "$VERSION" ${FRESHNESS_DOC:+"$FRESHNESS_DOC" "$VDOC_SIG"} \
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
