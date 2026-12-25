"""Runs the dispatch jobs of the real `release.yml` on local stand-ins.

Each job starts with an empty temp folder and gets only the artifacts it downloads, as on GitHub.
Each `run:` text goes through a real `bash` that records the arguments `python` would get, and the
command then runs in this process with the environment of its step. The API, the site and the
public release are tables, `gh` keeps its state in a folder, and decoy-web is a local bare
repository. Nothing opens a connection.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from packaging_tools import candidate, release_net
from tests.sentry.release.workflow import _expressions as ex
from tests.sentry.release.workflow.test_release_workflow import load
from tests.unit.release.pipeline import _fake_gh
from tests.unit.release.pipeline._channel_fixture import signature
from tests.unit.release.pipeline._web_fixture import Web, git, make_web
from tests.unit.release.pipeline.documents import _doc_fixture as fix

from decoy.distribution import release_identity
from decoy.distribution import version_document as vd

KEY = "DECOY_RELEASE_KEY_PEM"
WEB_TOKEN = "ghs_SENTINEL-web-token"
JOB_TOKEN = "ghs_SENTINEL-job-token"
DISPATCH_ID = "777"


class Host:
    """The GitHub side: releases behind the fake `gh`, the tag run, the live document."""

    def __init__(self, root: Path, monkeypatch, key) -> None:
        self.root, self.key = root / "gh-state", key
        self.root.mkdir()
        self.events: list[str] = []
        self.live: bytes | None = None
        self.answer: dict[str, Any] = {}
        _fake_gh.save(self.root, _fake_gh.new_state())
        monkeypatch.setattr(release_net, "get", self.get)
        monkeypatch.setattr(release_net, "get_json", self.get_json)
        monkeypatch.setattr(release_net, "get_pages", self.get_pages)
        monkeypatch.setattr("time.sleep", lambda seconds: None)

    def releases(self) -> list[dict]:
        return _fake_gh.load(self.root)["releases"]

    def publish(self, fx) -> None:
        """A release that was published before this run."""
        state = _fake_gh.load(self.root)
        number = len(state["releases"])
        names = [p.name for p in sorted(fx.dist.iterdir())]
        for name in names:
            shutil.copyfile(fx.path(name), _fake_gh.asset_path(self.root, number, name))
        assets = [{"name": name} for name in names]
        state["releases"].append({"tag": f"v{fx.version}", "draft": False, "assets": assets})
        _fake_gh.save(self.root, state)

    def tag(self, version: str) -> None:
        state = _fake_gh.load(self.root)
        _fake_gh.save(self.root, state | {"tags": [*state["tags"], f"v{version}"]})

    def get(self, url: str, *, hosts, limit: int, token: str | None = None) -> bytes | None:
        assert token is None, "a public read carries no token"
        if url in (vd.DEFAULT_URL, vd.DEFAULT_URL + ".sig"):
            self.events.append("live")
            if self.live is None:
                return None
            return self.live if url == vd.DEFAULT_URL else signature(self.live, self.key)
        tag, name = url.removeprefix(release_identity.ARTIFACT_BASE + "/").split("/")
        for number, release in enumerate(self.releases()):
            if release["tag"] == tag and not release["draft"]:
                self.events.append("public")
                path = _fake_gh.asset_path(self.root, number, name)
                return path.read_bytes() if path.is_file() else None
        return None

    def get_json(self, path: str, *, token: str | None = None) -> object:
        assert token == JOB_TOKEN
        assert path == f"/repos/{release_identity.CLI_REPO}/actions/runs/{fix.RUN_ID}"
        return self.answer

    def get_pages(self, path: str, *, token: str | None = None) -> list[dict]:
        assert path == f"/repos/{release_identity.CLI_REPO}/releases"
        return [{"tag_name": r["tag"], "draft": r["draft"]} for r in self.releases()]


def _fake_gh_program(web: Web, host: Host) -> None:
    """One `gh` on PATH: `release` keeps its state, `pr` is the decoy-web stand-in."""
    release = [sys.executable, "-I", str(_fake_gh.__file__), str(host.root)]
    web.fake_gh()
    (web.bin / "gh").rename(web.bin / "gh-pr")
    path = web.bin / "gh"
    path.write_text(
        "#!/bin/sh\n"
        f'if [ "$1" = pr ]; then exec {shlex.quote(str(web.bin / "gh-pr"))} "$@"; fi\n'
        f'exec {shlex.join(release)} "$@"\n',
        encoding="utf-8",
    )
    path.chmod(0o755)


class Run:
    """One dispatched run. ``tamper[job]`` changes the job's temp folder after its downloads, and
    ``before[step]`` runs just before a step."""

    def __init__(self, tmp_path: Path, monkeypatch, host: Host, key_pem: str) -> None:
        self.tmp, self.monkeypatch, self.host, self.key_pem = tmp_path, monkeypatch, host, key_pem
        self.web = make_web(tmp_path, monkeypatch)
        _fake_gh_program(self.web, host)
        self.doc = load()
        self.artifacts: dict[str, Path] = {}
        self.tag_run = tmp_path / "art"
        self.head = ""
        self.tamper: dict[str, Callable[[Path], None]] = {}
        self.before: dict[str, Callable[[], None]] = {}
        self.steps: list[tuple[str, str]] = []
        self.commands: dict[str, list[str]] = {}
        self.stdout = self.stderr = ""
        self.results: dict[str, str] = {}
        self.attempt = 0

    def dispatch(self, mode: str, **inputs: str) -> dict[str, str]:
        """Run every job and return its result. A failed job is not an error here."""
        self.attempt += 1
        github = {
            "repository": release_identity.CLI_REPO,
            "event_name": "workflow_dispatch",
            "ref": "refs/heads/main",
            "event": {"repository": {"fork": False}},
            "token": JOB_TOKEN,
        }
        given = {"mode": mode, "version": "", "run_id": "", "sums_sha256": ""} | inputs
        context = {"github": github, "inputs": given}
        outputs: dict[str, dict[str, str]] = {}
        self.results = {}
        for job, body in self.doc["jobs"].items():
            if not ex.job_runs(self.doc["jobs"], job, context, self.results, outputs):
                self.results[job] = "skipped"
                continue
            needs = {
                name: {"result": self.results[name], "outputs": outputs.get(name, {})}
                for name in ex.needed(body)
            }
            good, outputs[job] = self._job(job, body, {**context, "needs": needs})
            self.results[job] = "success" if good else "failure"
        return self.results

    def _job(self, job: str, body: dict, context: dict) -> tuple[bool, dict[str, str]]:
        temp = self.tmp / f"job-{self.attempt}-{job}"
        (temp / "workspace").mkdir(parents=True)
        secrets = {}
        if body.get("environment") == "native-release":
            secrets = {KEY: self.key_pem, "DECOY_WEB_APP_KEY": "app-key"}
        context = {
            **context,
            "runner": {"temp": str(temp)},
            "secrets": secrets,
            "vars": {"DECOY_WEB_APP_CLIENT_ID": "Iv1.fake"},
            "steps": {},
        }
        good, tampered = True, False
        for step in body["steps"]:
            name = str(step.get("name") or str(step["uses"]).split("@")[0])
            if "run" in step and not tampered and job in self.tamper:
                self.tamper[job](temp)
                tampered = True
            state = {"outputs": {}, "outcome": "skipped"}
            if self._wanted(step, context, good):
                ok, state["outputs"] = self._step(job, name, step, context, temp)
                state["outcome"] = "success" if ok else "failure"
                good = good and ok
            context["steps"][step.get("id", name)] = state
        wanted = body.get("outputs", {})
        return good, {key: ex.fill(text, context) for key, text in wanted.items()}

    def _wanted(self, step: dict, context: dict, good: bool) -> bool:
        condition = step.get("if")
        if condition is None:
            return good
        functions = {"failure": lambda: not good, "cancelled": lambda: False}
        value = bool(ex.evaluate(str(condition), context, functions))
        return value if "()" in str(condition) else good and value

    def _step(
        self, job: str, name: str, step: dict, context: dict, temp: Path
    ) -> tuple[bool, dict[str, str]]:
        self.steps.append((job, name))
        self.host.events.append(name)
        if name in self.before:
            self.before[name]()
        args = {k: ex.fill(str(v), context) for k, v in step.get("with", {}).items()}
        if "run" in step:
            env = {k: ex.fill(str(v), context) for k, v in step.get("env", {}).items()}
            return self._command(name, step["run"], env, temp)
        if name == "actions/checkout":
            return self._checkout(job, args, temp), {}
        if name == "actions/upload-artifact":
            return self._upload(args), {}
        if name == "actions/download-artifact":
            return self._download(args), {}
        if name == "actions/create-github-app-token":
            assert args["private-key"] == "app-key" and args["repositories"] == "decoy-web"
            return True, {"token": WEB_TOKEN}
        assert name == "./.github/actions/lock-env", name
        return True, {}

    def _checkout(self, job: str, args: dict[str, str], temp: Path) -> bool:
        assert args["persist-credentials"] == "False"
        if "repository" in args:
            assert (args["repository"], args["ref"]) == (release_identity.WEB_REPO, "main")
            assert args["token"] == WEB_TOKEN
            target = temp / "workspace" / args["path"]
            git(self.tmp, "clone", "-q", str(self.web.origin), str(target))
        elif job == "verify-set":
            assert args["ref"] == self.head, "the tag commit that `admit` checked"
        return True

    def _upload(self, args: dict[str, str]) -> bool:
        source = Path(args["path"])
        if not source.is_dir() or not any(source.rglob("*")):
            return False
        # A later attempt cannot replace an artifact, so each dispatch has its own.
        kept = self.tmp / f"artifacts-{self.attempt}" / args["name"]
        shutil.copytree(source, kept)
        self.artifacts[args["name"]] = kept
        return True

    def _download(self, args: dict[str, str]) -> bool:
        target = Path(args["path"])
        if "run-id" in args:
            assert (args["run-id"], args["github-token"]) == (str(fix.RUN_ID), JOB_TOKEN)
            held = {p.name: p for p in self.tag_run.iterdir()}
        else:
            held = self.artifacts
        if "name" in args:
            if args["name"] not in held:
                return False
            shutil.copytree(held[args["name"]], target, dirs_exist_ok=True)
            return True
        prefix = args["pattern"].removesuffix("*")
        for name, source in held.items():
            if name.startswith(prefix):
                shutil.copytree(source, target / name)
        return True

    def _command(
        self, name: str, text: str, env: dict[str, str], temp: Path
    ) -> tuple[bool, dict[str, str]]:
        github = {
            "GITHUB_REPOSITORY": release_identity.CLI_REPO,
            "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_REF": "refs/heads/main",
            "GITHUB_RUN_ID": DISPATCH_ID,
            "GITHUB_RUN_ATTEMPT": str(self.attempt),
            "GITHUB_WORKSPACE": str(temp / "workspace"),
            "RUNNER_TEMP": str(temp),
        }
        argv = self._argv(text, {**env, **github}, temp)
        self.commands[name] = argv
        out, err = io.StringIO(), io.StringIO()
        with self.monkeypatch.context() as patch:
            for key in (KEY, "DECOY_RELEASE_KEY_FILE", "GH_TOKEN", "WEB_TOKEN"):
                patch.delenv(key, raising=False)
            for key, value in {**env, **github}.items():
                patch.setenv(key, value)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                status = fix.pipeline.main(argv)
        self.stdout += out.getvalue()
        self.stderr += err.getvalue()
        if not text.rstrip().endswith('>> "$GITHUB_OUTPUT"'):
            return status == 0, {}
        return status == 0, dict(line.split("=", 1) for line in out.getvalue().splitlines())

    @staticmethod
    def _argv(text: str, env: dict[str, str], temp: Path) -> list[str]:
        """The arguments the pipeline script gets when `bash` reads ``text`` as GitHub runs it."""
        record = temp / "argv"
        shim = 'python() { printf \'%s\\0\' "$@" > "$RECORD"; }\n'
        subprocess.run(
            ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", shim + text],
            env={**env, "PATH": os.defpath, "RECORD": str(record), "GITHUB_OUTPUT": os.devnull},
            check=True,
        )
        script, *argv = record.read_text(encoding="utf-8").removesuffix("\0").split("\0")
        assert script == "scripts/release/release_pipeline.py"
        return argv

    def site_files(self, branch: str) -> dict[str, bytes]:
        """The files under `src/cli` on a pushed branch, by name."""
        listed = git(self.web.origin, "ls-tree", "--name-only", f"{branch}:src/cli").split()
        kept = self.tmp / "read-back"
        shutil.rmtree(kept, ignore_errors=True)
        git(self.tmp, "clone", "-q", "-b", branch, str(self.web.origin), str(kept))
        return {name: (kept / "src" / "cli" / name).read_bytes() for name in listed}

    def branches(self) -> set[str]:
        return self.web.branches() - {"main"}

    def pull_requests(self) -> list[list[str]]:
        return [call for call in self.web.gh_calls() if call[:2] == ["pr", "create"]]


def sums(fx) -> str:
    return hashlib.sha256(fx.path(candidate.SUMS_NAME).read_bytes()).hexdigest()


def serial(document: bytes) -> int:
    return json.loads(document)["serial"]
