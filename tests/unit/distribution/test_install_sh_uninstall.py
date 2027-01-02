"""`install.sh uninstall` deletes only what Decoy made, and leaves a folder that is not ours alone.

Every run stays inside `tmp_path`:

* `rm` and `rmdir` are two test scripts (`tests/guarded_rm.py`) first on PATH. They log each call,
  act only on paths strictly inside the test folder, and can be told to stop after N calls, which
  is how an interruption is tested. The fixture checks that the shell resolves both names to them.
* HOME, DECOY_HOME, DECOY_BIN_DIR, TMPDIR and the XDG folders all point into the test folder.
* The refusal rule is one shell function that deletes nothing. It is called alone, in a file of
  its own, and only with folders made here.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path
from unittest import mock

import pytest
from tests.guarded_rm import GuardedRm
from tests.unit.distribution._helpers import INSTALL_SH, profile_isolation

from decoy.distribution import installer

SH = shutil.which("sh") or "/bin/sh"
MANIFEST = '{"files":[],"schema_version":"cli-bundle-manifest/v1","target":"t","version":"0.1.0"}'


class Box:
    """One isolated machine: a HOME, a Decoy home, a launcher folder and a folder to run in."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True)
        self.guard = GuardedRm(self.root.parent / (self.root.name + "-guard"), self.root)
        self.env = dict(os.environ, **profile_isolation(self.root))
        self.home = Path(self.env["HOME"])
        self.decoy_home = self.home / ".decoy"
        self.bin = self.home / ".local" / "bin"
        self.cwd = self.root / "work" / "sub"
        self.cwd.mkdir(parents=True)
        (self.root / "tmp").mkdir()
        self.env.update(
            DECOY_HOME=str(self.decoy_home),
            DECOY_BIN_DIR=str(self.bin),
            TMPDIR=str(self.root / "tmp"),
            XDG_DATA_HOME=str(self.home / ".local" / "share"),
            XDG_CACHE_HOME=str(self.home / ".cache"),
            PATH=self.guard.path(),
        )
        for key in ("DECOY_NO_MODIFY_PATH", "SHELL"):
            self.env.pop(key, None)

    def uninstall(self, **env: str) -> subprocess.CompletedProcess[str]:
        merged = dict(self.env, **env)
        for key in ("HOME", "DECOY_HOME", "DECOY_BIN_DIR", "TMPDIR", "XDG_CONFIG_HOME", "ZDOTDIR"):
            if merged[key] == "":
                continue  # the script must refuse an empty value; it has nothing to resolve
            resolved = Path(merged[key]).resolve()
            assert self.root in (resolved, *resolved.parents), f"{key} is outside the test folder"
        self.guard.assert_first_on_path(merged)
        return subprocess.run(
            [SH, str(INSTALL_SH), "uninstall"],
            env=merged,
            cwd=self.cwd,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=60,
            check=False,
        )

    def fake_install(self, home: Path | None = None, slot: str = "0.1.0") -> Path:
        """What an install and a few runs leave, with the launcher written by the real writer."""
        home = home or self.decoy_home
        folder = home / "versions" / slot
        (folder / "python" / "bin").mkdir(parents=True)
        (folder / "python" / "bin" / "python3").write_text("#!/bin/sh\n")
        (folder / "decoy").write_text("#!/bin/sh\n")
        (folder / "BUNDLE_INFO.json").write_text("{}")
        (folder / "manifest.json").write_text(MANIFEST)
        (home / "versions" / ".incoming.1").mkdir()
        (home / "versions" / ".incoming.1" / "half").write_text("x")
        (home / "current").symlink_to(f"versions/{slot}")
        for name in ("trust_state.json", ".install.lock", ".settings.lock"):
            (home / name).write_text("{}")
        (home / "cache").mkdir()
        (home / "cache" / "update-check.json").write_text("{}")
        self.write_launcher(home)
        return home

    def write_launcher(self, home: Path) -> None:
        with mock.patch.dict(os.environ, DECOY_BIN_DIR=str(self.bin), DECOY_HOME=str(home)):
            installer._write_launcher_shim(home)


@pytest.fixture
def box(tmp_path: Path) -> Box:
    return Box(tmp_path / "box")


def _tree(folder: Path) -> list[str]:
    return sorted(str(p) for p in folder.rglob("*"))


def _files(folder: Path) -> list[Path]:
    return [p for p in folder.rglob("*") if not p.is_dir()] if folder.exists() else []


# ------------------------------------------------------------------ what it removes


def test_removes_what_an_install_made_and_the_folder_itself(box: Box) -> None:
    home = box.fake_install()
    done = box.uninstall()
    assert done.returncode == 0, done.stderr
    assert not home.exists()
    assert not (box.bin / "decoy").exists()
    assert not box.guard.denied()


def test_the_order_ends_with_the_slot_and_its_manifest(box: Box) -> None:
    home = box.fake_install()
    assert box.uninstall().returncode == 0
    done = [line.split()[-1] for line in box.guard.done()]
    slot = str(home / "versions" / "0.1.0")
    assert done[0] == str(box.bin / "decoy")
    assert done.index(f"{slot}/manifest.json") == done.index(slot) - 1
    assert done.index(str(home / "current")) < done.index(f"{slot}/decoy")
    assert done.index(f"{slot}/decoy") < done.index(f"{slot}/manifest.json")


def test_keeps_settings_and_unknown_files_and_names_them(box: Box) -> None:
    home = box.fake_install()
    (home / "settings.json").write_text('{"memory": "8GB"}')
    (home / "notes.txt").write_text("mine")
    done = box.uninstall()
    assert done.returncode == 0, done.stderr
    assert sorted(p.name for p in home.iterdir()) == ["notes.txt", "settings.json"]
    assert "settings.json" in done.stderr and "notes.txt" in done.stderr
    again = box.uninstall()  # nothing of ours is left: the repeat is quiet and deletes nothing
    assert again.returncode == 0 and "no Decoy runtime" in again.stderr


def test_ordinary_names_keep_the_users_files(box: Box) -> None:
    home = box.fake_install()
    (home / "versions" / "my-notes").mkdir()
    (home / "versions" / "my-notes" / "a.txt").write_text("mine")
    (home / "versions" / "no-manifest").mkdir()
    (home / "versions" / "no-manifest" / "manifest.json").write_text("{}")
    (home / "cache" / "mine.db").write_text("mine")
    (home / "locks" / "batch").mkdir(parents=True)
    (home / "locks" / "batch" / "claim").write_text("mine")
    done = box.uninstall()
    assert done.returncode == 0, done.stderr
    assert (home / "versions" / "my-notes" / "a.txt").read_text() == "mine"
    assert (home / "versions" / "no-manifest" / "manifest.json").read_text() == "{}"
    assert (home / "cache" / "mine.db").read_text() == "mine"
    assert (home / "locks" / "batch" / "claim").read_text() == "mine"
    assert not (home / "versions" / "0.1.0").exists()
    assert not (home / "cache" / "update-check.json").exists()
    for kept in ("versions/my-notes", "versions/no-manifest", "cache/mine.db", "locks"):
        assert kept in done.stderr


def test_a_folder_with_the_name_of_a_single_file_stays(box: Box) -> None:
    home = box.fake_install()
    (home / "trust_state.json").unlink()
    (home / "trust_state.json").mkdir()
    (home / "trust_state.json" / "mine").write_text("mine")
    assert box.uninstall().returncode == 0
    assert (home / "trust_state.json" / "mine").read_text() == "mine"


def test_an_env_file_that_is_not_ours_stays(box: Box) -> None:
    home = box.fake_install()
    (home / "env").write_text("# someone else\n")
    done = box.uninstall()
    assert done.returncode == 0
    assert (home / "env").read_text() == "# someone else\n"
    assert str(home / "env") in done.stderr


# ------------------------------------------------------------------ the sign of an install


@pytest.mark.parametrize("shape", ["missing", "empty", "generic_manifest", "old_signs"])
def test_without_a_slot_of_ours_nothing_is_touched(box: Box, shape: str) -> None:
    home = box.decoy_home
    if shape != "missing":
        home.mkdir(parents=True)
    if shape == "generic_manifest":
        (home / "versions" / "x").mkdir(parents=True)
        (home / "versions" / "x" / "manifest.json").write_text("{}")
    if shape == "old_signs":  # none of these proves an install any more
        (home / "versions").mkdir()
        (home / "current").symlink_to("versions/0.1.0")
        (home / "trust_state.json").write_text("{}")
        (home / ".install.lock").write_text("")
    box.bin.mkdir(parents=True)
    (box.bin / "decoy").write_text("#!/bin/sh\necho mine\n")
    before = _tree(box.root)
    done = box.uninstall()
    assert done.returncode == 0, done.stderr
    assert "no Decoy runtime" in done.stderr and "Nothing was deleted" in done.stderr
    assert _tree(box.root) == before
    assert box.guard.calls() == []


def test_a_manifest_that_is_a_link_is_no_sign(box: Box) -> None:
    folder = box.decoy_home / "versions" / "x"
    folder.mkdir(parents=True)
    (box.root / "real.json").write_text(MANIFEST)
    (folder / "manifest.json").symlink_to(box.root / "real.json")
    done = box.uninstall()
    assert "no Decoy runtime" in done.stderr and box.guard.calls() == []


@pytest.mark.parametrize("name", ["DECOY_HOME", "DECOY_BIN_DIR"])
def test_a_variable_that_is_set_but_empty_is_refused(box: Box, name: str) -> None:
    box.fake_install()
    before = _tree(box.root)
    done = box.uninstall(**{name: ""})
    assert done.returncode != 0 and "set but empty" in done.stderr
    assert _tree(box.root) == before and box.guard.calls() == []


# ------------------------------------------------------------------ what it refuses


@pytest.mark.parametrize(
    "where", ["home", "parent_of_home", "cwd", "parent_of_cwd", "link_to_home", "dotdot"]
)
def test_refuses_dangerous_targets_and_calls_neither_rm_nor_rmdir(box: Box, where: str) -> None:
    target = {
        "home": box.home,
        "parent_of_home": box.root,
        "cwd": box.cwd,
        "parent_of_cwd": box.cwd.parent,
        "link_to_home": box.root / "link",
        "dotdot": box.home / "x" / "..",
    }[where]
    if where == "link_to_home":
        target.symlink_to(box.home)
    if where == "dotdot":
        (box.home / "x").mkdir(parents=True)
    box.fake_install(target.resolve())
    (target.resolve() / "keepme.txt").write_text("keep")
    before = _tree(box.root)
    done = box.uninstall(DECOY_HOME=str(target))
    assert done.returncode != 0, done.stderr
    assert "refusing" in done.stderr
    assert _tree(box.root) == before
    assert box.guard.calls() == []  # on the red side this log holds the whole folder


def _steps(lines: list[str], home: Path, root: Path) -> list[tuple[str, str]]:
    """(kind, path) of each step, with the home shown as H, the launcher's own step included."""
    steps = []
    for line in lines:
        kind = "rmdir" if re.search(r"(^|\s)rmdir\s", line) else "rm"
        path = shlex.split(line.strip())[-1].replace(str(home), "H").replace(str(root), "R")
        steps.append((kind, path))
    return steps


def test_the_advice_is_the_list_the_deletion_uses(tmp_path: Path) -> None:
    deleting = Box(tmp_path / "a")
    deleting.fake_install()
    assert deleting.uninstall().returncode == 0
    deleted = _steps(deleting.guard.done(), deleting.decoy_home, deleting.root)
    deleted = [
        s
        for s in deleted
        if s not in {("rmdir", "H/cache"), ("rmdir", "H/versions"), ("rmdir", "H")}
    ]

    refusing = Box(tmp_path / "b")
    refusing.fake_install(refusing.home)
    done = refusing.uninstall(DECOY_HOME=str(refusing.home))
    assert done.returncode != 0
    advice = [
        line
        for line in done.stderr.splitlines()
        if re.search(r"^\S+ \S+\s+(rm -r|rm|rmdir) '", line)
    ]
    told = _steps(advice, refusing.home, refusing.root)
    # The launcher sits at another place relative to the folder in the two setups.
    assert told[0][1].endswith("/bin/decoy") and deleted[0][1].endswith("/bin/decoy")
    assert told[1:] == deleted[1:]


def test_each_line_of_the_advice_runs_as_it_stands(box: Box) -> None:
    box.fake_install(box.home)
    done = box.uninstall(DECOY_HOME=str(box.home))
    advice = [
        line.split(": ", 1)[1].strip()
        for line in done.stderr.splitlines()
        if re.search(r"^\S+ \S+\s+rm(dir)? ", line)
    ]
    assert advice and any(line.startswith("rm -r ") for line in advice)
    for line in advice:
        ran = subprocess.run([SH, "-c", line], env=box.env, capture_output=True, text=True)
        assert ran.returncode == 0, (line, ran.stderr)
    assert not (box.home / "versions").exists() or not list((box.home / "versions").iterdir())
    assert not (box.home / "current").is_symlink() and not (box.bin / "decoy").exists()


# ------------------------------------------------------------------ the refusal rule alone


def _refuse_home_source() -> str:
    text = INSTALL_SH.read_text(encoding="utf-8")
    return text.split("# >>> refuse_home\n")[1].split("# <<< refuse_home\n")[0]


def _refuse(
    tmp_path: Path, home: str, user_home: str, cwd: str
) -> subprocess.CompletedProcess[str]:
    """The function alone, in a file of its own. It has no way to delete."""
    script = tmp_path / "refuse_home.sh"
    script.write_text(_refuse_home_source())
    guard = GuardedRm(tmp_path / "guard", tmp_path)
    run = subprocess.run(
        [SH, "-c", '. "$1"; refuse_home "$2" "$3" "$4"', "sh", str(script), home, user_home, cwd],
        env={"PATH": guard.path(), "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
        cwd=tmp_path,
    )
    assert guard.calls() == []
    return run


def test_the_refusal_rule_is_one_function_that_cannot_delete() -> None:
    source = _refuse_home_source()
    assert re.findall(r"^\w+\(\) \{$", source, re.M) == ["refuse_home() {"]
    code = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("#"))
    assert not re.search(r"\b(rm|rmdir|mv|cp|unlink|find)\b", code)


@pytest.fixture
def places(tmp_path: Path) -> dict[str, Path]:
    tree = {
        "user": tmp_path / "top" / "user",
        "work": tmp_path / "top" / "work" / "sub",
        "other": tmp_path / "other",
        "inner": tmp_path / "top" / "user" / "inner",
    }
    for folder in tree.values():
        folder.mkdir(parents=True)
    (tmp_path / "link").symlink_to(tree["user"])
    tree["link"] = tmp_path / "link"
    tree["root"] = Path("/")
    return tree


@pytest.mark.parametrize(
    ("home", "why"),
    [
        ("root", "your home folder or the current folder"),
        ("user", "your home folder or the current folder"),
        ("link", "your home folder or the current folder"),
        ("work", "your home folder or the current folder"),
    ],
)
def test_the_refusal_rule_names_each_dangerous_folder(
    tmp_path: Path, places: dict[str, Path], home: str, why: str
) -> None:
    done = _refuse(tmp_path, str(places[home]), str(places["user"]), str(places["work"]))
    assert done.returncode == 0 and why in done.stdout


def test_the_refusal_rule_refuses_a_parent_of_home_and_of_the_current_folder(
    tmp_path: Path, places: dict[str, Path]
) -> None:
    top = tmp_path / "top"
    assert _refuse(tmp_path, str(top), str(places["user"]), str(places["other"])).returncode == 0
    assert _refuse(tmp_path, str(top), str(places["other"]), str(places["work"])).returncode == 0


@pytest.mark.parametrize("home", ["other", "inner"])
def test_the_refusal_rule_lets_other_folders_pass(
    tmp_path: Path, places: dict[str, Path], home: str
) -> None:
    done = _refuse(tmp_path, str(places[home]), str(places["user"]), str(places["work"]))
    assert done.returncode == 1 and done.stdout == ""


@pytest.mark.parametrize("which", ["empty", "home_missing", "user_missing", "cwd_missing"])
def test_the_refusal_rule_refuses_what_it_cannot_resolve(
    tmp_path: Path, places: dict[str, Path], which: str
) -> None:
    args = {
        "home": str(places["other"]),
        "user": str(places["user"]),
        "cwd": str(places["work"]),
    }
    if which == "empty":
        args["home"] = ""
    else:
        args[which.split("_")[0]] = str(tmp_path / "missing")
    done = _refuse(tmp_path, args["home"], args["user"], args["cwd"])
    assert done.returncode == 0 and done.stdout


# ------------------------------------------------------------------ the launcher


def test_a_launcher_the_upgrade_writer_made_for_an_odd_path_is_removed(tmp_path: Path) -> None:
    box = Box(tmp_path / "o'b")
    home = box.home / "it's here" / ".decoy"
    box.fake_install(home)
    assert "'\"'\"'" in (box.bin / "decoy").read_text()  # quoted the way Python quotes it
    done = box.uninstall(DECOY_HOME=f"{home}/")  # a trailing slash names the same folder
    assert done.returncode == 0, done.stderr
    assert not (box.bin / "decoy").exists() and not home.exists()


def test_the_older_double_quoted_shim_stays(box: Box) -> None:
    home = box.fake_install()
    text = f'#!/bin/sh\nexec "{home}/current/decoy" "$@"\n'
    (box.bin / "decoy").write_text(text)
    done = box.uninstall()
    assert done.returncode == 0 and (box.bin / "decoy").read_text() == text
    assert "not the launcher written for this folder" in done.stderr


def test_a_home_spelled_with_dots_and_a_linked_parent_finds_its_launcher(tmp_path: Path) -> None:
    box = Box(tmp_path / "s")
    real = box.root / "real"
    real.mkdir()
    (box.root / "alias").symlink_to(real)
    home = box.root / "alias" / "app"
    box.fake_install(home)
    spelled = f"{box.root}/alias/./app/"
    done = box.uninstall(DECOY_HOME=spelled)
    assert done.returncode == 0, done.stderr
    assert not (box.bin / "decoy").exists() and not home.exists()


@pytest.mark.parametrize(
    "text",
    [
        "#!/bin/sh\necho mine\n",
        '#!/bin/sh\necho mine\nexec {home}/current/decoy "$@"\n',
        '#!/bin/sh\nexec {home}/current/decoy "$@" --extra\n',
        '#!/bin/sh\nexec {other}/current/decoy "$@"\n',
        '#!/bin/sh\nexec {home}/current/decoy "$@"\n# mine\n',
    ],
)
def test_a_launcher_that_is_not_a_shim_of_ours_stays_and_is_named(box: Box, text: str) -> None:
    home = box.fake_install()
    (box.bin / "decoy").write_text(text.format(home=home, other=box.root / "else"))
    done = box.uninstall()
    assert done.returncode == 0, done.stderr
    assert (box.bin / "decoy").read_text() == text.format(home=home, other=box.root / "else")
    assert str(box.bin / "decoy") in done.stderr


@pytest.mark.parametrize("target", ["current", "slot", "unrelated", "dotdot"])
def test_a_launcher_link_counts_only_when_it_points_at_current_decoy(box: Box, target: str) -> None:
    home = box.fake_install()
    (box.root / "other").write_text("x")
    (box.bin / "decoy").unlink()
    dest = {
        "current": f"{home}/current/decoy",
        "slot": f"{home}/versions/0.1.0/decoy",
        "unrelated": f"{box.root}/other",
        "dotdot": f"{home}/versions/0.1.0/../../../../other",
    }[target]
    (box.bin / "decoy").symlink_to(dest)
    assert box.uninstall().returncode == 0
    assert (box.bin / "decoy").is_symlink() == (target != "current")


# ------------------------------------------------------------------ the rest of the list


def _fish_conf(box: Box, home: Path) -> Path:
    conf = box.home / ".config" / "fish" / "conf.d" / "decoy.fish"
    conf.parent.mkdir(parents=True, exist_ok=True)
    env_fish = f"{home}/env.fish"
    conf.write_text(f"test -f '{env_fish}'; and source '{env_fish}'\n")
    return conf


def test_the_fish_startup_file_goes_with_a_found_install_and_before_the_slots(box: Box) -> None:
    home = box.fake_install()
    conf = _fish_conf(box, home)
    assert box.uninstall().returncode == 0
    done = [line.split()[-1] for line in box.guard.done()]
    assert not conf.exists()
    assert done.index(str(conf)) < done.index(str(home / "versions" / "0.1.0" / "decoy"))


def test_without_an_install_the_fish_startup_file_stays(box: Box) -> None:
    conf = _fish_conf(box, box.decoy_home)
    done = box.uninstall()
    assert done.returncode == 0 and conf.exists() and box.guard.calls() == []


def test_a_fish_startup_file_that_is_a_link_or_was_edited_stays(box: Box) -> None:
    home = box.fake_install()
    conf = _fish_conf(box, home)
    real = box.root / "dotfiles-decoy.fish"
    real.write_text(conf.read_text())
    conf.unlink()
    conf.symlink_to(real)
    assert box.uninstall().returncode == 0
    assert conf.is_symlink() and real.exists()
    box2 = Box(box.root.parent / "edited")
    home2 = box2.fake_install()
    conf2 = _fish_conf(box2, home2)
    conf2.write_text(conf2.read_text() + "set -x MINE 1\n")
    assert box2.uninstall().returncode == 0 and conf2.exists()


def test_only_the_staging_names_of_the_two_writers_are_removed(box: Box) -> None:
    home = box.fake_install()
    for name in (".incoming.4242", ".incoming.0.2.0.4242", ".incoming.1.0.0rc1+x.7"):
        (home / "versions" / name).mkdir()
    for name in (".incoming.photos", ".incoming.4242x", ".incoming.", ".incoming.a.1"):
        (home / "versions" / name).mkdir()
        (home / "versions" / name / "album").write_text("mine")
    done = box.uninstall()
    assert done.returncode == 0, done.stderr
    left = sorted(p.name for p in (home / "versions").iterdir())
    assert left == [".incoming.", ".incoming.4242x", ".incoming.a.1", ".incoming.photos"]
    assert "versions/.incoming.photos" in done.stderr


@pytest.mark.parametrize(
    "target", ["../elsewhere", "versions/a/b", "versions/..", "/abs/versions/x"]
)
def test_a_current_link_that_is_not_the_writers_form_stays(box: Box, target: str) -> None:
    home = box.fake_install()
    (home / "current").unlink()
    (home / "current").symlink_to(target)
    assert box.uninstall().returncode == 0
    assert (home / "current").is_symlink()


def test_a_home_that_resolves_to_another_folder_is_refused(box: Box) -> None:
    sibling = box.root / "release"
    box.fake_install(sibling)
    odd = box.root / "release\n"
    odd.mkdir()
    (box.root / "alias").symlink_to(odd)
    before = _tree(box.root)
    done = box.uninstall(DECOY_HOME=str(box.root / "alias"))
    assert done.returncode != 0 and "cannot be resolved exactly" in done.stderr
    assert _tree(box.root) == before and box.guard.calls() == []


def test_a_launcher_folder_that_is_a_file_is_refused_before_any_delete(box: Box) -> None:
    box.fake_install()
    shutil.rmtree(box.bin)
    box.bin.write_text("not a folder")
    done = box.uninstall()
    assert done.returncode != 0 and "is not a folder" in done.stderr
    assert box.guard.calls() == [] and (box.decoy_home / "current").is_symlink()


# ------------------------------------------------------------------ interruption


def _count_calls(tmp_path: Path) -> int:
    box = Box(tmp_path / "count")
    box.fake_install()
    assert box.uninstall().returncode == 0
    return len(box.guard.done())


def test_a_run_that_stops_after_any_call_can_be_repeated_and_a_fresh_install_is_not_refused(
    tmp_path: Path,
) -> None:
    total = _count_calls(tmp_path)
    assert total > 10
    for stop in range(total):
        box = Box(tmp_path / f"stop{stop}")
        home = box.fake_install()
        (home / "settings.json").write_text("{}")
        box.guard.stop_after(stop)
        box.uninstall()
        box.guard.stop_after(None)
        done = box.uninstall()
        assert done.returncode == 0, (stop, done.stderr)
        assert not (box.bin / "decoy").exists(), stop  # the launcher goes first
        # The whole tree: only settings.json and, at the one stop between the manifest and the
        # slot folder, the empty folders that the installer takes away itself.
        left = {str(p.relative_to(home)) for p in home.rglob("*")}
        assert left <= {"settings.json", "cache", "versions", "versions/0.1.0"}, (stop, left)
        assert all(
            p.is_dir() and not any(p.iterdir())
            for p in home.rglob("*")
            if p.name != "settings.json"
        )
        fresh = subprocess.run(
            [SH, str(INSTALL_SH)],
            env=dict(box.env, DECOY_LOCAL_BUNDLE=str(box.root / "missing.tar.gz")),
            cwd=box.cwd,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=60,
            check=False,
        )
        assert "existing" not in fresh.stderr, (stop, fresh.stderr)
        assert not (home / "versions" / "0.1.0").exists(), stop


# ------------------------------------------------------------------ completion left behind


def test_names_the_completion_file_and_its_startup_line(box: Box) -> None:
    box.fake_install()
    comp = box.home / ".bash_completions" / "decoy.sh"
    comp.parent.mkdir()
    comp.write_text("# completion\n")
    rc = box.home / ".bashrc"
    line = f"source '{comp}'"
    rc.write_text(f"export A=1\n{line}\n")
    before = rc.read_bytes()
    done = box.uninstall()
    said = done.stdout + done.stderr
    assert done.returncode == 0, done.stderr
    assert str(comp) in said and str(rc) in said and line in said
    assert comp.exists() and rc.read_bytes() == before


def test_the_completion_is_named_on_a_repeat_too(box: Box) -> None:
    comp = box.home / ".config" / "fish" / "completions" / "decoy.fish"
    comp.parent.mkdir(parents=True)
    comp.write_text("# completion\n")
    done = box.uninstall()
    assert done.returncode == 0 and str(comp) in done.stdout + done.stderr
    assert "by itself" in done.stdout + done.stderr


# ------------------------------------------------------------------ no other way to delete


def _uninstall_part() -> str:
    """The helper block, `report_one` and `uninstall`. The startup-file writers have their own guard
    test (`tests/sentry/release/test_install_profile_writes.py`)."""
    text = INSTALL_SH.read_text(encoding="utf-8")
    block = text[
        text.index("# --- uninstall: what may be deleted") : text.index("# --- PATH setup")
    ]
    functions = ""
    for name in ("report_one", "uninstall"):
        start = text.index(f"\n{name}() {{")
        functions += text[start : text.index("\n}\n", start) + 3]
    return "\n".join(
        line for line in (block + functions).splitlines() if not line.lstrip().startswith("#")
    )


def test_the_uninstall_part_has_no_other_way_to_delete_move_or_empty_a_file() -> None:
    code = _uninstall_part()
    assert not re.search(r"\b(mv|cp|unlink|shred|truncate|tee|dd|find|ln|chmod|sed -i)\b", code)
    assert not re.search(r"-delete|-exec", code)
    for match in re.finditer(r"(?<![0-9&<])(>>?)\s*(\"[^\"]*\"|\S+)", code):
        assert match.group(2) == "/dev/null", match.group(0)


def test_every_delete_goes_through_one_function_and_names_no_tool_by_path() -> None:
    text = INSTALL_SH.read_text(encoding="utf-8")
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert not re.search(r"/(rm|rmdir)\b|\bcommand\s+(rm|rmdir)\b|\\rm\b", code)
    assert 'rm -rf "$DECOY_HOME"' not in code and 'rm -rf "$_home"' not in code
    body = text[text.index("\nremove_owned() {") :].split("\n}\n")[0]
    assert len(re.findall(r"\brm(dir)?\b -", body)) == 3
    for line in _uninstall_part().splitlines():
        if re.search(r"\brm(dir)?\b", line) and line not in body:
            assert re.search(r'"\$2" rm|rmdir "\$_home|_k="rm -r"', line), line
