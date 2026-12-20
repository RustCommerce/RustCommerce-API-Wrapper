"""A catalog folder read and pushed as ``rcom catalog`` does, against a fake server.

The number, YAML and fingerprint vectors were recorded from ``rcom`` and the Rust libraries it
uses: a change in what this library computes is a change of behaviour between the two tools.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import httpx
import pytest

from rustcommerce import Client, WriteRefused, catalog
from rustcommerce.catalog import CatalogError, _push, _repo
from rustcommerce.catalog._canonical import canonical_json
from rustcommerce.catalog._gallery import Held, plan_gallery
from rustcommerce.catalog._repo import Image, read_confined
from rustcommerce.catalog._yaml import parse_document
from rustcommerce.cli import _ask, main

FIXTURE = Path(__file__).parent / "fixtures" / "catalog"
HASHES = {
    "PY-MUG": "v1:sha256:cc080e71b511963a3647f552aa29dd5222515cc9552e5db3e20731ce13055269",
    "PY-TEE": "v1:sha256:b4d07259e81d6b7416c7401f624c1a341119b65ffb1edcda02e38767eddd0b02",
}


@pytest.mark.parametrize(
    ("value", "written"),
    [
        (0.0, "0.0"),
        (-0.0, "-0.0"),
        (1.0, "1.0"),
        (19.9, "19.9"),
        (100000.0, "100000.0"),
        (1e15, "1000000000000000.0"),
        (1e16, "1e+16"),
        (1.5e16, "1.5e+16"),
        (123456789012345678.0, "1.2345678901234568e+17"),
        (0.0001, "0.0001"),
        (1e-5, "0.00001"),
        (1.5e-5, "0.000015"),
        (1e-6, "1e-6"),
        (1.234e-8, "1.234e-8"),
        (5e-324, "5e-324"),
        (-2.5e-9, "-2.5e-9"),
        (12345.678901, "12345.678901"),
    ],
)
def test_numbers_are_written_as_rcom_writes_them(value: float, written: str) -> None:
    assert canonical_json(value) == written


def test_keys_are_sorted_and_text_is_left_as_it_is() -> None:
    assert canonical_json({"b": "é x\x01\x7f", "a": [True, None]}) == (
        '{"a":[true,null],"b":"é x\\u0001\x7f"}'
    )


@pytest.mark.parametrize(
    ("written", "value"),
    [
        ("007", "007"),
        ("012", "012"),
        ("-012", "-012"),
        ("+5", 5),
        ("0x1A", 26),
        ("-0x1A", -26),
        ("0o17", 15),
        ("0b11", 3),
        ("-0", 0),
        (".5", 0.5),
        ("5.", 5.0),
        ("00.5", 0.5),
        ("1e3", 1000.0),
        ("1_000", "1_000"),
        (".inf", None),
        ("nan", "nan"),
        ("yes", "yes"),
        ("on", "on"),
        ("True", True),
        ("~", None),
        ("2020-01-01", "2020-01-01"),
        ("12:30", "12:30"),
        ('"5"', "5"),
    ],
)
def test_yaml_scalars_are_read_as_rcom_reads_them(written: str, value: object) -> None:
    read = parse_document(f"k: {written}\n")["k"]
    assert read == value
    assert type(read) is type(value)


def test_anchors_and_several_documents_are_refused() -> None:
    for text in ("a: &x 1\nb: *x\n", "a: 1\n---\nb: 2\n", ""):
        with pytest.raises(ValueError):
            parse_document(text)


def test_the_folder_is_read_with_the_fingerprints_rcom_computes() -> None:
    repository = catalog.load(FIXTURE)
    assert {p.sku: catalog.source_hash(p.document) for p in repository.products} == HASHES
    tee = next(p for p in repository.products if p.sku == "PY-TEE")
    assert tee.document["sheet_markdown"] == "A plain T-shirt.\n"
    assert tee.document["ean"] == "0012345678905"
    assert tee.document["short_description"] == "no"
    assert tee.document["variants"]["overrides"] == [
        {"match": {"py-color": "black"}, "images_mode": "append"}
    ]


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    target = tmp_path / "catalog"
    shutil.copytree(FIXTURE, target)
    (target / "products" / "tee" / "attachments").mkdir()
    (target / "products" / "tee" / "attachments" / "guide.pdf").write_bytes(b"%PDF-1.4 one")
    return target


def test_every_problem_is_listed_at_once(folder: Path) -> None:
    (folder / "secret.txt").write_text("TOP-SECRET")
    (folder / "products" / "mug" / "product.yaml").write_text(
        "sku: PY-MUG\nname: { file: ../../secret.txt }\n"
    )
    (folder / "products" / "tee" / "images" / "images.yaml").write_text(
        "images: [{ file: front.png }]\n"
    )
    (folder / "taxonomy" / "typo.yaml").write_text("brand: []\n")
    with pytest.raises(CatalogError) as refused:
        catalog.load(folder)
    text = str(refused.value)
    for expected in ("outside", "needs an alt text", "unknown key 'brand'"):
        assert expected in text
    assert "TOP-SECRET" not in text


@pytest.mark.parametrize("path", ["/etc/passwd", "a\\b", "", "../x", "C:/x"])
def test_nothing_leaves_the_product_folder(folder: Path, path: str) -> None:
    with pytest.raises(ValueError):
        read_confined(folder, path, 100)


def test_a_gallery_is_completed_and_ordered_once_and_nothing_is_removed() -> None:
    held = [Held("1", "a", {"": "A"}, False), Held("2", "b", {"": "old"}, False)]
    wanted = [Image(Path(n), n, {"": t}, False) for n, t in (("b", "new"), ("c", "C"))]
    plan = plan_gallery(held, wanted)
    assert plan.attach == [1]
    assert plan.retext == [("2", 0)]
    assert plan.order == ["2", 1, "1"]


class Server:
    """Just enough of a server to push to."""

    def __init__(self) -> None:
        self.products: dict[str, dict[str, Any]] = {}
        self.writes: list[str] = []
        self.files: set[str] = set()
        self.drifted: set[str] = set()
        self.limit_once: set[str] = set()
        self.refuse_attachments = False
        self.variants: list[dict[str, Any]] = []
        self.hidden = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        query = dict(request.url.params)
        dry = query.get("dry_run") == "true"
        if path == "/api/v1/products/hashes":
            items = [
                {
                    "sku": sku,
                    "id": p["id"],
                    "source_hash": p["hash"],
                    "drifted": sku in self.drifted,
                }
                for sku, p in self.products.items()
                if query.get("sku") in (None, sku) and not (self.hidden and "sku" in query)
            ]
            return httpx.Response(200, json={"items": items, "next_after": None})
        if method != "GET" and not dry:
            self.writes.append(f"{method} {path}")
        if path in self.limit_once:
            self.limit_once.remove(path)
            return httpx.Response(429, headers={"retry-after": "1"}, json={})
        if path == "/api/v1/taxonomy/import":
            return httpx.Response(200, json={"created": 3, "errors": []})
        if path == "/api/v1/products/import":
            rows = json.loads(request.content)
            if not dry:
                for row in rows:
                    number = len(self.products) + 1
                    product = self.products.setdefault(
                        row["sku"],
                        {"id": f"{number:032x}", "images": [], "files": []},
                    )
                    product["hash"] = row["source_hash"]
                    if row.get("on_drift") == "overwrite" or query.get("on_drift") == "overwrite":
                        self.drifted.discard(row["sku"])
            return httpx.Response(200, json={"created": len(rows), "errors": []})
        parts = path.split("/")
        for variant in self.variants:
            if variant["id"] == parts[4]:
                if path.endswith("/images/by-hash"):
                    body = json.loads(request.content)
                    return self._picture(variant, body["sha256"], body)
                return httpx.Response(204)
        sku, product = next((s, p) for s, p in self.products.items() if p["id"] == parts[4])
        if path.endswith("/export"):
            row = {"id": product["id"], "images": product["images"], "drifted": sku in self.drifted}
            return httpx.Response(
                200,
                content=json.dumps([row, *self.variants]),
                headers={"content-type": "application/yaml"},
            )
        if path.endswith("/images/by-hash"):
            body = json.loads(request.content)
            if body["sha256"] not in self.files:
                return httpx.Response(404, json={"code": "not_found"})
            return self._picture(product, body["sha256"], body)
        if path.endswith("/images"):
            content = request.content
            assert b'name="meta"' in content
            sha256 = catalog._canonical.sha256_hex(
                content.split(b"Content-Type: image/png\r\n\r\n")[1].split(b"\r\n--")[0]
            )
            self.files.add(sha256)
            meta = json.loads(content.split(b'name="meta"\r\n\r\n')[1].split(b"\r\n--")[0])
            return self._picture(product, sha256, meta)
        if path.endswith("/images/order"):
            order = json.loads(request.content)["image_ids"]
            product["images"].sort(key=lambda i: order.index(i["url"].split("/")[-1]))
            return httpx.Response(204)
        if "/attachments" in path:
            if self.refuse_attachments:
                return httpx.Response(403, json={"code": "forbidden", "detail": "no robots"})
            if method == "GET":
                return httpx.Response(200, json=product["files"])
            if method == "DELETE":
                product["files"].clear()
                return httpx.Response(204)
            product["files"].append({"document_id": "d1", "filename": "guide.pdf"})
            data = request.content.split(b"application/pdf\r\n\r\n")[1].split(b"\r\n--")[0]
            product["files"][-1]["content_sha256"] = catalog._canonical.sha256_hex(data)
            return httpx.Response(200, json={})
        return httpx.Response(200, json={})

    def _picture(self, product: dict[str, Any], sha256: str, text: Any) -> httpx.Response:
        identifier = f"img{len(product['images']) + 1}"
        product["images"].append(
            {
                "url": f"/api/files/{identifier}",
                "content_sha256": sha256,
                "alt": text["alt"],
                "decorative": text["decorative"],
            }
        )
        return httpx.Response(200, json={"image_id": identifier})


def _operation(resource: str, verb: str, *queries: str) -> dict[str, Any]:
    return {
        "x-rcom-resource": resource,
        "x-rcom-verb": verb,
        "parameters": [{"name": q, "in": "query", "schema": {"type": "string"}} for q in queries],
        "responses": {},
    }


SPEC = {
    "openapi": "3.1.0",
    "info": {"title": "t", "version": "6.0.0"},
    "paths": {
        "/api/v1/products/import": {
            "post": _operation("products", "import", "dry_run", "on_drift")
        },
        "/api/v1/products/hashes": {
            "get": _operation("products", "hashes", "sku", "limit", "after_sku")
        },
        "/api/v1/taxonomy/import": {
            "post": _operation("taxonomy", "import", "dry_run", "on_drift")
        },
    },
}


@pytest.fixture
def server() -> Server:
    return Server()


def client(server: Server, tmp_path: Path, **options: Any) -> Client:
    return Client(
        "https://shop.example",
        spec=SPEC,
        transport=httpx.MockTransport(server),
        cache_dir=tmp_path,
        **options,
    )


def test_a_push_sends_products_pictures_and_files_then_nothing(
    server: Server, folder: Path, tmp_path: Path
) -> None:
    with client(server, tmp_path) as rc:
        report = catalog.push(rc, folder)
        assert report.ok
        assert report.created == 2
        assert report.files_sent == 2  # one picture and the PDF: the variant has no row here
        sent = len(server.writes)
        again = catalog.push(rc, folder)
    assert again.unchanged == 2
    assert (again.media_added, again.files_sent) == (0, 0)
    assert server.writes[sent:] == ["POST /api/v1/taxonomy/import"]


def test_plan_and_dry_run_write_nothing_even_on_a_protected_client(
    server: Server, folder: Path, tmp_path: Path
) -> None:
    with client(server, tmp_path, protected=True) as rc:
        assert catalog.plan(rc, folder).create == ["PY-MUG", "PY-TEE"]
        assert catalog.push(rc, folder, dry_run=True).created == 2
        assert server.writes == []
        with pytest.raises(WriteRefused):
            catalog.push(rc, folder)
    assert server.writes == []
    assert not (folder / ".rcom").exists()


def test_what_was_edited_on_the_server_is_kept_unless_asked(
    server: Server, folder: Path, tmp_path: Path
) -> None:
    with client(server, tmp_path) as rc:
        catalog.push(rc, folder)
        server.drifted.add("PY-TEE")
        for keep in (None, "ask", lambda drifted: []):
            report = catalog.push(rc, folder, on_drift=keep, only=["PY-TEE"])
            assert [row["sku"] for row in report.skipped_drift] == ["PY-TEE"]
            assert report.ok and report.left_alone == 1
        report = catalog.push(rc, folder, on_drift=lambda d: [x.key for x in d], only=["PY-TEE"])
    assert not report.skipped_drift
    assert not server.drifted


def test_media_that_failed_are_sent_by_the_next_push(
    server: Server, folder: Path, tmp_path: Path
) -> None:
    server.refuse_attachments = True
    with client(server, tmp_path) as rc:
        report = catalog.push(rc, folder)
        assert not report.ok and list(report.media_failed) == ["PY-TEE"]
        server.refuse_attachments = False
        again = catalog.push(rc, folder)
    assert again.ok and again.unchanged == 2
    assert again.files_sent == 1
    owed = json.loads((folder / ".rcom" / "media-pending.json").read_text())
    assert owed == {"https://shop.example": []}


def test_an_upload_turned_away_for_the_rate_limit_is_sent_again(
    server: Server, folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    waited: list[float] = []
    monkeypatch.setattr(_push.time, "sleep", waited.append)
    server.limit_once.add("/api/v1/products/00000000000000000000000000000002/images")
    with client(server, tmp_path) as rc:
        assert catalog.push(rc, folder).ok
    assert waited == [1.0]


def test_verify_needs_no_server(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["catalog", "verify", str(folder)]) == 0
    assert "2 product(s)" in capsys.readouterr().out
    (folder / "products" / "mug" / "product.yaml").write_text("name: no sku\n")
    assert main(["catalog", "verify", str(folder)]) == 1
    assert "needs a `sku`" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("price: 10\nprice: 1\n", "written twice"),
        ('{"price": 10, "price": 1}', "written twice"),
        ("price: 12345678901234567.89\n", "exactly"),
        ('{"price": 0.1000000000000000000001}', "exactly"),
        ("price: 1e400\n", "exactly"),
        ("[" * 100_000, "deeply"),
        ("[" * 200 + "]" * 200, "deeply"),
    ],
)
def test_nothing_is_silently_dropped_or_rounded(text: str, reason: str) -> None:
    with pytest.raises(ValueError, match=reason):
        parse_document(text)


def test_a_number_that_is_kept_exactly_is_read() -> None:
    assert parse_document("a: 10.50\nb: 0.1\n") == {"a": 10.5, "b": 0.1}


def _variant_gallery(folder: Path, sizes: str, match: str) -> None:
    mug = folder / "products" / "mug"
    (mug / "images").mkdir()
    (mug / "images" / "a.png").write_bytes(b"variant")
    with (mug / "product.yaml").open("a", encoding="utf-8") as handle:
        handle.write(f"\nvariants:\n  axes:\n    size: {sizes}\n")
    (mug / "images" / "images.yaml").write_text(
        f"variants:\n  - match: {match}\n    images: [{{ file: a.png, alt: A }}]\n"
    )


def test_a_selector_value_is_never_left_out(folder: Path) -> None:
    _variant_gallery(folder, "[40, 42]", "{ size: 42 }")
    with pytest.raises(CatalogError, match="as text"):
        catalog.load(folder)


def test_a_quoted_selector_matches_a_number_axis(folder: Path) -> None:
    _variant_gallery(folder, "[40, 42]", '{ size: "42" }')
    mug = next(p for p in catalog.load(folder).products if p.sku == "PY-MUG")
    assert dict(mug.galleries[0].match) == {"size": "42"}


def test_a_variant_gallery_goes_to_the_matching_variants_only(
    server: Server, folder: Path, tmp_path: Path
) -> None:
    _variant_gallery(folder, '["40", "42"]', '{ size: "42" }')
    server.variants = [
        {
            "id": f"{size:032x}",
            "images": [],
            "variant_options": [{"option_type": "size", "value": str(size)}],
        }
        for size in (40, 42)
    ]
    with client(server, tmp_path) as rc:
        assert catalog.push(rc, folder, only=["PY-MUG"]).ok
    assert [len(v["images"]) for v in server.variants] == [0, 1]


def test_media_of_a_product_not_found_stay_owed(
    server: Server, folder: Path, tmp_path: Path
) -> None:
    server.hidden = True
    with client(server, tmp_path) as rc:
        report = catalog.push(rc, folder)
        assert list(report.media_failed) == ["PY-TEE"]
        server.hidden = False
        again = catalog.push(rc, folder)
    assert again.ok and again.files_sent == 2


@pytest.mark.parametrize("changed", ["images/front.png", "attachments/guide.pdf"])
def test_a_file_changed_since_the_check_is_not_sent(
    server: Server, folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changed: str
) -> None:
    load = _push.load

    def load_then_change(path: Path) -> Any:
        repository = load(path)
        (folder / "products" / "tee" / changed).write_bytes(b"something else")
        return repository

    monkeypatch.setattr(_push, "load", load_then_change)
    with client(server, tmp_path) as rc:
        report = catalog.push(rc, folder)
    assert "changed since" in report.media_failed["PY-TEE"]


@pytest.mark.parametrize("terminal", [True, False])
def test_the_manifest_can_ask_and_the_question_is_safe_to_print(
    server: Server,
    folder: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    terminal: bool,
) -> None:
    asked: list[str] = []
    (folder / "catalog.yaml").write_text("format: 1\non_drift: ask\n")
    with client(server, tmp_path) as rc:
        catalog.push(rc, folder)
        server.drifted.add("PY-TEE")
        monkeypatch.setattr("rustcommerce.cli.Client", lambda *a, **k: client(server, tmp_path))
        monkeypatch.setattr("rustcommerce.cli._auth", lambda url: None)
        monkeypatch.setattr("sys.stdin.isatty", lambda: terminal)
        monkeypatch.setattr("builtins.input", lambda prompt: asked.append(prompt) or "n")
        assert main(["catalog", "push", str(folder), "--only", "PY-TEE"]) == 0
        assert len(asked) == int(terminal)
        assert main(["catalog", "plan", str(folder)]) == 0
    assert "PY-TEE: edited on the server" in capsys.readouterr().out


def test_the_question_drops_control_characters(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    assert _ask([catalog.Drift("brand\x1b", "a\x1b[2J")]) == ["a\x1b[2J"]
    assert "\x1b" not in capsys.readouterr().out


def test_a_folder_that_is_no_catalog_is_refused(tmp_path: Path) -> None:
    with pytest.raises(CatalogError, match="not a catalog"):
        catalog.load(tmp_path)


def test_an_unknown_on_drift_is_refused(folder: Path) -> None:
    (folder / "catalog.yaml").write_text("on_drift: force\n")
    with pytest.raises(CatalogError, match="on_drift"):
        catalog.load(folder)


@pytest.mark.parametrize("name", ["products", "taxonomy"])
def test_a_linked_folder_is_refused(
    folder: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    # Making a real link needs a privilege on Windows.
    real = _repo._is_link
    monkeypatch.setattr(_repo, "_is_link", lambda path: path.name == name or real(path))
    with pytest.raises(CatalogError, match="link is not followed"):
        catalog.load(folder)
