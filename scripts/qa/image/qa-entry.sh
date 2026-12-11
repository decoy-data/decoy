#!/bin/sh
# The one command a tester sandbox runs: qa-entry <charter-file> <issued-id>...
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

[ "$#" -ge 2 ] || refuse "usage: qa-entry <charter-file> <issued-id>..."
charter=$1
shift

case "$(uname -s)" in
    Darwin) inbox=/Users/qa/inbox ;;
    *) inbox=/work/inbox ;;
esac
[ "${QA_INBOX:-}" = "$inbox" ] || refuse "the inbox is not the fixed path"
[ -n "${HTTPS_PROXY:-}" ] || refuse "no proxy is set"
[ -f "$charter" ] || refuse "the charter file is missing"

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
if [ -f /run/qa/agent-token ]; then
    IFS= read -r token < /run/qa/agent-token || true
else
    IFS= read -r token || true
fi
[ -n "$token" ] || refuse "the agent token is missing"

prompt=$(cat "$charter")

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
    claude -p "$prompt" --permission-mode bypassPermissions < /dev/null
