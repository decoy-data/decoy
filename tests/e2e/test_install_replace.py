"""`install.sh --replace`, the revoked-pin refusal and rotation-aware installs, end to end.

Acceptance rows AT-UK1-19, AT-UK1-21 and AT-UK1-26 of the UPGRADE-KEY plan. The real `install.sh`
runs under `sh` against a file-backed channel with real Ed25519 keys and a real signed bundle. The
bundle's interpreter is a small wrapper around the test runner's Python: it patches the pinned key
paths of the module under test (so committing real pins cannot turn these tests red), and it
answers the native self-check, which needs a platform companion this test does not ship.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import decoy
from decoy.distribution import layout, signing, targets, trust_state
from decoy.distribution import manifest as manifest_mod
from decoy.distribution import version_document as vd
from tests.conftest import ReleasePins, public_pem
from tests.unit.distribution._channel import fp, statement_field
from tests.unit.distribution._helpers import REAL_OPENSSL, needs_openssl_route, profile_isolation
from tests.unit.test_distribution import _deterministic_targz

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALL_SH = REPO_ROOT / "packaging_tools" / "install" / "install.sh"
HOST = targets.detect_target()
FUTURE = "2999-01-01T00:00:00Z"
SETTINGS = b'{"theme":"dark"}\n'
OUT_OF_DATE = "decoy install: this installer is out of date; download the latest installer"
NO_HOME = (
    "decoy install: replace_no_existing_install: no existing Decoy install; "
    "run this installer without --replace for a normal install"
)

pytestmark = [
    pytest.mark.skipif(
        HOST is None or not (shutil.which("openssl") and shutil.which("curl")),
        reason="needs a supported host target plus openssl and curl",
    ),
    pytest.mark.skipif(sys.platform.startswith("win"), reason="install.sh is POSIX-only"),
]

# Every absolute path install.sh hands to first_install must be a file install.sh wrote: a missing one
# is logged as `MISSING <path>` at call time, before the installer's workdir is removed.
_LOG_PATH_ARGS = (
    'case " $* " in *" decoy.distribution.first_install "*)\n'
    '  for a in "$@"; do case "$a" in /*) [ -e "$a" ] || echo "MISSING $a" >> "$DECOY_HOME/../fi_paths.log";;\n'
    '    esac; done; echo "$*" >> "$DECOY_HOME/../fi_calls.log";;\nesac\n'
)

# A bundle from before the signature argument: its first_install takes `<bundle> <version> [doc]`
# and answers anything else with the usage error (exit 2), as the old helper did. It logs its call.
_OLD_HELPER = """\
case " $* " in *" decoy.distribution.first_install "*)
  [ "$#" = 6 ] || [ "$#" = 7 ] || exit 2
  echo "$*" > "$DECOY_HOME/../old_helper.log"
  # what the old helper did with a document: record only `latest` and `serial`
  [ -z "${7:-}" ] || printf '{"latest":"old","serial":1}' > "$DECOY_HOME/trust_state.json"
  mkdir -p "$DECOY_HOME/versions" && mv "$5" "$DECOY_HOME/versions/$6" \\
    && ln -sfn "versions/$6" "$DECOY_HOME/current" && exit 0
  exit 4 ;;
esac
"""

_PATCHER = """\
import os, runpy, sys
from pathlib import Path
sys.path.insert(0, os.environ["TEST_DECOY_SRC"])
from decoy.distribution import release_key
release_key._KEY_FILE = Path(os.environ["TEST_MAIN_PIN"])
release_key._BACKUP_KEY_FILE = Path(os.environ["TEST_BACKUP_PIN"])
sys.argv = sys.argv[1:]
runpy.run_module(sys.argv[0], run_name="__main__", alter_sys=True)
"""


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


@dataclass
class Run:
    returncode: int
    stderr: str
    curl_calls: int


@dataclass
class Channel:
    tmp: Path
    pins: ReleasePins
    serve: Path = field(init=False)
    home: Path = field(init=False)
    releases: int = 0
    old_helper: bool = False

    def __post_init__(self) -> None:
        self.serve, self.home = self.tmp / "serve", self.tmp / "home"
        self.serve.mkdir()
        (self.tmp / "patcher.py").write_text(_PATCHER)

    def _bundle(self, signer: Ed25519PrivateKey, version: str) -> Path:
        self.releases += 1
        stage = self.tmp / f"stage{self.releases}" / f"decoy-{version}-{HOST}"
        (stage / "python" / "bin").mkdir(parents=True)
        wrapper = stage / "python" / "bin" / "python3.12"
        wrapper.write_text(
            "#!/bin/sh\n"
            'case " $* " in *" decoy.distribution.selfcheck "*) exit 0 ;; esac\n'
            + (_OLD_HELPER if self.old_helper else "")
            + _LOG_PATH_ARGS
            + 'if [ "$3" = "-c" ]; then "'
            + sys.executable
            + '" -I -B -c "$4" "$5"; rc=$?; echo $rc >> "$DECOY_HOME/../verdict_rc.log"; exit $rc; fi\n'
            + "shift 3\n"
            f'exec "{sys.executable}" -I -B "{self.tmp / "patcher.py"}" "$@"\n'
        )
        wrapper.chmod(0o755)
        (stage / "python" / "bin" / "python3").symlink_to("python3.12")
        launcher = stage / "decoy"
        launcher.write_text(f'#!/bin/sh\necho "decoy {version}"\n')
        launcher.chmod(0o755)
        info = {"schema_version": "cli-bundle-info/v1", "version": version, "target": HOST}
        (stage / "BUNDLE_INFO.json").write_bytes(signing.canonical_bytes(info))
        man = signing.canonical_bytes(
            manifest_mod.compute_manifest(stage, version=version, target=HOST)
        )
        (stage / manifest_mod.MANIFEST_NAME).write_bytes(man)
        (stage / manifest_mod.MANIFEST_SIG_NAME).write_text(_b64(signer.sign(man)))
        tarball = self.tmp / f"decoy-{version}-{HOST}.tar.gz"
        _deterministic_targz(stage, tarball)
        return tarball

    def publish(
        self,
        signer: Ed25519PrivateKey,
        *,
        version: str = "0.2.0",
        serial: int = 5,
        statement: bytes | None = None,
        url_base: str | None = None,
    ) -> bytes:
        """Serve a document and bundle signed by ``signer``. ``statement`` is committed beside the
        pins first, so `vd.build_document` embeds it as it does on a release. ``url_base`` names
        the bundle and signature by that origin instead of `file://`. Returns the bytes."""
        if statement is not None:
            self.pins.statement_file.write_bytes(statement)
        tarball = self._bundle(signer, version)
        data = tarball.read_bytes()
        tarball.with_name(tarball.name + ".sig").write_text(_b64(signer.sign(data)))
        bundle_url = f"file://{tarball}" if url_base is None else f"{url_base}/{tarball.name}"
        document = vd.build_document(
            latest=version,
            min_supported="0.0.1",
            serial=serial,
            expires=FUTURE,
            artifacts={
                HOST: {
                    "url": bundle_url,
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "sig": f"{bundle_url}.sig",
                }
            },
        )
        doc_bytes = vd.canonical_document_bytes(document)
        (self.serve / "version.json").write_bytes(doc_bytes)
        (self.serve / "version.json.sig").write_text(_b64(signer.sign(doc_bytes)))
        return doc_bytes

    def existing_home(self, version: str = "0.1.0") -> None:
        slot = layout.version_dir(version, self.home)
        slot.mkdir(parents=True)
        (slot / "decoy").write_text("#!/bin/sh\n")
        layout.atomic_point_current_at(version, self.home)
        (self.home / "settings.json").write_bytes(SETTINGS)

    def seed_epoch_two(self, serial: int = 5) -> None:
        decision = trust_state.Decision(public_pem(self.pins.k2), 2, frozenset({fp(self.pins.k1)}))
        trust_state.write_trust_state(self.home, decision, latest="0.1.0", document_serial=serial)

    def state_bytes(self) -> bytes:
        return (self.home / trust_state.TRUST_STATE_FILE).read_bytes()

    def install(
        self,
        shell_pin: str,
        *args: str,
        main_pin: Path | None = None,
        stub_curl: bool = False,
        script: Path = INSTALL_SH,
        path_dirs: tuple[Path, ...] = (),
        env_extra: dict[str, str] | None = None,
    ) -> Run:
        """Run install.sh with ``shell_pin`` (a PEM) as its pinned key. ``main_pin`` is the key the
        bundle's Python pins; it defaults to the shell's. ``stub_curl`` replaces the downloader with
        one that records its calls and fails, to prove an install made none."""
        pin_file = self.tmp / "shell_pin.pem"
        pin_file.write_text(shell_pin)
        python_pin = self.tmp / "python_pin.pem"
        python_pin.write_text(main_pin.read_text() if main_pin else shell_pin)
        env = dict(
            os.environ,
            DECOY_HOME=str(self.home),
            DECOY_BIN_DIR=str(self.tmp / "bin"),
            DECOY_RELEASE_PUBKEY_FILE=str(pin_file),
            DECOY_VERSION_URL=f"file://{self.serve / 'version.json'}",
            TEST_DECOY_SRC=str(Path(decoy.__file__).resolve().parent.parent),
            TEST_MAIN_PIN=str(python_pin),
            TEST_BACKUP_PIN=str(self.pins.backup_file),
            **profile_isolation(self.tmp),
        )
        env.pop("DECOY_LOCAL_BUNDLE", None)
        log = self.tmp / "curl.log"
        if stub_curl:
            stub = self.tmp / "stubs"
            stub.mkdir(exist_ok=True)
            (stub / "curl").write_text(f'#!/bin/sh\necho called >> "{log}"\nexit 1\n')
            (stub / "curl").chmod(0o755)
            env["PATH"] = f"{stub}{os.pathsep}{env['PATH']}"
        env.update(env_extra or {})
        if path_dirs:
            env["PATH"] = os.pathsep.join([*map(str, path_dirs), env["PATH"]])
        done = subprocess.run(
            ["sh", str(script), *args], env=env, capture_output=True, text=True, check=False
        )
        calls = len(log.read_text().splitlines()) if log.exists() else 0
        return Run(done.returncode, done.stderr, calls)


@pytest.fixture
def ch(tmp_path: Path, release_pins: ReleasePins, monkeypatch: pytest.MonkeyPatch) -> Channel:
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "home"))
    return Channel(tmp_path, release_pins)


def _statement(ch: Channel) -> bytes:
    wire = statement_field(ch.pins.b, main=ch.pins.k2, revokes=[ch.pins.k1])
    return base64.b64decode(wire)


# ------------------------------------------------------------------ AT-UK1-19, AT-UK1-21
def test_an_install_from_a_document_with_a_rotation_statement_skips_the_old_serial_check(
    ch: Channel,
) -> None:
    """The stored serial belongs to the K1 epoch and is far above the K2 document's. The shell must
    not refuse it; first_install decides, and records the new epoch."""
    ch.home.mkdir()
    old_epoch = trust_state.Decision(None, 1, frozenset())
    trust_state.write_trust_state(ch.home, old_epoch, latest="0.0.1", document_serial=2**53 + 1)
    document = ch.publish(ch.pins.k2, statement=_statement(ch))
    assert b'"key_rotation":"' in document

    run = ch.install(public_pem(ch.pins.k2))

    assert run.returncode == 0, run.stderr
    state = trust_state.read_trust_state(ch.home)
    assert (state.epoch, state.serial, state.latest) == (2, 5, "0.2.0")
    assert state.revoked == frozenset({fp(ch.pins.k1)})
    assert layout.read_current_version(ch.home) == "0.2.0"


def test_without_a_statement_the_old_serial_check_still_refuses(ch: Channel) -> None:
    ch.home.mkdir()
    old_epoch = trust_state.Decision(None, 1, frozenset())
    trust_state.write_trust_state(ch.home, old_epoch, latest="0.0.1", document_serial=2**53 + 1)
    ch.publish(ch.pins.k2)

    run = ch.install(public_pem(ch.pins.k2))

    assert run.returncode != 0 and "rollback" in run.stderr
    assert layout.read_current_version(ch.home) is None


# ------------------------------------------------------------------ AT-UK1-26
def test_replace_installs_beside_the_old_runtime_and_keeps_state_and_settings(ch: Channel) -> None:
    ch.existing_home()
    ch.seed_epoch_two()
    ch.publish(ch.pins.k2, serial=7)

    run = ch.install(public_pem(ch.pins.k2), "--replace")

    assert run.returncode == 0, run.stderr
    assert layout.read_current_version(ch.home) == "0.2.0"
    assert layout.version_dir("0.1.0", ch.home).is_dir()
    assert (ch.home / "settings.json").read_bytes() == SETTINGS
    state = trust_state.read_trust_state(ch.home)
    assert (state.epoch, state.serial) == (2, 7)
    assert state.revoked == frozenset({fp(ch.pins.k1)})


def test_an_install_without_replace_names_the_flag_and_changes_nothing(ch: Channel) -> None:
    ch.existing_home()
    ch.publish(ch.pins.k2)

    run = ch.install(public_pem(ch.pins.k2))

    assert run.returncode != 0 and "--replace" in run.stderr
    assert layout.read_current_version(ch.home) == "0.1.0"


def test_replace_with_no_existing_runtime_fetches_nothing_and_says_why(ch: Channel) -> None:
    run = ch.install(public_pem(ch.pins.k2), "--replace", stub_curl=True)

    assert run.returncode == 1
    assert run.stderr.splitlines()[-1] == NO_HOME
    assert run.curl_calls == 0
    assert not ch.home.exists()


def _other_keys(count: int) -> list[Ed25519PrivateKey]:
    return [Ed25519PrivateKey.generate() for _ in range(count)]


@pytest.mark.parametrize("index", range(3))
def test_an_installer_pinning_a_revoked_key_is_out_of_date_before_any_fetch(
    ch: Channel, index: int
) -> None:
    """The shell derives the key id by its own route; it must equal `signing.fingerprint`, or the
    revoked key would not be found. Three random keys, a different id each."""
    revoked = _other_keys(3)[index]
    ch.existing_home()
    decision = trust_state.Decision(public_pem(ch.pins.k2), 2, frozenset({fp(revoked)}))
    trust_state.write_trust_state(ch.home, decision, latest="0.1.0", document_serial=5)
    before = ch.state_bytes()

    run = ch.install(public_pem(revoked), "--replace", stub_curl=True)

    assert run.returncode == 1
    assert run.stderr.splitlines()[-1] == OUT_OF_DATE
    assert run.curl_calls == 0
    assert ch.state_bytes() == before
    assert layout.read_current_version(ch.home) == "0.1.0"


def test_the_same_key_id_outside_the_revoked_array_does_not_match(ch: Channel) -> None:
    ch.existing_home()
    ch.seed_epoch_two()
    state = json.loads(ch.state_bytes())
    state["a_note"] = fp(ch.pins.k3)  # planted next to the real fields, not in revoked_keys
    (ch.home / trust_state.TRUST_STATE_FILE).write_text(json.dumps(state))
    ch.publish(ch.pins.k3, serial=9)

    run = ch.install(public_pem(ch.pins.k3), "--replace")

    assert OUT_OF_DATE not in run.stderr
    assert run.returncode != 0  # the stored main key is K2, so a K3 document is refused later
    assert layout.read_current_version(ch.home) == "0.1.0"


def _spki_der(prefix_tail: bytes, key: bytes) -> bytes:
    return bytes.fromhex("302a30050603") + prefix_tail + b"\x03\x21\x00" + key


def _pem(der: bytes) -> str:
    body = base64.encodebytes(der).decode("ascii")
    return f"-----BEGIN PUBLIC KEY-----\n{body}-----END PUBLIC KEY-----\n"


def _p256_pem() -> str:
    key = ec.generate_private_key(ec.SECP256R1()).public_key()
    raw = key.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return raw.decode("ascii")


@pytest.mark.parametrize(
    "bad_pin",
    [
        pytest.param(_p256_pem(), id="wrong-length"),
        pytest.param(_pem(_spki_der(bytes.fromhex("2b6571"), bytes(32))), id="wrong-oid"),
        pytest.param(_pem(_spki_der(bytes.fromhex("2b6570"), bytes(33))), id="trailing-byte"),
    ],
)
def test_a_pin_that_is_not_an_ed25519_spki_is_refused_before_any_fetch(
    ch: Channel, bad_pin: str
) -> None:
    ch.existing_home()
    ch.seed_epoch_two()

    run = ch.install(bad_pin, "--replace", stub_curl=True)

    assert run.returncode == 1 and run.curl_calls == 0
    assert OUT_OF_DATE not in run.stderr
    assert layout.read_current_version(ch.home) == "0.1.0"


# ------------------------------------------------------------------ corrupt state recovery
def test_replace_with_corrupt_state_and_a_python_side_fault_changes_nothing(ch: Channel) -> None:
    """The shell verifies the document under its pin; the bundle's Python pins another key, so
    first_install refuses it. Both files must be byte-identical afterwards."""
    ch.existing_home()
    (ch.home / trust_state.TRUST_STATE_FILE).write_bytes(b"{ corrupt")
    ch.publish(ch.pins.k2)
    other = ch.tmp / "other.pem"
    other.write_text(public_pem(ch.pins.k3))

    run = ch.install(public_pem(ch.pins.k2), "--replace", main_pin=other)

    assert run.returncode != 0
    assert ch.state_bytes() == b"{ corrupt"
    assert (ch.home / "settings.json").read_bytes() == SETTINGS
    assert layout.read_current_version(ch.home) == "0.1.0"


def test_replace_with_corrupt_state_resets_it_from_the_verified_document(ch: Channel) -> None:
    ch.existing_home()
    (ch.home / trust_state.TRUST_STATE_FILE).write_bytes(b"{ corrupt CORRUPT-MARKER")
    ch.publish(ch.pins.k2, serial=11)

    run = ch.install(public_pem(ch.pins.k2), "--replace")

    assert run.returncode == 0, run.stderr
    assert "reset" in run.stderr and "CORRUPT-MARKER" not in run.stderr
    assert trust_state.read_trust_state(ch.home).serial == 11
    assert (ch.home / "settings.json").read_bytes() == SETTINGS
    assert layout.read_current_version(ch.home) == "0.2.0"


# ------------------------------------------------------------------ recovery cannot undo a revocation
def test_replace_with_corrupt_state_refuses_a_revoked_key_and_places_nothing(ch: Channel) -> None:
    ch.existing_home()
    (ch.home / trust_state.TRUST_STATE_FILE).write_bytes(b"{ corrupt")
    ch.publish(ch.pins.k1, statement=_statement(ch))  # signed by K1, revoked by its own statement

    run = ch.install(public_pem(ch.pins.k1), "--replace")

    assert run.returncode != 0 and "upgrade_key_revoked" in run.stderr
    assert ch.state_bytes() == b"{ corrupt"
    assert layout.read_current_version(ch.home) == "0.1.0"
    assert [d.name for d in layout.versions_dir(ch.home).iterdir()] == ["0.1.0"]


def test_a_normal_install_refuses_corrupt_state_even_with_a_statement(ch: Channel) -> None:
    ch.home.mkdir()
    (ch.home / trust_state.TRUST_STATE_FILE).write_bytes(b"{ corrupt")
    ch.publish(ch.pins.k2, statement=_statement(ch))

    run = ch.install(public_pem(ch.pins.k2))

    assert run.returncode != 0 and "no readable 'serial'" in run.stderr
    assert ch.state_bytes() == b"{ corrupt"
    assert layout.read_current_version(ch.home) is None


def test_replace_never_combines_with_uninstall(ch: Channel) -> None:
    ch.existing_home()

    run = ch.install(public_pem(ch.pins.k2), "--replace", "uninstall")

    assert run.returncode != 0 and "cannot be combined" in run.stderr
    assert (ch.home / "settings.json").read_bytes() == SETTINGS
    assert layout.read_current_version(ch.home) == "0.1.0"


def test_a_bundle_with_the_old_helper_is_installed_with_the_old_call(ch: Channel) -> None:
    """`--version <older>` runs the selected bundle's own helper. The call form comes from what the
    bundle supports, so an older bundle gets the 3-argument call and installs."""
    ch.old_helper = True
    ch.publish(ch.pins.k2)

    run = ch.install(public_pem(ch.pins.k2))

    assert run.returncode == 0, run.stderr
    assert layout.read_current_version(ch.home) == "0.2.0"
    logged = (ch.tmp / "old_helper.log").read_text().split()
    assert len(logged) == 7 and logged[-1].endswith("version.json")


def test_an_older_bundle_is_refused_when_the_home_holds_rotation_state(ch: Channel) -> None:
    """An old helper rewrites trust_state.json with only `latest` and `serial`, which would drop the
    key epoch and the revoked set. The install stops before it calls the helper."""
    ch.home.mkdir()
    ch.seed_epoch_two(serial=3)
    before = ch.state_bytes()
    ch.old_helper = True
    ch.publish(ch.pins.k2, serial=9)

    run = ch.install(public_pem(ch.pins.k2))

    assert run.returncode != 0 and "cannot keep the key-rotation state" in run.stderr
    assert ch.state_bytes() == before
    assert not (ch.tmp / "old_helper.log").exists()
    assert layout.read_current_version(ch.home) is None


def test_an_older_bundle_is_refused_when_the_state_file_is_unreadable(ch: Channel) -> None:
    ch.home.mkdir()
    (ch.home / trust_state.TRUST_STATE_FILE).write_bytes(b"{ corrupt")
    ch.old_helper = True
    ch.publish(ch.pins.k2)

    run = ch.install(public_pem(ch.pins.k2))

    assert run.returncode != 0 and "no readable 'serial'" in run.stderr
    assert ch.state_bytes() == b"{ corrupt"
    assert not (ch.tmp / "old_helper.log").exists()


def test_an_older_bundle_installs_over_a_state_with_no_rotation_data(ch: Channel) -> None:
    ch.home.mkdir()
    no_rotation = trust_state.Decision(None, 1, frozenset())
    trust_state.write_trust_state(ch.home, no_rotation, latest="0.0.1", document_serial=3)
    ch.old_helper = True
    ch.publish(ch.pins.k2, serial=9)

    run = ch.install(public_pem(ch.pins.k2))

    assert run.returncode == 0, run.stderr
    assert (ch.tmp / "old_helper.log").exists()
    assert layout.read_current_version(ch.home) == "0.2.0"


_RAW_STATES = {
    "split-lines": '{"serial":3,\n"key_epoch":\n2,\n"revoked_keys":[\n"'
    + "a" * 64
    + '"],"latest":"1"}',
    "no-top-level-serial": '{"extra":{"serial":3}}',
    "huge-epoch": '{"serial":3,"key_epoch":99999999999999999999,"revoked_keys":[]}',
}


@pytest.mark.parametrize("raw", _RAW_STATES.values(), ids=_RAW_STATES.keys())
def test_an_older_bundle_is_refused_over_rotation_data_however_the_file_is_laid_out(
    ch: Channel, raw: str
) -> None:
    ch.home.mkdir()
    (ch.home / trust_state.TRUST_STATE_FILE).write_text(raw)
    ch.old_helper = True
    ch.publish(ch.pins.k2, serial=9)

    run = ch.install(public_pem(ch.pins.k2))

    assert run.returncode != 0 and "cannot keep the key-rotation state" in run.stderr
    # the refusal is the parser's verdict, not an interpreter crash
    assert (ch.tmp / "verdict_rc.log").read_text() == "0\n"
    assert ch.state_bytes() == raw.encode()
    assert not (ch.tmp / "old_helper.log").exists()


def test_rotation_data_in_a_nested_extra_field_does_not_block_the_old_call(ch: Channel) -> None:
    ch.home.mkdir()
    raw = (
        '{"serial":3,"key_epoch":1,"revoked_keys":[],"extra":{"key_epoch":2,"revoked_keys":["a"]}}'
    )
    (ch.home / trust_state.TRUST_STATE_FILE).write_text(raw)
    ch.old_helper = True
    ch.publish(ch.pins.k2, serial=9)

    run = ch.install(public_pem(ch.pins.k2))

    assert run.returncode == 0, run.stderr
    assert (ch.tmp / "old_helper.log").exists()


def test_every_path_install_hands_first_install_is_a_file_install_wrote(ch: Channel) -> None:
    ch.existing_home()
    ch.publish(ch.pins.k1)

    run = ch.install(public_pem(ch.pins.k1), "--replace")

    assert run.returncode == 0, run.stderr
    assert not (ch.tmp / "fi_paths.log").exists(), (ch.tmp / "fi_paths.log").read_text()
    calls = (ch.tmp / "fi_calls.log").read_text()
    assert "version.json" in calls and "vdoc.sig" in calls


def _broken_bare_openssl(ch: Channel) -> Path:
    """A PATH dir whose `openssl` always fails, so only an explicitly chosen binary can work."""
    shims = ch.tmp / "broken_openssl"
    shims.mkdir()
    stub = shims / "openssl"
    stub.write_text("#!/bin/sh\nexit 1\n")
    stub.chmod(0o755)
    return shims


@needs_openssl_route
def test_replace_with_existing_trust_state_uses_the_selected_openssl_not_a_bare_one(
    ch: Channel,
) -> None:
    ch.existing_home()
    ch.seed_epoch_two()
    ch.publish(ch.pins.k2, serial=7)

    run = ch.install(
        public_pem(ch.pins.k2),
        "--replace",
        path_dirs=(_broken_bare_openssl(ch),),
        env_extra={"DECOY_OPENSSL": str(REAL_OPENSSL)},
    )

    assert run.returncode == 0, run.stderr
    assert "verifier: openssl " + str(REAL_OPENSSL) in run.stderr
    assert layout.read_current_version(ch.home) == "0.2.0"


@needs_openssl_route
def test_a_revoked_pin_is_refused_before_download_when_only_a_chosen_openssl_works(
    ch: Channel,
) -> None:
    ch.existing_home()
    ch.seed_epoch_two()  # K1 is revoked
    ch.publish(ch.pins.k1, serial=7)

    run = ch.install(
        public_pem(ch.pins.k1),
        "--replace",
        stub_curl=True,
        path_dirs=(_broken_bare_openssl(ch),),
        env_extra={"DECOY_OPENSSL": str(REAL_OPENSSL)},
    )

    assert run.returncode != 0 and OUT_OF_DATE in run.stderr
    assert run.curl_calls == 0
    assert layout.read_current_version(ch.home) == "0.1.0"
