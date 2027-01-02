"""`install.sh uninstall` deletes only what an install made, and refuses a folder that is not ours.

No test here can delete outside its own folder, even when the script is wrong:

* `rm` and `rmdir` are two test scripts (`tests/guarded_rm.py`) first on PATH. They log each call
  and act only on paths strictly inside the test folder. The fixture checks that the shell
  resolves both names to them, and a test checks that install.sh never names either by path.
* HOME, DECOY_HOME, DECOY_BIN_DIR, TMPDIR and the XDG folders all point into the test folder.
* The refusal rule for a root, a home folder, a current folder and their parents is one shell
  function that deletes nothing. It is called alone, with plain strings, and never with a real
  folder of this machine.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from tests.guarded_rm import GuardedRm
from tests.unit.distribution._helpers import INSTALL_SH, profile_isolation

SH = shutil.which("sh") or "/bin/sh"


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

    def fake_install(self, home: Path | None = None) -> Path:
        home = home or self.decoy_home
        (home / "versions" / "0.1.0").mkdir(parents=True)
        (home / "versions" / "0.1.0" / "manifest.json").write_text("{}")
        (home / "versions" / ".incoming.1").mkdir()
        (home / "current").symlink_to("versions/0.1.0")
        (home / "trust_state.json").write_text('{"serial": 1}')
        (home / ".install.lock").write_text("")
        (home / "cache").mkdir()
        (home / "cache" / "update-check.json").write_text("{}")
        (home / "locks" / "batch").mkdir(parents=True)
        self.bin.mkdir(parents=True, exist_ok=True)
        shim = self.bin / "decoy"
        shim.write_text(f'#!/bin/sh\nexec {self.decoy_home.absolute()}/current/decoy "$@"\n')
        shim.chmod(0o755)
        return home


@pytest.fixture
def box(tmp_path: Path) -> Box:
    return Box(tmp_path / "box")


def _tree(folder: Path) -> list[str]:
    return sorted(str(p) for p in folder.rglob("*"))


# ------------------------------------------------------------------ what it removes


def test_removes_what_an_install_made_and_the_folder_itself(box: Box) -> None:
    home = box.fake_install()
    done = box.uninstall()
    assert done.returncode == 0, done.stderr
    assert not home.exists()
    assert not (box.bin / "decoy").exists()
    assert not box.guard.denied()


def test_no_call_names_the_whole_folder(box: Box) -> None:
    home = box.fake_install()
    assert box.uninstall().returncode == 0
    for call in (c for c in box.guard.calls() if c.startswith("rm ")):
        assert not re.search(rf"\s{re.escape(str(home))}/?$", call), call


def test_keeps_settings_and_unknown_files_and_names_them(box: Box) -> None:
    home = box.fake_install()
    (home / "settings.json").write_text('{"memory": "8GB"}')
    (home / "notes.txt").write_text("mine")
    done = box.uninstall()
    assert done.returncode == 0, done.stderr
    assert sorted(p.name for p in home.iterdir()) == ["notes.txt", "settings.json"]
    assert "settings.json" in done.stderr and "notes.txt" in done.stderr
    assert not (box.bin / "decoy").exists()


def test_ordinary_folder_names_keep_the_users_files(box: Box) -> None:
    home = box.fake_install()
    (home / "versions" / "my-notes").mkdir()
    (home / "versions" / "my-notes" / "a.txt").write_text("mine")
    (home / "cache" / "mine.db").write_text("mine")
    (home / "locks" / "other.lock").write_text("mine")
    done = box.uninstall()
    assert done.returncode == 0, done.stderr
    assert (home / "versions" / "my-notes" / "a.txt").read_text() == "mine"
    assert (home / "cache" / "mine.db").read_text() == "mine"
    assert (home / "locks" / "other.lock").read_text() == "mine"
    assert not (home / "versions" / "0.1.0").exists()
    assert not (home / "locks" / "batch").exists()
    assert not (home / "cache" / "update-check.json").exists()
    for kept in ("versions/my-notes", "cache/mine.db", "locks/other.lock"):
        assert kept in done.stderr
    assert not (home / "current").is_symlink()


def test_an_env_file_that_is_not_ours_stays(box: Box) -> None:
    home = box.fake_install()
    (home / "env").write_text("# someone else\n")
    done = box.uninstall()
    assert done.returncode == 0
    assert (home / "env").read_text() == "# someone else\n"
    assert str(home / "env") in done.stderr


def test_an_interrupted_uninstall_can_be_repeated(box: Box) -> None:
    home = box.fake_install()
    shutil.rmtree(home / "versions")  # what a first, interrupted run leaves behind
    (home / "cache" / "update-check.json").unlink()
    done = box.uninstall()
    assert done.returncode == 0, done.stderr
    assert not home.exists()
    again = box.uninstall()  # the folder is gone: a repeat is a quiet success
    assert again.returncode == 0, again.stderr


# ------------------------------------------------------------------ what it refuses


@pytest.mark.parametrize("which", ["empty", "no_sign"])
def test_refuses_a_folder_with_no_sign_of_an_install(box: Box, which: str) -> None:
    box.decoy_home.mkdir(parents=True)
    if which == "no_sign":
        (box.decoy_home / "precious.txt").write_text("keep")
        (box.decoy_home / "versions").mkdir()  # pyenv has one too: not a sign
    before = _tree(box.decoy_home)
    done = box.uninstall()
    assert done.returncode != 0
    assert "refusing" in done.stderr
    assert _tree(box.decoy_home) == before
    assert box.guard.calls() == []


@pytest.mark.parametrize(
    "where", ["home", "parent_of_home", "cwd", "parent_of_cwd", "link_to_home"]
)
def test_refuses_dangerous_targets_and_calls_neither_rm_nor_rmdir(box: Box, where: str) -> None:
    target = {
        "home": box.home,
        "parent_of_home": box.root,
        "cwd": box.cwd,
        "parent_of_cwd": box.cwd.parent,
        "link_to_home": box.root / "link",
    }[where]
    if where == "link_to_home":
        target.symlink_to(box.home)
    box.fake_install(target.resolve())
    (target.resolve() / "keepme.txt").write_text("keep")
    before = _tree(box.root)
    done = box.uninstall(DECOY_HOME=str(target))
    assert done.returncode != 0, done.stderr
    assert "refusing" in done.stderr
    assert _tree(box.root) == before
    assert box.guard.calls() == []  # on the red side this log holds the whole folder
    assert (box.bin / "decoy").exists()


def test_refusal_of_a_home_with_a_real_install_names_the_entries_to_remove_by_hand(
    box: Box,
) -> None:
    box.fake_install(box.home)
    (box.home / "versions" / "not-ours").mkdir()
    (box.home / "keepme.txt").write_text("keep")
    done = box.uninstall(DECOY_HOME=str(box.home))
    assert done.returncode != 0
    for entry in (
        "versions/0.1.0",
        "versions/.incoming.1",
        "cache/update-check.json",
        "locks/batch",
        "trust_state.json",
        ".install.lock",
        "current",
    ):
        assert str(box.home / entry) in done.stderr, entry
    for entry in ("not-ours", "keepme.txt"):
        assert entry not in done.stderr
    assert box.guard.calls() == []


def test_refuses_a_folder_name_with_a_trailing_newline(box: Box) -> None:
    odd = box.root / "h\n"
    box.fake_install(odd)
    done = box.uninstall(DECOY_HOME=str(odd))
    assert done.returncode != 0 and "newline" in done.stderr
    assert (odd / ".install.lock").exists()
    assert box.guard.calls() == []


# ------------------------------------------------------------------ the refusal rule alone


def _refuse_home_source() -> str:
    text = INSTALL_SH.read_text(encoding="utf-8")
    return text.split("# >>> refuse_home\n")[1].split("# <<< refuse_home\n")[0]


def _refuse(
    tmp_path: Path, home: str, user_home: str, cwd: str
) -> subprocess.CompletedProcess[str]:
    """The function alone, in a file of its own, with plain strings. It has no way to delete."""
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
    assert not re.search(
        r"\b(rm|rmdir|mv|cp|unlink|find)\b",
        "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("#")),
    )


@pytest.mark.parametrize(
    ("home", "why"),
    [
        ("", "empty"),
        ("/", "root"),
        ("///", "root"),
        ("/zz-h", "home folder"),
        ("/zz-h/", "home folder"),
        ("/zz-w/sub", "current folder"),
        ("/zz-w/sub/", "current folder"),
        ("/zz-w", "current folder"),
    ],
)
def test_the_refusal_rule_names_each_dangerous_folder(tmp_path: Path, home: str, why: str) -> None:
    done = _refuse(tmp_path, home, "/zz-h", "/zz-w/sub")
    assert done.returncode == 0, (home, done.stdout)
    assert why in done.stdout


@pytest.mark.parametrize("home", ["/zz-h/.decoy", "/zz-else/decoy", "/zz-w/sub/inner", "/zz-hh"])
def test_the_refusal_rule_lets_other_folders_pass(tmp_path: Path, home: str) -> None:
    done = _refuse(tmp_path, home, "/zz-h", "/zz-w/sub")
    assert done.returncode == 1 and done.stdout == ""


def test_the_refusal_rule_resolves_links(tmp_path: Path) -> None:
    (tmp_path / "user").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "user")
    (tmp_path / "cwd").mkdir()
    done = _refuse(tmp_path, str(tmp_path / "link"), str(tmp_path / "user"), str(tmp_path / "cwd"))
    assert done.returncode == 0 and "home folder" in done.stdout
    done = _refuse(tmp_path, str(tmp_path / "user" / ".."), str(tmp_path / "user"), str(tmp_path))
    assert done.returncode == 0


# ------------------------------------------------------------------ the launcher


def test_an_unrelated_launcher_is_kept_and_named(box: Box) -> None:
    box.fake_install()
    (box.bin / "decoy").write_text("#!/bin/sh\necho mine\n")
    done = box.uninstall()
    assert done.returncode == 0, done.stderr
    assert (box.bin / "decoy").read_text() == "#!/bin/sh\necho mine\n"
    assert str(box.bin / "decoy") in done.stderr


def test_a_launcher_link_into_the_home_is_removed(box: Box) -> None:
    home = box.fake_install()
    (box.bin / "decoy").unlink()
    (box.bin / "decoy").symlink_to(home / "current" / "decoy")
    assert box.uninstall().returncode == 0
    assert not (box.bin / "decoy").is_symlink()


def test_a_launcher_link_elsewhere_is_kept(box: Box) -> None:
    box.fake_install()
    other = box.root / "other"
    other.write_text("x")
    (box.bin / "decoy").unlink()
    (box.bin / "decoy").symlink_to(other)
    assert box.uninstall().returncode == 0
    assert (box.bin / "decoy").is_symlink()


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


# ------------------------------------------------------------------ how it deletes


def test_install_sh_never_names_rm_or_rmdir_by_path_and_never_empties_the_folder() -> None:
    code = "\n".join(
        line
        for line in INSTALL_SH.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    )
    assert not re.search(r"/(rm|rmdir)\b", code)
    assert not re.search(r"\bcommand\s+(rm|rmdir)\b|\\rm\b", code)
    assert 'rm -rf "$DECOY_HOME"' not in code
    assert 'rmdir "$DECOY_HOME"' in code
