"""AT-N1: `packaging_tools.release_net` against a local TLS server. No test leaves the machine."""

from __future__ import annotations

import datetime as dt
import http.client
import ipaddress
import json
import ssl
import threading
import urllib.error
from collections.abc import Iterator
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from packaging_tools import release_net
from packaging_tools.verified_install import StepFailed
from tests.unit.release._stage_fixture import ROOT

from decoy.distribution import release_identity

SECRET = "SENTINEL-token-do-not-print"
ASSETS_PATH = f"/repos/{release_identity.CLI_REPO}"


def _certificate(directory: Path) -> tuple[Path, Path]:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    cert_path, key_path = directory / "cert.pem", directory / "key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


class _Server:
    """Answers from `routes`: path -> list of (status, headers, body); the last entry repeats."""

    def __init__(self, httpd: ThreadingHTTPServer) -> None:
        self.httpd = httpd
        self.routes: dict[str, list[tuple[int, dict[str, str], bytes]]] = {}
        self.seen: list[tuple[str, str | None]] = []
        self.agents: list[str | None] = []
        self.port = httpd.server_address[1]

    def url(self, path: str, host: str = "127.0.0.1") -> str:
        return f"https://{host}:{self.port}{path}"


@pytest.fixture(scope="module")
def _tls(tmp_path_factory) -> tuple[Path, Path]:
    return _certificate(tmp_path_factory.mktemp("tls"))


@pytest.fixture
def server(_tls, monkeypatch) -> Iterator[_Server]:
    cert, key = _tls

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            box.seen.append((self.path, self.headers.get("Authorization")))
            box.agents.append(self.headers.get("User-Agent"))
            answers = box.routes.get(self.path, [(404, {}, b"")])
            status, headers, body = answers.pop(0) if len(answers) > 1 else answers[0]
            if status == 0:  # drop the connection with no response
                self.close_connection = True
                return
            self.send_response(status)
            headers = {"Content-Length": str(len(body))} | headers
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    box = _Server(httpd)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    for name in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(release_net, "_context", lambda: ssl.create_default_context(cafile=cert))
    monkeypatch.setattr(release_net, "_sleep", lambda seconds: None)
    monkeypatch.setattr(release_net, "API_ORIGIN", box.url(""))
    monkeypatch.setattr(release_net, "DOWNLOAD_ORIGIN", box.url(""))
    yield box
    httpd.shutdown()
    httpd.server_close()


def _get(server: _Server, path: str = "/f", **kwargs: object) -> bytes | None:
    options: dict[str, object] = {"hosts": frozenset(), "limit": 1024} | kwargs
    return release_net.get(server.url(path), **options)  # type: ignore[arg-type]


def _failed(call, *args: object, **kwargs: object) -> StepFailed:
    with pytest.raises(StepFailed) as caught:
        call(*args, **kwargs)
    error = caught.value
    assert error.args == ("release_fetch_failed",)
    assert error.__cause__ is None and error.__context__ is None
    return error


def test_a_200_returns_the_body_and_sends_the_token(server) -> None:
    server.routes["/f"] = [(200, {}, b"body")]
    assert _get(server, token="abc") == b"body"
    assert server.seen == [("/f", "Bearer abc")]


def test_every_request_names_the_release_tooling(server) -> None:
    """The host of the update document answers 403 to the default agent of urllib."""
    server.routes["/f"] = [(302, {"Location": server.url("/g")}, b"")]
    server.routes["/g"] = [(200, {}, b"body")]
    assert _get(server, hosts=frozenset({"127.0.0.1"})) == b"body"
    assert server.agents == ["decoy-release", "decoy-release"]


def test_a_404_is_none(server) -> None:
    assert _get(server) is None
    assert len(server.seen) == 1


@pytest.mark.parametrize("status", [201, 204, 403, 422])
def test_another_status_is_refused_without_a_retry(server, status: int) -> None:
    server.routes["/f"] = [(status, {}, b"")]
    _failed(_get, server)
    assert len(server.seen) == 1


@pytest.mark.parametrize("first", [500, 503, 0], ids=["500", "503", "dropped"])
def test_a_transient_failure_is_retried(server, first: int) -> None:
    server.routes["/f"] = [(first, {}, b""), (200, {}, b"ok")]
    assert _get(server) == b"ok"
    assert len(server.seen) == 2


def test_three_500s_fail_after_two_retries(server) -> None:
    server.routes["/f"] = [(500, {}, b"")]
    _failed(_get, server)
    assert len(server.seen) == 3


def test_a_body_cut_short_is_retried_and_never_returned(server) -> None:
    server.routes["/f"] = [(200, {"Content-Length": "10", "Connection": "close"}, b"cut")]
    _failed(_get, server)
    assert len(server.seen) == 3


def test_the_size_limit_holds(server) -> None:
    server.routes["/f"] = [(200, {}, b"x" * 8)]
    assert _get(server, limit=8) == b"x" * 8
    _failed(_get, server, limit=7)


@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1/f", "file:///etc/hosts", "https://user:pw@127.0.0.1/f", "https:///f"],
)
def test_only_a_plain_https_url_is_read(url: str) -> None:
    _failed(release_net.get, url, hosts=frozenset(), limit=10)


def test_a_redirect_to_an_unlisted_host_is_refused(server) -> None:
    server.routes["/f"] = [(302, {"Location": server.url("/g", "localhost")}, b"")]
    server.routes["/g"] = [(200, {}, b"elsewhere")]
    _failed(_get, server, token=SECRET)
    assert [path for path, _ in server.seen] == ["/f"]


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_to_a_listed_host_gets_no_token(server, status: int) -> None:
    server.routes["/f"] = [(status, {"Location": server.url("/g", "localhost")}, b"")]
    server.routes["/g"] = [(200, {}, b"there")]
    assert _get(server, hosts=frozenset({"localhost"}), token="abc") == b"there"
    assert server.seen == [("/f", "Bearer abc"), ("/g", None)]


def test_a_redirect_off_https_or_without_end_is_refused(server) -> None:
    server.routes["/f"] = [(302, {"Location": "http://localhost/g"}, b"")]
    _failed(_get, server, hosts=frozenset({"localhost"}))
    server.routes["/f"] = [(302, {"Location": server.url("/f")}, b"")]
    _failed(_get, server, hosts=frozenset({"127.0.0.1"}))
    server.routes["/f"] = [(302, {}, b"")]
    _failed(_get, server)


def test_an_error_carries_no_credential(server, capfd) -> None:
    """A token with a newline makes the HTTP library raise an error that quotes the header."""
    _failed(_get, server, token=SECRET + "\nX: y")
    out, err = capfd.readouterr()
    assert SECRET not in out + err


def test_no_credential_header_reaches_a_redirect_target(server) -> None:
    """`get` takes a token and no headers, so a credential has one way in and it stops at the
    first host."""
    with pytest.raises(TypeError):
        _get(server, headers={"Cookie": SECRET})
    server.routes[f"{ASSETS_PATH}/x"] = [(302, {"Location": server.url("/g")}, b"")]
    _failed(release_net.get_json, f"{ASSETS_PATH}/x", token=SECRET)
    assert [path for path, _ in server.seen] == [f"{ASSETS_PATH}/x"]


def test_get_json_reads_only_the_cli_repository(server) -> None:
    server.routes[f"{ASSETS_PATH}/actions/runs/1"] = [(200, {}, b'{"id": 1}')]
    assert release_net.get_json(f"{ASSETS_PATH}/actions/runs/1") == {"id": 1}
    assert release_net.get_json(f"{ASSETS_PATH}/actions/runs/2") is None
    before = len(server.seen)
    for path in (
        "/repos/someone/else/releases",
        ASSETS_PATH + "-fork/releases",
        ASSETS_PATH + "/../else",
        ASSETS_PATH + "/x#y",
        ASSETS_PATH + "/x\n",
        "https://example.invalid/x",
    ):
        _failed(release_net.get_json, path)
    assert len(server.seen) == before


@pytest.mark.parametrize("body", [b"<html>", b"null", b""], ids=["html", "null", "empty"])
def test_get_json_refuses_a_body_that_is_not_an_answer(server, body: bytes) -> None:
    """None is a 404 and nothing else: a caller may create a release on it."""
    server.routes[f"{ASSETS_PATH}/x"] = [(200, {}, body)]
    _failed(release_net.get_json, f"{ASSETS_PATH}/x")


def _asset_routes(server: _Server, pages: list[list[str]]) -> None:
    server.routes[f"{ASSETS_PATH}/releases/tags/v1.0.0"] = [(200, {}, b'{"id": 7}')]
    for number, names in enumerate(pages, start=1):
        body = json.dumps([{"name": name} for name in names]).encode()
        path = f"{ASSETS_PATH}/releases/7/assets?per_page=100&page={number}"
        server.routes[path] = [(200, {}, body)]


def test_asset_names_reads_every_page(server) -> None:
    first = [f"a{i}" for i in range(100)]
    _asset_routes(server, [first, ["last"]])
    assert release_net.asset_names("1.0.0") == frozenset([*first, "last"])
    assert len(server.seen) == 3


@pytest.mark.parametrize(
    ("release", "page"),
    [
        (b'{"id": true}', b"[]"),
        (b"[]", b"[]"),
        (b'{"id": 7}', b'{"name": "a"}'),
        (b'{"id": 7}', b'[{"name": 1}]'),
        (b'{"id": 7}', b'["a"]'),
    ],
    ids=["bool-id", "release-list", "page-object", "number-name", "bare-string"],
)
def test_asset_names_refuses_a_wrong_shape(server, release: bytes, page: bytes) -> None:
    server.routes[f"{ASSETS_PATH}/releases/tags/v1.0.0"] = [(200, {}, release)]
    server.routes[f"{ASSETS_PATH}/releases/7/assets?per_page=100&page=1"] = [(200, {}, page)]
    _failed(release_net.asset_names, "1.0.0")
    # A bad release answer asks for no asset page at all.
    assert len(server.seen) == (2 if release == b'{"id": 7}' else 1)


def test_asset_names_of_an_absent_release_is_refused(server) -> None:
    _failed(release_net.asset_names, "1.0.0")


def test_release_assets_writes_one_file(server, tmp_path) -> None:
    repo = release_identity.ENGINE_REPO
    server.routes[f"/{repo}/releases/download/native-v0.2.0/SHA256SUMS"] = [(200, {}, b"sums")]
    release_net.ReleaseAssets().fetch(repo, "native-v0.2.0", "SHA256SUMS", tmp_path / "s")
    assert (tmp_path / "s").read_bytes() == b"sums"
    assert server.seen[-1][1] is None
    with pytest.raises(FileNotFoundError):
        release_net.ReleaseAssets().fetch(repo, "native-v0.2.0", "absent", tmp_path / "a")
    assert not (tmp_path / "a").exists()


def test_release_assets_accepts_only_the_two_input_repositories(server, tmp_path) -> None:
    fetch = release_net.ReleaseAssets().fetch
    engine = release_identity.ENGINE_REPO
    for repo, tag, name in (
        (release_identity.CLI_REPO, "v1", "a"),
        (engine + "-fork", "v1", "a"),
        (engine, "../v1", "a"),
        (engine, "v1", "a/b"),
        (engine, "v1", ".."),
        (engine, "v1\n", "a"),
    ):
        _failed(fetch, repo, tag, name, tmp_path / "x")
    assert server.seen == []
    server.routes[f"/{release_identity.NER_MODEL_REPO}/releases/download/m-1/m.whl"] = [
        (200, {}, b"w")
    ]
    fetch(release_identity.NER_MODEL_REPO, "m-1", "m.whl", tmp_path / "m.whl")


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://example.invalid", code, "x", Message(), None)


def test_the_retry_rule_equals_the_one_of_fetch_ci_binary() -> None:
    """`packaging_tools` cannot import a script, so the two rules are held equal here."""
    import importlib.util
    import socket

    spec = importlib.util.spec_from_file_location(
        "fetch_ci_binary_rule", ROOT / "scripts" / "dev" / "fetch_ci_binary.py"
    )
    assert spec is not None and spec.loader is not None
    other = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(other)
    cases: list[Exception] = [
        *(_http_error(code) for code in (302, 400, 403, 404, 429, 500, 502, 599)),
        urllib.error.URLError(TimeoutError()),
        urllib.error.URLError(ConnectionRefusedError()),
        urllib.error.URLError(socket.gaierror(socket.EAI_AGAIN, "x")),
        urllib.error.URLError(socket.gaierror(socket.EAI_NONAME, "x")),
        urllib.error.URLError(ssl.SSLCertVerificationError()),
        urllib.error.URLError("unknown url type"),
        TimeoutError(),
        ConnectionResetError(),
        http.client.RemoteDisconnected("x"),
        http.client.IncompleteRead(b""),
        http.client.BadStatusLine("x"),
        ValueError("x"),
        OSError("x"),
    ]
    answers = [other._transient(err) for err in cases]
    assert [release_net._transient(err) for err in cases] == answers
    assert True in answers and False in answers


def test_an_empty_token_is_refused_before_any_request(server) -> None:
    _failed(_get, server, token="")
    assert not server.seen
