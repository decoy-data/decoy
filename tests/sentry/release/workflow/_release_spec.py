"""What each job and step of `release.yml` is allowed to be, as data.

`JOBS` holds the whole of a job except its steps. `STEPS` holds, per job, every step in order:
its name (or its action), its command, its `with` and its `env`. A change of the workflow is a
change here, in the same review.
"""

from __future__ import annotations

from typing import Any, NamedTuple

from decoy.distribution import release_identity

PIPELINE = "python scripts/release/release_pipeline.py"
TEMP = "${{ runner.temp }}"
LOCK_ENV = "./.github/actions/lock-env"
CHECKOUT = "actions/checkout"
UP = "actions/upload-artifact"
DOWN = "actions/download-artifact"
APP_TOKEN = "actions/create-github-app-token"
KEY_ENV = {"DECOY_RELEASE_KEY_PEM": "${{ secrets.DECOY_RELEASE_KEY_PEM }}"}
APP_KEY = "${{ secrets.DECOY_WEB_APP_KEY }}"
TOKEN = "${{ github.token }}"
TOKEN_ENV = {"GH_TOKEN": TOKEN}
WEB_ENV = {"WEB_TOKEN": "${{ steps.app-token.outputs.token }}"}
OUT = ' >> "$GITHUB_OUTPUT"'
FETCH_TAG = 'git fetch --no-tags --force origin "+refs/tags/${GITHUB_REF_NAME}:refs/tags/${GITHUB_REF_NAME}"'
PUBLISH_ONLY = "inputs.mode == 'publish'"
OTHER_MODES = "inputs.mode != 'publish'"
READ = {"contents": "read"}
READ_RUNS = {"contents": "read", "actions": "read"}
LEGS = [
    {"target": "linux-x86_64", "runner": "ubuntu-24.04"},
    {"target": "linux-aarch64", "runner": "ubuntu-24.04-arm"},
    {"target": "macos-arm64", "runner": "macos-15"},
]
TRIGGERS = {
    "push": {"tags": ["v*"]},
    "workflow_dispatch": {
        "mode": {
            "type": "choice",
            "options": ["publish", "resign", "rollback"],
            "required": True,
        },
        "version": {"type": "string", "required": False},
        "run_id": {"type": "string", "required": False},
        "sums_sha256": {"type": "string", "required": False},
    },
}
_LINUX = {"runs-on": "ubuntu-24.04"}
_HELD = {"environment": "native-release"}


def _input(name: str) -> str:
    return f"${{{{ inputs.{name} }}}}"


def _need(job: str, name: str) -> str:
    return f"${{{{ needs.{job}.outputs.{name} }}}}"


def _outputs(step: str, *names: str) -> dict[str, str]:
    return {name: f"${{{{ steps.{step}.outputs.{name} }}}}" for name in names}


_MODE, _VERSION = {"MODE": _input("mode")}, {"VERSION": _input("version")}
_RUN = {"RUN_ID": _input("run_id"), "SUMS_SHA256": _input("sums_sha256")}
_INVENTORY = {"INVENTORY_SHA256": _need("prepare", "inventory_sha256")}
_INPUTS = {"INPUTS_SHA256": _need("prepare", "inputs_sha256")}
_SIGNED = _INVENTORY | _INPUTS | {"CHANNEL_SHA256": _need("sign-doc", "channel_sha256")}
# The three commands of the publish job check the prepared and the signed files the same way.
_SIGNED_ARGS = (
    '--inventory-sha256 "$INVENTORY_SHA256" --inputs-sha256 "$INPUTS_SHA256" '
    '--channel "$RUNNER_TEMP/channel-files" --channel-sha256 "$CHANNEL_SHA256"'
)

JOBS: dict[str, dict[str, Any]] = {
    "preflight": {
        "if": f"github.repository == '{release_identity.CLI_REPO}' && "
        "!github.event.repository.fork && github.event_name == 'push' && "
        "startsWith(github.ref, 'refs/tags/v')",
        **_LINUX,
        "timeout-minutes": 10,
    },
    "build": {
        "needs": ["preflight"],
        "strategy": {"fail-fast": False, "matrix": {"include": LEGS}},
        "runs-on": "${{ matrix.runner }}",
        "timeout-minutes": 60,
        "permissions": READ,
        "env": {"TARGET": "${{ matrix.target }}"},
    },
    "sign": {
        "needs": ["build"],
        **_LINUX,
        "timeout-minutes": 45,
        **_HELD,
        "permissions": READ_RUNS,
    },
    "admit": {
        "if": f"github.repository == '{release_identity.CLI_REPO}' && "
        "github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main'",
        **_LINUX,
        "timeout-minutes": 10,
        "permissions": READ,
        "outputs": _outputs("admit", "tag_commit"),
    },
    "verify-set": {
        "needs": ["admit"],
        "if": "needs.admit.result == 'success' && inputs.mode == 'publish'",
        **_LINUX,
        "timeout-minutes": 45,
        "permissions": READ_RUNS,
        "outputs": _outputs("check-run", "inventory_sha256", "signer_fingerprint"),
    },
    "prepare": {
        "needs": ["admit", "verify-set"],
        "if": "!cancelled() && needs.admit.result == 'success' && "
        "(needs.verify-set.result == 'success' || "
        "(inputs.mode != 'publish' && needs.verify-set.result == 'skipped'))",
        **_LINUX,
        "timeout-minutes": 15,
        "permissions": READ,
        "outputs": _outputs(
            "sign-doc-inputs", "changed", "version", "inventory_sha256", "inputs_sha256"
        ),
    },
    "sign-doc": {
        "needs": ["prepare"],
        "if": "!cancelled() && needs.prepare.result == 'success' && "
        "needs.prepare.outputs.changed == 'true'",
        **_LINUX,
        "timeout-minutes": 15,
        **_HELD,
        "permissions": READ,
        "outputs": _outputs("sign-doc", "channel_sha256"),
    },
    "publish": {
        "needs": ["prepare", "sign-doc"],
        "if": "!cancelled() && needs.prepare.result == 'success' && "
        "needs.sign-doc.result == 'success'",
        **_LINUX,
        "timeout-minutes": 90,
        **_HELD,
        "permissions": {"contents": "write", "actions": "read"},
    },
}


class Step(NamedTuple):
    label: str  # the name of a command step, the action of any other
    run: str = ""
    args: dict[str, Any] = {}
    env: dict[str, str] = {}
    id: str = ""
    condition: str = ""


def _checkout(**more: object) -> Step:
    return Step(CHECKOUT, args={"persist-credentials": False, **more})


def _upload(name: str, path: str) -> Step:
    args = {"name": name, "path": path, "retention-days": 90, "if-no-files-found": "error"}
    return Step(UP, args=args)


def _download(path: str, condition: str = "", **args: str) -> Step:
    return Step(DOWN, args={**args, "path": f"{TEMP}/{path}"}, condition=condition)


_FULL = _checkout(**{"fetch-depth": 0})
_LOCK = Step(LOCK_ENV)
_TAG_RUN = {"run-id": _input("run_id"), "github-token": TOKEN}

STEPS: dict[str, list[Step]] = {
    "preflight": [
        _FULL,
        _LOCK,
        Step("Fetch the tag again from origin", FETCH_TAG),
        Step("preflight", f"{PIPELINE} preflight"),
    ],
    "build": [
        _checkout(),
        _LOCK,
        Step(
            "Install the build tools from their lock",
            'uv pip install --python "$DECOY_VENV/bin/python" --require-hashes '
            "--only-binary :all: --no-deps -r packaging_tools/locks/build.lock",
        ),
        Step(
            "fetch-inputs",
            f'{PIPELINE} fetch-inputs --target "$TARGET" --out "$RUNNER_TEMP/inputs"',
        ),
        Step(
            "build-stage",
            f'{PIPELINE} build-stage --target "$TARGET" --inputs "$RUNNER_TEMP/inputs" '
            '--out "$RUNNER_TEMP/built"',
        ),
        _upload("stage-${{ matrix.target }}", f"{TEMP}/built/stage-${{{{ matrix.target }}}}.tar"),
        _upload("wheel-${{ matrix.target }}", f"{TEMP}/built/*.whl"),
        _upload(
            "evidence-${{ matrix.target }}",
            f"{TEMP}/built/manifest.json\n{TEMP}/built/sbom.cdx.json",
        ),
    ],
    "sign": [
        _FULL,
        _LOCK,
        _download("stages", pattern="stage-*"),
        _download("wheels", pattern="wheel-*"),
        Step(
            "sign-inputs", f'{PIPELINE} sign-inputs --out "$RUNNER_TEMP/sign-inputs"', env=TOKEN_ENV
        ),
        Step(
            "sign-set",
            f'{PIPELINE} sign-set --stages "$RUNNER_TEMP/stages" --wheels "$RUNNER_TEMP/wheels" '
            '--inputs "$RUNNER_TEMP/sign-inputs" --out "$RUNNER_TEMP/release-set"',
            env=KEY_ENV,
        ),
        _upload("release-set", f"{TEMP}/release-set"),
        _upload("evidence-channel", f"{TEMP}/sign-inputs"),
    ],
    "admit": [
        _FULL,
        _LOCK,
        Step(
            "admit",
            f'{PIPELINE} admit --mode "$MODE" --version "$VERSION" --run-id "$RUN_ID" '
            f'--sums-sha256 "$SUMS_SHA256"{OUT}',
            env=_MODE | _VERSION | _RUN,
            id="admit",
        ),
    ],
    "verify-set": [
        _checkout(**{"ref": _need("admit", "tag_commit"), "fetch-depth": 0}),
        _LOCK,
        _download("run", pattern="evidence-*", **_TAG_RUN),
        _download("run/release-set", name="release-set", **_TAG_RUN),
        Step(
            "check-run",
            f'{PIPELINE} check-run --run-id "$RUN_ID" --version "$VERSION" '
            '--sums-sha256 "$SUMS_SHA256" --artifacts "$RUNNER_TEMP/run" '
            f'--out "$RUNNER_TEMP/checked"{OUT}',
            env=TOKEN_ENV | _VERSION | _RUN,
            id="check-run",
        ),
        _upload("verified-inventory", f"{TEMP}/checked/verified"),
        _upload("release-evidence", f"{TEMP}/checked/evidence"),
    ],
    "prepare": [
        _FULL,
        _LOCK,
        _download("verified", PUBLISH_ONLY, name="verified-inventory"),
        Step(
            "sign-doc-inputs",
            f'{PIPELINE} sign-doc-inputs --mode "$MODE" --out "$RUNNER_TEMP/doc-inputs" '
            '${VERSION:+--version "$VERSION"} '
            '${INVENTORY_SHA256:+--inventory "$RUNNER_TEMP/verified/inventory.json" '
            '--inventory-sha256 "$INVENTORY_SHA256" --sealed "$RUNNER_TEMP/verified/version.json" '
            f'--signer "$SIGNER"}}{OUT}',
            env=_MODE
            | _VERSION
            | {
                "INVENTORY_SHA256": _need("verify-set", "inventory_sha256"),
                "SIGNER": _need("verify-set", "signer_fingerprint"),
            },
            id="sign-doc-inputs",
        ),
        _upload("doc-inputs", f"{TEMP}/doc-inputs"),
    ],
    "sign-doc": [
        _checkout(),
        _LOCK,
        _download("doc-inputs", name="doc-inputs"),
        Step(
            "sign-doc",
            f'{PIPELINE} sign-doc --inputs "$RUNNER_TEMP/doc-inputs" '
            '--inventory-sha256 "$INVENTORY_SHA256" --inputs-sha256 "$INPUTS_SHA256" '
            '--mode "$MODE" ${VERSION:+--version "$VERSION"} --out "$RUNNER_TEMP/channel-files"'
            f"{OUT}",
            env=KEY_ENV | _MODE | _VERSION | _INVENTORY | _INPUTS,
            id="sign-doc",
        ),
        _upload("channel-files", f"{TEMP}/channel-files"),
    ],
    "publish": [
        _FULL,
        _LOCK,
        _download("doc-inputs", name="doc-inputs"),
        _download("channel-files", name="channel-files"),
        _download("release-set", PUBLISH_ONLY, name="release-set", **_TAG_RUN),
        Step(
            "publish-assets",
            f'{PIPELINE} publish-assets --version "$VERSION" '
            '--directory "$RUNNER_TEMP/release-set" --inputs "$RUNNER_TEMP/doc-inputs" '
            f"{_SIGNED_ARGS}",
            env=TOKEN_ENV | _VERSION | _SIGNED,
            condition=PUBLISH_ONLY,
        ),
        Step(
            "check-published",
            f'{PIPELINE} check-published --version "$VERSION" --inputs "$RUNNER_TEMP/doc-inputs" '
            f"{_SIGNED_ARGS}",
            env={"VERSION": "${{ inputs.version || needs.prepare.outputs.version }}"} | _SIGNED,
            condition=OTHER_MODES,
        ),
        Step(
            APP_TOKEN,
            args={
                "client-id": "${{ vars.DECOY_WEB_APP_CLIENT_ID }}",
                "private-key": APP_KEY,
                "owner": release_identity.WEB_REPO.split("/")[0],
                "repositories": release_identity.WEB_REPO.split("/")[1],
                "permission-contents": "write",
                "permission-pull-requests": "write",
            },
            id="app-token",
        ),
        _checkout(
            **{
                "repository": release_identity.WEB_REPO,
                "ref": "main",
                "token": WEB_ENV["WEB_TOKEN"],
                "path": "decoy-web",
                "fetch-depth": 0,
            }
        ),
        Step(
            "open-web-pr",
            f'{PIPELINE} open-web-pr --inputs "$RUNNER_TEMP/doc-inputs" '
            f'{_SIGNED_ARGS} --release-set "$RUNNER_TEMP/release-set" '
            '--checkout "$GITHUB_WORKSPACE/decoy-web"',
            env=WEB_ENV | _SIGNED,
            id="open-web-pr",
        ),
        Step(
            "web-cleanup",
            f'{PIPELINE} web-cleanup --mode "$MODE"',
            env=WEB_ENV | _MODE,
            condition="(failure() || cancelled()) && (steps.open-web-pr.outcome == 'failure' || "
            "steps.open-web-pr.outcome == 'cancelled')",
        ),
    ],
}
