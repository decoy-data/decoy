#!/bin/sh
# The one command a tester sandbox runs: qa-entry <brief-file> <issued-id>...
#
# The contract is defined once, in scripts/qa/sandbox/argv.py (entry_args). The brief is a file
# at a fixed read-only path, the issued ids come from the arguments only, and this script sets
# QA_INBOX and QA_FINDING_IDS itself.
#
# It starts the agent CLI from an empty environment, so no API key, base URL, cloud credential or
# alternate-provider variable can reach it. The proxy address comes from HTTPS_PROXY, which the
# launcher sets; this script holds no address or port. Exit 78 means "refused before the agent
# started".
set -eu

refuse() {
    echo "qa-entry: $1" >&2
    exit 78
}

# Second guard behind the launcher's --user flag and dropped capabilities: the agent never runs as root.
[ "$(id -u)" != 0 ] || refuse "refusing to run as root"

[ "$#" -ge 2 ] || refuse "usage: qa-entry <brief-file> <issued-id>..."
brief=$1
shift

# The inbox is fixed. A QA_INBOX that is already set must equal it.
inbox=/work/inbox
token_file=/run/qa/agent-token
# The guest layout is defined once, in argv.py. The bundle folder leads the clean PATH that the
# preflight and the agent both use.
guest_path=/opt/qa/bundle:/usr/local/bin:/usr/bin:/bin
[ -z "${QA_INBOX:-}" ] || [ "$QA_INBOX" = "$inbox" ] || refuse "the inbox is not the fixed path"
[ -n "${HTTPS_PROXY:-}" ] || refuse "no proxy is set"
[ -f "$brief" ] || refuse "the brief file is missing"
agent=$(command -v claude) || refuse "the agent CLI is missing"

# The launcher passes the version it expects from the trusted launch context. A bundle that does
# not run, or runs another version, refuses before the agent starts.
[ -n "${QA_CLI_VERSION:-}" ] || refuse "no expected CLI version is set"
shown=$(env -i PATH="$guest_path" HOME=/tmp decoy --version 2>/dev/null) \
    || refuse "the bundled decoy does not run"
[ "$shown" = "decoy $QA_CLI_VERSION" ] || refuse "the bundled decoy is not the expected version"

# The id grammar lives in one place, the submission descriptor, and qa-submit applies it.
qa-submit --check-ids "$@" || refuse "an issued id does not fit the grammar"
ids=$(IFS=,; echo "$*")

home=$(dirname "$inbox")
user_settings=$home/.claude
for settings in "$user_settings/settings.json" "$user_settings/settings.local.json" \
    /etc/claude-code/managed-settings.json; do
    [ ! -e "$settings" ] || refuse "an agent settings file exists"
done

# The launcher mounts the token file read-only. It is checked here and read again inside the clean
# environment below, so no process argument ever holds it.
[ -f "$token_file" ] || refuse "the agent token is missing"
IFS= read -r token < "$token_file" || true
[ -n "$token" ] || refuse "the agent token is missing"
unset token

# P5 gets a small size-capped volume. The mount is the signal: the image has no such folder.
fault_dir=/fault
fault_env=
[ ! -d "$fault_dir" ] || fault_env="QA_FAULT_DIR=$fault_dir"

prompt=$(cat "$brief")

exec env -i \
    PATH="$guest_path" \
    HOME="$home" \
    LANG=C.UTF-8 \
    HTTPS_PROXY="$HTTPS_PROXY" \
    NO_PROXY= \
    DISABLE_AUTOUPDATER=1 \
    DISABLE_TELEMETRY=1 \
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 \
    QA_INBOX="$inbox" \
    QA_FINDING_IDS="$ids" \
    ${fault_env:+"$fault_env"} \
    /bin/sh -c 'IFS= read -r CLAUDE_CODE_OAUTH_TOKEN < "$1" || true
        export CLAUDE_CODE_OAUTH_TOKEN
        shift
        exec "$@"' qa-agent "$token_file" \
    "$agent" -p "$prompt" --permission-mode bypassPermissions < /dev/null
