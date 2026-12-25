"""A `gh` program that keeps state, for the release host tests.

It runs as a real child of the adapter, as `_fake_gh.py STATE_DIR ARGS...`. It copies the parts of
`gh release` that matter here: a draft can be created twice under one tag, `upload` refuses an
existing name unless told to overwrite it, and it does not refuse an upload to a published release.
Shapes follow the `gh` documentation; `--json assets` gives `name`, `state` and `digest`.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path


class FakeGhError(Exception):
    pass


def load(state_dir: Path) -> dict:
    return json.loads((state_dir / "state.json").read_text(encoding="utf-8"))


def save(state_dir: Path, state: dict) -> None:
    (state_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")


def new_state() -> dict:
    return {"tags": [], "releases": [], "fail": [], "digests": True, "asset_state": "uploaded"}


def asset_path(state_dir: Path, number: int, name: str) -> Path:
    path = state_dir / "assets" / str(number) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _release(state: dict, tag: str) -> tuple[int, dict]:
    for number, release in enumerate(state["releases"]):
        if release["tag"] == tag:
            return number, release
    raise FakeGhError("release not found")


def _create(state_dir: Path, state: dict, tag: str, rest: list[str]) -> None:
    if "--verify-tag" in rest and tag not in state["tags"]:
        raise FakeGhError("tag does not exist")
    state["releases"].append({"tag": tag, "draft": "--draft" in rest, "assets": []})


def _upload(state_dir: Path, state: dict, tag: str, rest: list[str]) -> None:
    number, release = _release(state, tag)
    source = Path(rest[0])  # relative to the working folder, as `gh` reads it
    held = [a for a in release["assets"] if a["name"] == source.name]
    if held and "--clobber" not in rest:
        raise FakeGhError("asset under the same name already exists")
    release["assets"] = [a for a in release["assets"] if a["name"] != source.name]
    shutil.copyfile(source, asset_path(state_dir, number, source.name))
    release["assets"].append({"name": source.name})


def _view(state_dir: Path, state: dict, tag: str, rest: list[str]) -> None:
    number, release = _release(state, tag)
    assets = []
    for asset in release["assets"]:
        data = asset_path(state_dir, number, asset["name"]).read_bytes()
        assets.append(
            {
                "name": asset["name"],
                "state": state["asset_state"],
                "digest": "sha256:" + hashlib.sha256(data).hexdigest()
                if state["digests"]
                else None,
            }
        )
    sys.stdout.write(json.dumps({"assets": assets, "isDraft": release["draft"]}))


def _download(state_dir: Path, state: dict, tag: str, rest: list[str]) -> None:
    number, release = _release(state, tag)
    name, target = rest[rest.index("--pattern") + 1], Path(rest[rest.index("--dir") + 1])
    if name not in [a["name"] for a in release["assets"]]:
        raise FakeGhError("no assets match the pattern")
    shutil.copyfile(asset_path(state_dir, number, name), target / name)


def _edit(state_dir: Path, state: dict, tag: str, rest: list[str]) -> None:
    _, release = _release(state, tag)
    # As in `gh`: the check reads the `--tag` option, and does nothing without it.
    if "--verify-tag" in rest and "--tag" in rest:
        if rest[rest.index("--tag") + 1] not in state["tags"]:
            raise FakeGhError("tag does not exist")
    if "--draft=false" in rest:
        release["draft"] = False


_VERBS = {
    "create": _create,
    "upload": _upload,
    "view": _view,
    "download": _download,
    "edit": _edit,
}


def main(state_dir: Path, argv: list[str]) -> int:
    with (state_dir / "log.jsonl").open("a", encoding="utf-8") as log:
        entry = {"argv": argv, "token": os.environ.get("GH_TOKEN"), "env": sorted(os.environ)}
        log.write(json.dumps(entry) + "\n")
    state = load(state_dir)
    try:
        group, verb, tag, *rest = argv
        if group != "release" or verb in state["fail"]:
            raise FakeGhError("failed, with SENTINEL-gh-output")
        _VERBS[verb](state_dir, state, tag, rest)
    except FakeGhError as err:
        sys.stderr.write(f"{err}\n")
        return 1
    save(state_dir, state)
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), sys.argv[2:]))
