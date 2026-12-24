"""Behaviour of the clients against the real API description and a fake transport."""

from __future__ import annotations

import asyncio
import base64
import json
import socket
import ssl
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ec import SECP256R1, generate_private_key
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import (
    BestAvailableEncryption,
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)

from rustcommerce import (
    AsyncClient,
    Client,
    Conflict,
    MemoryStore,
    RobotAuth,
    SessionAuth,
    SpecError,
    TransportError,
    UnknownOperation,
    UsageError,
    ValidationError,
    WriteRefused,
    _engine,
    generate_key,
)
from rustcommerce._core import describe
from rustcommerce._spec import Catalog, Document
from rustcommerce.auth.base import b64url, b64url_decode
from rustcommerce.auth.session import device_login
from rustcommerce.stubs import render

URL = "https://shop.example"
SPEC = Path(__file__).parent / "fixtures" / "openapi.json"
ID = "0190b0a0-1111-7222-8333-944455556666"

Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_engine, "retry_delay", lambda attempt, retry_after: 0)


@pytest.fixture(scope="session")
def catalog() -> Catalog:
    return Catalog(Document.parse(SPEC.read_bytes()))


def client(handler: Handler, tmp_path: Path, **options: Any) -> Client:
    options.setdefault("spec", SPEC)
    return Client(URL, transport=httpx.MockTransport(handler), cache_dir=tmp_path, **options)


def recording(*answers: httpx.Response) -> tuple[list[httpx.Request], Handler]:
    seen: list[httpx.Request] = []
    queue = list(answers)

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return queue.pop(0) if len(queue) > 1 else queue[0]

    return seen, handle


# -- the description ----------------------------------------------------------


def test_every_operation_is_reachable_by_a_unique_name(catalog: Catalog) -> None:
    names = [o.name for o in catalog.operations]
    assert len(names) == len(set(names))
    assert len(names) > 400
    for operation in catalog.operations:
        parts = tuple(operation.name.split("."))
        assert catalog.operation(parts) is operation
        assert catalog.node(parts) is None, "a verb never hides a resource"
        describe(operation)


def test_the_server_names_every_route_once(recwarn: pytest.WarningsRecorder) -> None:
    Catalog(Document.parse(SPEC.read_bytes()))
    assert not recwarn.list


def test_a_name_claimed_twice_is_not_exposed() -> None:
    operation = {"x-rcom-resource": "things", "x-rcom-verb": "delete", "responses": {}}
    document = {
        "openapi": "3.1.0",
        "paths": {
            "/api/v1/things": {"delete": operation},
            "/api/v1/other/things": {"delete": operation},
        },
    }
    with pytest.warns(UserWarning, match=r"things\.delete"):
        assert Catalog(Document(document)).operations == []


def test_stubs_are_valid_python(catalog: Catalog) -> None:
    compile(render(catalog), "rustcommerce_api.pyi", "exec")


@pytest.mark.parametrize(
    "document",
    [
        {"openapi": "2.0", "paths": {}},
        {"openapi": "3.1.0", "paths": {"/elsewhere": {}}},
        {"openapi": "3.1.0", "paths": {"/api/v1/../x": {}}},
    ],
)
def test_a_hostile_description_is_refused(document: dict[str, Any]) -> None:
    with pytest.raises(SpecError):
        Document(document)


# -- calls --------------------------------------------------------------------


def test_a_list_follows_pages_until_the_total(tmp_path: Path) -> None:
    seen, handle = recording(
        httpx.Response(200, json=[{"sku": "a"}], headers={"x-total-count": "2"}),
        httpx.Response(200, json=[{"sku": "b"}], headers={"x-total-count": "2"}),
    )
    with client(handle, tmp_path) as rc:
        assert [p.sku for p in rc.products.list()] == ["a", "b"]
    assert [r.url.params["page"] for r in seen] == ["1", "2"]


def test_a_name_is_looked_up(tmp_path: Path) -> None:
    seen, handle = recording(
        httpx.Response(200, json={"id": ID}),
        httpx.Response(200, json={"id": ID, "price": 1.10}, headers={"etag": '"3"'}),
    )
    with client(handle, tmp_path) as rc:
        product = rc.products.get("SKU-42")
    assert seen[0].url.params["sku"] == "SKU-42"
    assert seen[1].url.path == f"/api/v1/products/{ID}"
    assert product.price == Decimal("1.1") and product.etag == '"3"'


@pytest.mark.parametrize("value", ["..", "a/b", "", "x\ny"])
def test_a_value_cannot_move_the_path(value: str, tmp_path: Path) -> None:
    seen, handle = recording(httpx.Response(200, json={}))
    with client(handle, tmp_path) as rc, pytest.raises(UsageError):
        rc.orders.cancel(value)
    # A name that is not an id may be looked up, but nothing is ever changed.
    assert all(r.method == "GET" for r in seen)


def test_retries_keep_the_idempotency_key(tmp_path: Path) -> None:
    seen, handle = recording(httpx.Response(503), httpx.Response(201, json={"id": ID}))
    with client(handle, tmp_path) as rc:
        rc.request("POST", "/api/v1/products", json_body={"sku": "x"})
    assert len(seen) == 2
    assert seen[0].headers["idempotency-key"] == seen[1].headers["idempotency-key"]


def test_a_put_is_not_repeated_after_a_503(tmp_path: Path) -> None:
    seen, handle = recording(httpx.Response(503))
    with client(handle, tmp_path) as rc, pytest.raises(Exception, match="503"):
        rc.request("PUT", "/api/v1/markets/fr", json_body={})
    assert len(seen) == 1


def test_if_match_is_required_where_the_server_checks_it(tmp_path: Path) -> None:
    seen, handle = recording(httpx.Response(200, json={}))
    with client(handle, tmp_path) as rc:
        rc.products.update(ID, if_match=3, name="x")
        with pytest.raises(TypeError, match="if_match"):
            rc.products.update(ID, name="x")
        assert len(seen) == 1
    assert seen[0].headers["if-match"] == "3"
    assert b"if_match" not in seen[0].content


def test_money_goes_back_as_the_exact_number(tmp_path: Path) -> None:
    seen, handle = recording(httpx.Response(201, json={}))
    with client(handle, tmp_path) as rc:
        rc.products.create(name="x", net_prices={"default": Decimal("12345678901234.5600")})
    assert b'"default": 12345678901234.5600' in seen[0].content


def test_strict_certificate_checks_can_be_relaxed_and_nothing_else() -> None:
    from rustcommerce.client import _verify

    relaxed, normal = _verify(None, strict=False), _verify(None)
    assert not relaxed.verify_flags & ssl.VERIFY_X509_STRICT
    assert normal.verify_flags == ssl.create_default_context().verify_flags
    assert relaxed.verify_mode == ssl.CERT_REQUIRED and relaxed.check_hostname


def _strict_failure() -> ssl.SSLCertVerificationError:
    failure = ssl.SSLCertVerificationError(1, "x")
    failure.verify_message = "Path length given without key usage keyCertSign"
    return failure


@pytest.mark.parametrize(
    ("cause", "said"),
    [
        (ssl.SSLCertVerificationError(1, "x"), "certificate is not accepted"),
        (_strict_failure(), "keyCertSign key usage"),
        (socket.gaierror(11001, "no such host"), "cannot be resolved"),
        (ConnectionRefusedError(), "refused the connection"),
        (TimeoutError(), "did not answer in time"),
    ],
)
def test_a_network_failure_says_why(tmp_path: Path, cause: OSError, said: str) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("failed") from cause

    with client(handle, tmp_path) as rc, pytest.raises(TransportError, match=said) as caught:
        rc.request("GET", "/api/v1/products")
    assert URL not in str(caught.value), "the address is not repeated"


def test_a_problem_document_becomes_an_exception(tmp_path: Path) -> None:
    problem = {"type": "urn:rustcommerce:error:version_conflict", "title": "Conflict"}
    _, handle = recording(httpx.Response(412, json=problem))
    with client(handle, tmp_path) as rc, pytest.raises(Conflict) as caught:
        rc.products.list()
    assert caught.value.code == "version_conflict"
    _, handle = recording(httpx.Response(422, json={"title": "Invalid"}))
    with client(handle, tmp_path) as rc, pytest.raises(ValidationError):
        rc.products.list()


def test_a_misspelt_argument_is_refused_before_sending(tmp_path: Path) -> None:
    seen, handle = recording(httpx.Response(200, json=[]))
    with client(handle, tmp_path) as rc:
        with pytest.raises(TypeError, match="serach"):
            rc.products.list(serach="x")
        with pytest.raises(UnknownOperation, match="offers"):
            rc.products.explode()
    assert seen == []


def test_a_protected_client_only_reads(tmp_path: Path) -> None:
    seen, handle = recording(httpx.Response(204))
    with client(handle, tmp_path, protected=True) as rc:
        with pytest.raises(WriteRefused):
            rc.products.delete(ID)
        assert seen == []
        with rc.allow_writes():
            rc.products.delete(ID)
    assert [r.method for r in seen] == ["DELETE"]


def test_an_upload_is_multipart_without_a_key(tmp_path: Path) -> None:
    image = tmp_path / "a.png"
    image.write_bytes(b"png")
    seen, handle = recording(httpx.Response(201, json={}))
    with client(handle, tmp_path) as rc:
        rc.products.images.create(ID, image=image)
    request = seen[0]
    assert request.headers["content-type"].startswith("multipart/form-data")
    assert b'name="image"; filename="a.png"' in request.read()
    assert "idempotency-key" not in request.headers


def test_a_download_cannot_leave_its_directory(tmp_path: Path) -> None:
    headers = {
        "content-type": "application/pdf",
        "content-disposition": 'attachment; filename="../../evil.pdf"',
    }
    _, handle = recording(httpx.Response(200, content=b"%PDF", headers=headers))
    with client(handle, tmp_path) as rc:
        download = rc.request("GET", "/api/v1/anything")
    saved = download.save(tmp_path)
    assert saved.parent == tmp_path and saved.read_bytes() == b"%PDF"
    with pytest.raises(UsageError):
        download.save(tmp_path)


@pytest.mark.parametrize("url", ["http://shop.example", "https://u:p@shop.example", "ftp://x"])
def test_unsafe_addresses_are_refused(url: str) -> None:
    with pytest.raises(UsageError):
        Client(url)


def test_the_description_is_cached_and_revalidated(tmp_path: Path) -> None:
    seen, handle = recording(
        httpx.Response(200, content=SPEC.read_bytes(), headers={"etag": '"v1"'}),
        httpx.Response(304),
    )
    for _ in range(2):
        with client(handle, tmp_path, spec=None) as rc:
            assert "products" in dir(rc)
    assert len(seen) == 1, "a fresh copy needs no request"
    with client(handle, tmp_path, spec=None) as rc:
        rc.refresh_spec()
    assert seen[-1].headers["if-none-match"] == '"v1"'


# -- credentials --------------------------------------------------------------


def verify_jwt(token: str, public: str) -> tuple[dict[str, Any], dict[str, Any]]:
    header, claims, signature = token.split(".")
    Ed25519PublicKey.from_public_bytes(b64url_decode(public)).verify(
        b64url_decode(signature), f"{header}.{claims}".encode()
    )
    return json.loads(b64url_decode(header)), json.loads(b64url_decode(claims))


def private_bytes(key: Any, encoding: Encoding, password: bytes | None = None) -> bytes:
    protection = BestAvailableEncryption(password) if password else NoEncryption()
    data: bytes = key.private_bytes(encoding, PrivateFormat.PKCS8, protection)
    return data


def wrapped(text: str) -> str:
    return "\n".join(text[i : i + 20] for i in range(0, len(text), 20)) + "\n"


@pytest.mark.parametrize(
    "written",
    [
        lambda key: private_bytes(key, Encoding.PEM).decode(),
        lambda key: base64.b64encode(private_bytes(key, Encoding.DER)).decode(),
        lambda key: wrapped(base64.b64encode(private_bytes(key, Encoding.DER)).decode()),
        lambda key: b64url(private_bytes(key, Encoding.DER)),
        lambda key: b64url(key.private_bytes_raw()) + "\n",
    ],
    ids=["pem", "der", "der-wrapped", "der-url", "seed"],
)
def test_a_robot_key_is_read_in_each_form(
    written: Callable[[Ed25519PrivateKey], str], tmp_path: Path
) -> None:
    key = Ed25519PrivateKey.generate()
    public = b64url(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
    text = written(key)
    key_file = tmp_path / "robot.key"
    key_file.write_text(text, encoding="ascii")
    env = {"RUSTCOMMERCE_ROBOT_ID": "r", "RUSTCOMMERCE_ROBOT_KID": "k"}
    for auth in (
        RobotAuth("r", "k", text),
        RobotAuth.from_env(env | {"RUSTCOMMERCE_ROBOT_KEY": text}),
        RobotAuth.from_env(env | {"RUSTCOMMERCE_ROBOT_KEY_FILE": str(key_file)}),
    ):
        verify_jwt(auth._jwt({}, {}), public)


@pytest.mark.parametrize(
    "written",
    [
        lambda: base64.b64encode(
            private_bytes(generate_private_key(SECP256R1()), Encoding.DER)
        ).decode(),
        lambda: base64.b64encode(
            private_bytes(Ed25519PrivateKey.generate(), Encoding.DER, b"secret")
        ).decode(),
        lambda: base64.b64encode(
            private_bytes(Ed25519PrivateKey.generate(), Encoding.DER)[:-1]
        ).decode(),
        lambda: private_bytes(generate_private_key(SECP256R1()), Encoding.PEM).decode(),
        lambda: generate_key()[0] + "\N{LATIN SMALL LETTER E WITH ACUTE}",
    ],
    ids=["other-algorithm", "encrypted", "truncated", "other-pem", "not-ascii"],
)
def test_a_refused_robot_key_is_not_repeated(written: Callable[[], str]) -> None:
    text = written()
    with pytest.raises(UsageError) as refused:
        RobotAuth("r", "k", text)
    assert str(refused.value) == "the robot key is not an Ed25519 private key"
    assert refused.value.__context__ is None, "a traceback must not show the cause"


def test_a_binary_robot_key_file_is_not_repeated(tmp_path: Path) -> None:
    key_file = tmp_path / "robot.der"
    key_file.write_bytes(private_bytes(Ed25519PrivateKey.generate(), Encoding.DER) + b"\xff")
    env = {"RUSTCOMMERCE_ROBOT_KEY_FILE": str(key_file)}
    with pytest.raises(UsageError) as refused:
        RobotAuth.from_env(env)
    assert str(refused.value) == "the robot key file is not a text file"


def test_a_key_given_as_the_key_file_is_not_repeated() -> None:
    seed, _ = generate_key()
    with pytest.raises(UsageError) as refused:
        RobotAuth.from_env({"RUSTCOMMERCE_ROBOT_KEY_FILE": seed})
    assert str(refused.value).startswith("cannot read the robot key file: ")
    assert seed not in str(refused.value)


def test_a_robot_signs_each_attempt_and_renews_once(tmp_path: Path) -> None:
    seed, public = generate_key()
    seen: list[httpx.Request] = []
    tokens = iter(["first", "second"])

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/robot/token"):
            body = {"access_token": next(tokens), "token_type": "DPoP", "expires_in": 300}
            return httpx.Response(200, json=body)
        if request.headers["authorization"] == "DPoP first":
            return httpx.Response(401)
        return httpx.Response(200, json={"scopes": []})

    auth = RobotAuth("robot-1", "k1", seed)
    assert seed not in repr(auth)
    with client(handle, tmp_path, auth=auth) as rc:
        rc.request("GET", "/api/v1/robot/me", params={"a": "b"})

    assert [r.url.path.rsplit("/", 1)[-1] for r in seen] == ["token", "me", "token", "me"]
    form = dict(httpx.QueryParams(seen[0].read().decode()))
    header, claims = verify_jwt(form["client_assertion"], public)
    assert header["kid"] == "k1"
    assert claims["aud"] == f"{URL}/api/v1/auth/robot/token"
    assert claims["exp"] - claims["iat"] <= 60
    _, first = verify_jwt(seen[1].headers["dpop"], public)
    _, second = verify_jwt(seen[3].headers["dpop"], public)
    assert first["htu"] == f"{URL}/api/v1/robot/me", "no query in htu"
    assert first["jti"] != second["jti"]
    assert "ath" in first


def test_the_refresh_token_rotates(tmp_path: Path) -> None:
    store = MemoryStore("r1")
    seen, handle = recording(
        httpx.Response(200, json={"access_token": "a", "refresh_token": "r2"}),
        httpx.Response(200, json={}),
    )
    with client(handle, tmp_path, auth=SessionAuth(store)) as rc:
        rc.request("GET", "/api/v1/me")
        rc.request("GET", "/api/v1/me")
        assert seen[0].headers["x-client"].startswith("rustcommerce-python/")
    assert store.load() == "r2"
    assert [r.url.path for r in seen].count("/api/v1/auth/refresh") == 1


def test_device_login_waits_for_the_approval(tmp_path: Path) -> None:
    code = {
        "device_code": "secret",
        "user_code": "ABCD-EFGH",
        "verification_uri": f"{URL}/device",
        "expires_in": 600,
        "interval": 1,
    }
    _, handle = recording(
        httpx.Response(200, json=code),
        httpx.Response(400, json={"error": "authorization_pending"}),
        httpx.Response(200, json={"access_token": "a", "refresh_token": "r"}),
    )
    store, shown = MemoryStore(), []
    with client(handle, tmp_path) as rc:
        original = rc._run

        def no_sleep(flow: Any) -> Any:
            import time

            real, time.sleep = time.sleep, lambda seconds: None
            try:
                return original(flow)
            finally:
                time.sleep = real

        no_sleep(device_login(store, shown.append))
    assert store.load() == "r"
    assert shown[0].user_code == "ABCD-EFGH" and "secret" not in repr(shown[0])


def test_whoami_asks_the_route_of_the_account(tmp_path: Path) -> None:
    seed, _ = generate_key()
    seen: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        body = {"access_token": "t", "refresh_token": "r", "token_type": "DPoP", "expires_in": 300}
        return httpx.Response(200, json=body)

    with client(handle, tmp_path, auth=RobotAuth("r", "k", seed)) as rc:
        rc.whoami()
    assert seen[-1] == "/api/v1/robot/me"
    with client(handle, tmp_path, auth=SessionAuth(MemoryStore("r"))) as rc:
        rc.whoami()
    assert seen[-1] == "/api/v1/me"

    async def run() -> None:
        async with AsyncClient(
            URL,
            auth=RobotAuth("r", "k", seed),
            spec=SPEC,
            transport=httpx.MockTransport(handle),
            cache_dir=tmp_path,
        ) as rc:
            await rc.whoami()

    asyncio.run(run())
    assert seen[-1] == "/api/v1/robot/me"


# -- asynchronous -------------------------------------------------------------


def test_the_async_client_has_the_same_surface(tmp_path: Path) -> None:
    seed, _ = generate_key()
    seen: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path.endswith("/robot/token"):
            body = {"access_token": "t", "token_type": "DPoP", "expires_in": 300}
            return httpx.Response(200, json=body)
        if request.url.path == "/api/v1/products":
            return httpx.Response(200, json=[{"sku": "a"}], headers={"x-total-count": "1"})
        return httpx.Response(200, json={"id": ID})

    async def run() -> None:
        async with AsyncClient(
            URL,
            auth=RobotAuth("r", "k", seed),
            spec=SPEC,
            transport=httpx.MockTransport(handle),
            cache_dir=tmp_path,
        ) as rc:
            assert [p.sku async for p in rc.products.list()] == ["a"]
            one, two = await asyncio.gather(rc.products.get(ID), rc.products.get(ID))
            assert one.id == two.id == ID

    asyncio.run(run())
    assert seen.count("/api/v1/auth/robot/token") == 1, "concurrent calls share one token"
