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

# The inbox is fixed per platform. A QA_INBOX that is already set must equal it.
case "$(uname -s)" in
    Darwin) inbox=/Users/qa/inbox; token_file= ;;
    *) inbox=/work/inbox; token_file=/run/qa/agent-token ;;
esac
[ -z "${QA_INBOX:-}" ] || [ "$QA_INBOX" = "$inbox" ] || refuse "the inbox is not the fixed path"
[ -n "${HTTPS_PROXY:-}" ] || refuse "no proxy is set"
[ -f "$brief" ] || refuse "the brief file is missing"
agent=$(command -v claude) || refuse "the agent CLI is missing"

# The id grammar lives in one place, the submission descriptor, and qa-submit applies it.
qa-submit --check-ids "$@" || refuse "an issued id does not fit the grammar"
ids=$(IFS=,; echo "$*")

home=$(dirname "$inbox")
for settings in "$home/.claude/settings.json" "$home/.claude/settings.local.json" \
    /etc/claude-code/managed-settings.json \
    "/Library/Application Support/ClaudeCode/managed-settings.json"; do
    [ ! -e "$settings" ] || refuse "an agent settings file exists"
done

# Linux mounts the token file; the macOS launcher writes one line to stdin. Never in argv.
token=
if [ -n "$token_file" ]; then
    [ -f "$token_file" ] || refuse "the agent token is missing"
    IFS= read -r token < "$token_file" || true
else
    IFS= read -r token || true
fi
[ -n "$token" ] || refuse "the agent token is missing"

prompt=$(cat "$brief")

exec env -i \
    PATH=/usr/local/bin:/usr/bin:/bin \
    HOME="$home" \
    LANG=C.UTF-8 \
    HTTPS_PROXY="$HTTPS_PROXY" \
    NO_PROXY= \
    DISABLE_AUTOUPDATER=1 \
    DISABLE_TELEMETRY=1 \
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 \
    CLAUDE_CODE_OAUTH_TOKEN="$token" \
    QA_INBOX="$inbox" \
    QA_FINDING_IDS="$ids" \
    "$agent" -p "$prompt" --permission-mode bypassPermissions < /dev/null
