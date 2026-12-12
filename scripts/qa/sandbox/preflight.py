"""Node preflight for a QA pass (QA-BETA S3 plan 4.1): refuse a node that is not ready, then print
one launcher line per tester.

    python -m scripts.qa.launch preflight --pass ID --run-root DIR --findings-root DIR \
        --image REF@sha256:... --bundle DIR [--time-box MINUTES] [--dist DIR]

It lives in the sandbox package because it builds container commands, which only the sandbox
package and the launcher may do (`argv.py` holds every `podman` row). It refuses with a fixed
message when the proxy is not running, when the config the proxy mounted differs from the
repository file (or is the repository file itself), when the image is not named by digest or holds
other module copies, when the bundle is not the spec's CLI version, when the token file fails its
checks, when the scan inputs do not load, or when a tester's persona does not fit its brief.
"""

from __future__ import annotations

import argparse
import hashlib
import shlex
import sys
from collections.abc import Callable
from pathlib import Path

from scripts.qa import findings, tokenfile
from scripts.qa.corpus.manifest import load_manifest
from scripts.qa.passes import (
    BRIEFS_DIR,
    CONTEXTS,
    PassSpec,
    SavedPass,
    Tester,
    check_spec,
    corpus_hashes,
    read_saved,
)
from scripts.qa.sandbox import Result, SandboxError, argv, check_module_copies, run_command
from scripts.qa.sandbox.candidates import LINUX_TARGET
from scripts.qa.sandbox.session import SessionConfig, persona_of
from scripts.qa.scan import ScanInputs
from scripts.qa.sweep import NothingRead, RefusalSetError
from scripts.qa.textio import Refused

DEFAULT_TIME_BOX = 120  # minutes: the two-hour charter of every brief
Run = Callable[..., Result]


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _check_proxy(run: Run) -> None:
    running = run(argv.inspect_proxy_running(), timeout=30)
    if running.code != 0 or running.out.strip() != b"true":
        raise Refused("the proxy container is not running")
    source = run(argv.inspect_proxy_conf_source(), timeout=30)
    mounted = Path(source.out.decode("utf-8", "replace").strip())
    if source.code != 0 or not mounted.is_absolute():
        raise Refused("the proxy config mount could not be read")
    if mounted.resolve() == argv.PROXY_CONF.resolve():
        raise Refused("the proxy mounts the repository config, not a copy made at its start")
    if not mounted.is_file() or _hash(mounted) != _hash(argv.PROXY_CONF):
        raise Refused("the proxy config differs from the repository file")


def _check_image(run: Run, image: str) -> None:
    got = run(argv.image_hash(image), timeout=120)  # refuses an image not named by digest
    if got.code != 0:
        raise Refused("the image modules could not be hashed")
    check_module_copies(got.out)


def _check_bundle(run: Run, bundle: Path, cli_version: str) -> None:
    shown = run([str(Path(bundle) / "decoy"), "--version"], timeout=30)
    if shown.code != 0 or shown.out.decode("utf-8", "replace").strip() != f"decoy {cli_version}":
        raise Refused("the bundle is not the CLI version of the pass spec")


def launch_line(
    saved: SavedPass, tester: Tester, folder: Path, *, findings_root: Path, image: str,
    bundle: Path, time_box: int, dist: Path | None,
) -> str:  # fmt: skip
    """One launcher command line, from the saved pass only. It names paths and ids, never a token."""
    parts = [
        "python", "-m", "scripts.qa.launch", "run", tester.id, "--brief", tester.brief,
        "--pass", saved.spec.pass_id, "--run-root", str(folder.parent),
        "--findings-root", str(findings_root), "--context", str(folder / CONTEXTS / f"{tester.id}.toml"),
        "--briefs", str(folder / BRIEFS_DIR / tester.id), "--image", image,
        "--bundle", str(bundle), "--docs", str(folder / findings.DOCS_SNAPSHOT),
        "--time-box", str(time_box),
    ]  # fmt: skip
    parts += ["--corpus", str(folder / findings.CORPUS_COPY / tester.corpus_item)]  # its item only
    if dist is not None:
        parts += ["--dist", str(dist)]
    return shlex.join(parts)


def _check_corpus(saved: SavedPass, folder: Path) -> None:
    """The pass's corpus copies hold exactly the files `init` verified, byte for byte."""
    manifest = {i.id: i for i in load_manifest(findings.MANIFEST)}
    for item_id in saved.spec.corpus_items:
        bad = False
        try:
            names = list(saved.corpus[item_id])
            bad = (
                corpus_hashes(manifest[item_id], folder / findings.CORPUS_COPY, names)
                != saved.corpus[item_id]
            )
        except (KeyError, ValueError, OSError):
            bad = True
        if bad:
            raise Refused(f"corpus item {item_id} is not what init verified")


def preflight(
    run_root: Path, pass_id: str, image: str, bundle: Path, findings_root: Path, *,
    run: Run = run_command, time_box: int = DEFAULT_TIME_BOX, dist: Path | None = None,
    token_path: Path = tokenfile.TOKEN_PATH,
) -> list[str]:  # fmt: skip
    """Refuse the pass when the node is not ready; else one launcher line per tester.

    The spec, the corpus and the assignments come from the pass folder `init` saved, never from a
    newer file, so what a tester is given is what `init` scanned against.
    """
    if findings.PASS_ID.fullmatch(pass_id) is None:
        raise Refused("the pass id is not valid")
    folder = Path(run_root).resolve() / pass_id
    bundle, findings_root = Path(bundle).resolve(), Path(findings_root).resolve()
    dist = None if dist is None else Path(dist).resolve()
    saved = read_saved(folder)
    spec = saved.spec
    check_spec(spec, load_manifest(findings.MANIFEST))
    if spec.pass_id != pass_id or set(saved.testers) != {t.id for t in spec.testers}:
        raise Refused("the saved pass is not the pass named")
    _check_corpus(saved, folder)
    _check_proxy(run)
    _check_image(run, image)
    _check_bundle(run, bundle, spec.cli_version)
    _check_testers(spec, findings_root, dist)
    token = tokenfile.read_token(token_path)  # refuses a wrong mode, owner or folder
    ScanInputs.load(folder, token)  # needles and refusal set load and are not empty
    return [
        launch_line(
            saved, t, folder, findings_root=findings_root, image=image, bundle=bundle,
            time_box=time_box, dist=dist,
        )
        for t in spec.testers
    ]  # fmt: skip


def _check_testers(spec: PassSpec, findings_root: Path, dist: Path | None) -> None:
    """The launcher's own rules, before any launch: Linux platform, persona and brief agree."""
    for tester in spec.testers:
        context = tester.context(spec)
        if context.platform != LINUX_TARGET:
            raise Refused("the sandbox runs the Linux target only")
        SessionConfig.for_launch(tester.brief, Path(findings_root), (), context)
        if persona_of(tester.brief) == "P1" and dist is None:  # the launcher's own rule
            raise Refused("a P1 tester needs --dist: the signed release inputs")


def add_arguments(sub: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    p = sub.add_parser("preflight")
    for flag in ("run-root", "findings-root", "bundle"):
        p.add_argument(f"--{flag}", type=Path, required=True)
    p.add_argument("--pass", dest="pass_id", required=True)
    p.add_argument("--image", required=True)
    p.add_argument("--dist", type=Path)
    p.add_argument("--time-box", type=int, default=DEFAULT_TIME_BOX)


def run_cli(args: argparse.Namespace) -> int:
    """Print the launcher lines, or the fixed refusal and exit 1."""
    try:
        lines = preflight(
            args.run_root, args.pass_id, args.image, args.bundle, args.findings_root,
            time_box=args.time_box, dist=args.dist,
        )  # fmt: skip
    except (Refused, SandboxError, tokenfile.TokenError, NothingRead, RefusalSetError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0
