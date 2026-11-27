"""人工目录保存、重扫保留、恢复及搜索/清册/文件关联的行为回归。"""
import hashlib
import json
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app import db, main, scanner
from tests.test_text_pdf import text_page, write_text_pdf


@pytest.fixture()
def manual_library(tmp_db, tmp_path):
    folder = tmp_path / "library" / "D0401【自动册名】"
    folder.mkdir(parents=True)
    write_text_pdf(folder / "F10001-D0401-ML.pdf", [text_page()])
    for name in ("F10001-D0401-01.pdf", "F10001-D0401-02.pdf",
                 "F10001-D0401-02-2025.3.9修改.pdf"):
        (folder / name).write_bytes(b"drawing")
    scanner.scan_root(str(folder.parent), log=lambda _: None)
    with TestClient(main.app, base_url="http://127.0.0.1") as client:
        yield client, folder


def detail(client):
    volume = client.get("/api/volumes").json()[0]
    return volume, client.get(f"/api/volumes/{volume['id']}/entries").json()


def payload(data):
    return {"title": "人工照明册", "revision": data["revision"], "entries": [
        {"drawing_no": "Ｆ１０００１-D0401-02", "seq": "2", "title": "12号泵照明 220V",
         "rev": "01", "page": "7", "remark": "人工核对"}]}


def test_manual_save_updates_search_versions_inventory_and_preserves_files(manual_library):
    client, folder = manual_library
    before = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in folder.iterdir()}
    volume, data = detail(client)
    response = client.post(f"/api/volumes/{volume['id']}/correction", json=payload(data))
    assert response.status_code == 200
    volume, data = detail(client)
    assert volume["parse_method"] == "manual" and volume["parse_status"] == "ok"
    assert data["entries"][0]["drawing_no"] == "F10001-D0401-02"
    assert data["entries"][0]["page"] == "7"
    hits = client.get("/api/search", params={"q": "12号泵照明"}).json()["entry_groups"]
    assert len(hits) == 1 and len(hits[0]["versions"][0]["files"]) == 2
    groups = client.get("/api/versions").json()["groups"]
    assert len(groups[0]["versions"]) == 2
    inv = client.get("/api/inventory").json()
    assert "人工照明册" in json.dumps(inv, ensure_ascii=False)
    assert "12号泵照明 220V" in json.dumps(inv, ensure_ascii=False)
    assert client.get("/api/inventory/export").content.startswith(b"PK")
    assert before == {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in folder.iterdir()}


def test_manual_survives_changed_ml_and_remove_restore(manual_library):
    client, folder = manual_library
    volume, data = detail(client)
    assert client.post(f"/api/volumes/{volume['id']}/correction", json=payload(data)).is_success
    write_text_pdf(folder / "F10001-D0401-ML.pdf", [text_page(title="AUTOMATIC CHANGED")])
    scanner.scan_root(str(folder.parent), log=lambda _: None)
    volume, data = detail(client)
    assert volume["title"] == "人工照明册" and data["entries"][0]["title"] == "12号泵照明 220V"
    client.post("/api/volumes/delete", json={"folder_path": str(folder)})
    client.post("/api/volumes/restore", json={"folder_path": str(folder)})
    scanner.scan_root(str(folder.parent), log=lambda _: None)
    volume, data = detail(client)
    assert volume["parse_method"] == "manual" and data["entries"][0]["drawing_no"] == "F10001-D0401-02"
    assert client.post(f"/api/volumes/{volume['id']}/correction/reset",
                       json={"revision": data["revision"]}).is_success
    volume, data = detail(client)
    assert volume["parse_method"] == "text" and data["entries"][0]["title"] == "AUTOMATIC CHANGED"
    with closing(db.connect()) as conn:
        assert not conn.execute("SELECT * FROM manual_corrections").fetchall()


@pytest.mark.parametrize("change", ["blank_no", "duplicate", "blank_title", "stale"])
def test_invalid_edit_keeps_original_index(manual_library, change):
    client, _ = manual_library
    volume, data = detail(client)
    body = payload(data)
    if change == "blank_no":
        body["entries"][0]["drawing_no"] = " "
    elif change == "duplicate":
        body["entries"].append({"drawing_no": "F10001-D0401-02"})
    elif change == "blank_title":
        body["title"] = " "
    else:
        body["revision"] -= 1
    response = client.post(f"/api/volumes/{volume['id']}/correction", json=body)
    assert response.status_code == (409 if change == "stale" else 400)
    assert detail(client)[1]["entries"] == data["entries"]
    with closing(db.connect()) as conn:
        assert not conn.execute("SELECT * FROM manual_corrections").fetchall()


def test_empty_manual_catalog_can_be_saved_and_repopulated(manual_library):
    client, folder = manual_library
    volume, data = detail(client)
    body = payload(data)
    body["entries"] = []
    assert client.post(f"/api/volumes/{volume['id']}/correction", json=body).is_success
    scanner.scan_root(str(folder.parent), log=lambda _: None)
    volume, data = detail(client)
    assert data["entries"] == [] and volume["parse_method"] == "manual"
    assert not any(f["matched_entry_id"] for f in data["files"])
    assert client.post(f"/api/volumes/{volume['id']}/correction", json=payload(data)).is_success


def test_failed_or_concurrent_reset_keeps_manual_catalog(manual_library, monkeypatch):
    client, folder = manual_library
    volume, data = detail(client)
    assert client.post(f"/api/volumes/{volume['id']}/correction", json=payload(data)).is_success
    volume, data = detail(client)
    endpoint = f"/api/volumes/{volume['id']}/correction/reset"
    assert client.post(endpoint, json={"revision": data["revision"] - 1}).status_code == 400
    monkeypatch.setitem(main._scan_state, "running", True)
    assert client.post(endpoint, json={"revision": data["revision"]}).status_code == 409
    monkeypatch.setitem(main._scan_state, "running", False)
    (folder / "F10001-D0401-ML.pdf").unlink()
    (folder / "F10001-D0401-ML.pdf").write_bytes(b"not a PDF")
    assert client.post(endpoint, json={"revision": data["revision"]}).status_code == 400
    assert detail(client)[1]["entries"] == data["entries"]


def test_scan_applies_edit_saved_during_parse(manual_library, monkeypatch):
    client, folder = manual_library
    volume, data = detail(client)
    cached = scanner.parse_ml_cached

    def edit_during_parse(conn, path):
        parsed = cached(conn, path)
        assert client.post(f"/api/volumes/{volume['id']}/correction", json=payload(data)).is_success
        return parsed

    monkeypatch.setattr(scanner, "parse_ml_cached", edit_during_parse)
    scanner.scan_root(str(folder.parent), log=lambda _: None)
    assert detail(client)[0]["title"] == "人工照明册"


def test_manual_drawing_number_is_never_auto_healed(manual_library):
    client, folder = manual_library
    volume, data = detail(client)
    body = payload(data)
    body["entries"][0]["drawing_no"] = "F10001-D0401-0"
    assert client.post(f"/api/volumes/{volume['id']}/correction", json=body).is_success
    scanner.scan_root(str(folder.parent), log=lambda _: None)
    assert detail(client)[1]["entries"][0]["drawing_no"] == "F10001-D0401-0"
