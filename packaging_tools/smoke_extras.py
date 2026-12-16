"""The release smoke steps that prove the bundled extras work in the installed slot.

`smoke_install._Candidate` mixes these in after the template step. Each method is one name in
`candidate.SMOKE_STEPS`. All of them run the installed slot through `VerifiedInstall._slot_run`
or the launcher, so the last step, `slot_verify`, can prove nothing wrote into the signed slot.
Fixtures are synthetic. The mask secret is a fixed test value in a private file outside the slot.
"""

from __future__ import annotations

import csv
import io
import json
import os
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from packaging_tools._verified_install import StepFailed, pipeline_secret_env

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

SMOKE_DIR = Path(__file__).resolve().parent / "smoke"
RELEASE_INPUTS = Path(__file__).resolve().parent / "release_inputs.toml"


def expected_ner_model() -> tuple[str, str]:
    """The NER model (distribution name, version) the release inputs pin. The installed
    distribution is looked up separately, so a wheel that disagrees with the pin still fails."""
    table = tomllib.loads(RELEASE_INPUTS.read_text(encoding="utf-8"))["ner_model"]
    return str(table["name"]).replace("_", "-"), str(table["version"])


NER_TEXT = "Barack Obama lives in Paris."
NER_EXPECTED = "[REDACTED:person_name] lives in [REDACTED:location]."
GEO_POINT = "37.775938728915946,-122.41795063018799"
GEO_CELL = "8928308280fffff"
# Fixed test value, not a secret: it keys the date shift and the Mimesis comparison.
TEST_SECRET = "0123456789abcdef" * 4
MIMESIS_PROVIDERS = (
    "person_name",
    "person_first_name",
    "person_last_name",
    "person_full_name",
    "person_email",
)
# `decoy.telemetry` is the one CLI module that imports opentelemetry. Importing it pulls in the
# SDK and the OTLP protobuf encoder it needs, so a bundle missing either fails here.
_IMPORTS = "import boto3, google.cloud.storage, decoy.telemetry"
# The keyed Mimesis run on this input writes exactly the rows in `smoke/mimesis.expected.csv`.
# Re-recorded for engine 0.28.17 (2026-12-16): a value-keyed `faker` rule now builds its pool
# without the namespace, so the same secret and input give new names (engine CHANGELOG 0.28.17).
MIMESIS_HEADER = "name,first,last,full,email"
MIMESIS_ROWS = "\n".join(f"n{n},f{n},l{n},p{n},e{n}@example.invalid" for n in range(1, 6))
MIMESIS_INPUT = f"{MIMESIS_HEADER}\n{MIMESIS_ROWS}\n"
MIMESIS_EXPECTED = SMOKE_DIR / "mimesis.expected.csv"
OTEL_SPAN = "decoy.run"
# Runs inside the slot with the bundle's own OTLP classes: the bodies are files named on the command
# line, and a body that does not decode as an export request counts for nothing.
_OTEL_DECODE = (
    "import sys\n"
    "from google.protobuf.message import DecodeError\n"
    "from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest\n"
    "found = False\n"
    "for path in sys.argv[1:]:\n"
    "    msg = ExportTraceServiceRequest()\n"
    "    try:\n"
    "        with open(path, 'rb') as handle:\n"
    "            msg.ParseFromString(handle.read())\n"
    "    except DecodeError:\n"
    "        continue\n"
    "    for resource in msg.resource_spans:\n"
    "        for scope in resource.scope_spans:\n"
    f"            found = found or any(span.name == {OTEL_SPAN!r} for span in scope.spans)\n"
    "print(found)"
)
_BINDING = (
    "from decoy_engine.providers_v2 import get_default_registry\n"
    "r = get_default_registry()\n"
    f"names = {MIMESIS_PROVIDERS!r}\n"
    "print(all(type(r.get_adapter(n)).__name__ == 'MimesisAdapter' for n in names))"
)


def run_outputs(stdout: str, work: Path) -> list[Path] | None:
    """The files a green `decoy run --json` wrote, or None.

    A run writes into the implicit project's run folder (`out/<pipeline>/<run id>/`), not
    beside the pipeline, so the payload's `outputs` is the only reliable place to find them.
    Every path must be a file under ``work``.
    """
    try:
        payload = json.loads(stdout)
    except ValueError:
        return None
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        return None
    outputs = payload.get("outputs")
    if not isinstance(outputs, list) or not outputs:
        return None
    base = work.resolve()
    paths = []
    for entry in outputs:
        raw = entry.get("path") if isinstance(entry, dict) else None
        if not isinstance(raw, str):
            return None
        path = Path(raw).resolve()
        if not path.is_file() or not path.is_relative_to(base):
            return None
        paths.append(path)
    return paths


class ExtraChecks:
    """Mixin: needs `root`, `pubkey_path`, `_decoy`, `_slot_run`, `_workdir` and `bundle_python`."""

    def models(self) -> None:
        run = self._decoy("models", "list", "--json")
        try:
            rows = json.loads(run.stdout)["models"]
            ner = next(r for r in rows if r["source"] == "ner")
        except (ValueError, KeyError, StopIteration, TypeError):
            raise StepFailed("smoke_models_failed") from None
        if run.returncode != 0 or ner.get("available") is not True:
            raise StepFailed("smoke_models_failed")
        name, version = expected_ner_model()
        found = self._slot_run("-c", f"import importlib.metadata as m; print(m.version({name!r}))")
        if found.returncode != 0 or found.stdout.strip() != version:
            raise StepFailed("smoke_models_failed")

    def ner(self) -> None:
        out = self._pipeline("ner", "id,body\n" + f'1,"{NER_TEXT}"\n', "smoke_ner_failed")
        if out != [["id", "body"], ["1", NER_EXPECTED]]:
            raise StepFailed("smoke_ner_failed")

    def geo(self) -> None:
        points = "pos\n" + f'"{GEO_POINT}"\n' * 5
        if self._pipeline("geo", points, "smoke_geo_failed") != [["pos"], *[[GEO_CELL]] * 5]:
            raise StepFailed("smoke_geo_failed")

    def imports(self) -> None:
        run = self._slot_run("-c", _IMPORTS)
        if run.returncode != 0:
            raise StepFailed("smoke_imports_failed")
        self._otel_span()

    def _otel_span(self) -> None:
        """Run one pipeline with `--otel-endpoint` on a loopback collector, then decode what it
        received inside the slot and require a span named `decoy.run`. A missing exporter or a
        broken encoder fails here."""
        bodies: list[bytes] = []

        class Collector(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                size = int(self.headers.get("Content-Length") or 0)
                bodies.append(self.rfile.read(size))
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args: object) -> None:
                return

        server = HTTPServer(("127.0.0.1", 0), Collector)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/v1/traces"
            points = "pos\n" + f'"{GEO_POINT}"\n' * 5
            self._pipeline(
                "geo", points, "smoke_imports_failed", attempt=2, extra=("--otel-endpoint", url)
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        files = []
        for number, body in enumerate(bodies):
            files.append(self.root / f"otel-body-{number}.bin")
            files[-1].write_bytes(body)
        if not files:
            raise StepFailed("smoke_imports_failed")
        decoded = self._slot_run("-c", _OTEL_DECODE, *map(str, files))
        if decoded.returncode != 0 or decoded.stdout.strip() != "True":
            raise StepFailed("smoke_imports_failed")

    def date_shift(self) -> None:
        out = self._pipeline(
            "date_shift", "day\n2024-02-28\n", "smoke_date_shift_failed", keyed=True
        )
        if out != [["day"], ["2024-02-29"]]:
            raise StepFailed("smoke_date_shift_failed")

    def mimesis(self) -> None:
        bound = self._slot_run("-c", _BINDING)
        if bound.returncode != 0 or bound.stdout.strip() != "True":
            raise StepFailed("smoke_mimesis_failed")
        expected = list(csv.reader(io.StringIO(MIMESIS_EXPECTED.read_text(encoding="utf-8"))))
        for attempt in (1, 2):
            out = self._pipeline(
                "mimesis", MIMESIS_INPUT, "smoke_mimesis_failed", keyed=True, attempt=attempt
            )
            if out != expected:
                raise StepFailed("smoke_mimesis_failed")

    def slot_verify(self) -> None:
        """After every import and run, the slot must still be exactly what was signed."""
        slot = self.bundle_python().parents[2]
        run = self._slot_run(
            "-m", "decoy.distribution.verify_extracted", str(slot), str(self.pubkey_path)
        )
        if run.returncode != 0 or "OK: bundle manifest verified" not in run.stdout:
            raise StepFailed("smoke_slot_dirty")

    def _run_pipeline(self, pipeline: Path, *flags: str) -> subprocess.CompletedProcess:
        """The one way a smoke step runs a pipeline file with `decoy run`, from the file's folder.
        A pipeline that names its mask secret by environment variable gets a fresh one, in this
        child's env only (`pipeline_secret_env`)."""
        return self._decoy(
            "run",
            pipeline.name,
            *flags,
            cwd=pipeline.parent,
            extra_env=pipeline_secret_env(pipeline.read_text(encoding="utf-8")),
        )

    def _pipeline(
        self,
        name: str,
        text: str,
        code: str,
        *,
        keyed: bool = False,
        attempt: int = 1,
        extra: tuple[str, ...] = (),
    ) -> list[list[str]]:
        """Run `smoke/<name>.yaml` on the CSV ``text`` and return the one output file's rows. The
        engine quotes every cell, so rows are compared after parsing, not as bytes. Each attempt
        gets its own folder, so a second run of the same pipeline starts clean."""
        work = self._workdir(f"{name}-{attempt}")
        shutil.copyfile(SMOKE_DIR / f"{name}.yaml", work / f"{name}.yaml")
        (work / "input.csv").write_text(text, encoding="utf-8")
        args = ["--json", *extra]
        if keyed:
            args += ["--mask-secret", f"file:{self._test_secret()}"]
        run = self._run_pipeline(work / f"{name}.yaml", *args)
        written = run_outputs(run.stdout, work) if run.returncode == 0 else None
        if written is None or len(written) != 1:
            raise StepFailed(code)
        return list(csv.reader(io.StringIO(written[0].read_text(encoding="utf-8"))))

    def _test_secret(self) -> Path:
        """The fixed test secret in a private file under the temp root, written once."""
        secret = self.root / "smoke-test-secret"
        if not secret.exists():
            fd = os.open(secret, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(TEST_SECRET)
        return secret
