"""Admin API tests: auth failures, settings, uploads, deletion and stats."""

import pytest

from app import db
from app.auth import hash_key
from app.rag.vectorstore import get_collection

MASTER = {"X-Master-Key": "test-master-key"}
LEAVE_TEXT = b"Leave policy. Employees get 18 days of paid leave per year."


def upload(client, bot, headers, *files):
    return client.post(f"/api/admin/bots/{bot['id']}/documents", headers=headers, files=[("files", f) for f in files])


# ---------- creating bots (master key) ----------

@pytest.mark.parametrize("headers", [{}, {"X-Master-Key": "wrong"}])
def test_create_bot_requires_master_key(client, headers):
    response = client.post("/api/admin/bots", headers=headers, json={"name": "Acme"})
    assert response.status_code == 401


def test_create_bot_returns_keys_once_and_stores_only_hash(client):
    response = client.post("/api/admin/bots", headers=MASTER, json={"name": "Acme", "brand_color": "#112233"})
    assert response.status_code == 201
    body = response.json()
    assert body["public_key"].startswith("pk_")
    assert body["admin_key"].startswith("ak_")
    assert body["public_key"] in body["embed_snippet"]

    stored = db.get_bot(body["id"])
    assert stored["admin_key_hash"] == hash_key(body["admin_key"])
    assert body["admin_key"] not in str(stored)

    # The admin key is never returned again.
    again = client.get(f"/api/admin/bots/{body['id']}", headers={"X-Admin-Key": body["admin_key"]}).json()
    assert "admin_key" not in again and "admin_key_hash" not in again


# ---------- bot admin key ----------

@pytest.mark.parametrize("headers", [{}, {"X-Admin-Key": "ak_wrong"}])
def test_admin_routes_reject_missing_or_wrong_key(client, bot, headers):
    bot_url = f"/api/admin/bots/{bot['id']}"
    assert client.get(bot_url, headers=headers).status_code == 401
    assert client.patch(bot_url, headers=headers, json={"name": "x"}).status_code == 401
    assert client.get(f"{bot_url}/documents", headers=headers).status_code == 401
    assert client.get(f"{bot_url}/stats", headers=headers).status_code == 401
    assert client.delete(f"{bot_url}/documents/some-id", headers=headers).status_code == 401
    assert upload(client, bot, headers, ("a.md", LEAVE_TEXT)).status_code == 401


def test_admin_key_only_works_for_its_own_bot(client, bot, admin_headers):
    other_bot = client.post("/api/admin/bots", headers=MASTER, json={"name": "Other"}).json()
    assert client.get(f"/api/admin/bots/{other_bot['id']}", headers=admin_headers).status_code == 401


def test_unknown_bot_id_gives_401_not_404(client, admin_headers):
    assert client.get("/api/admin/bots/does-not-exist", headers=admin_headers).status_code == 401


# ---------- settings ----------

def test_patch_updates_only_sent_fields_and_normalizes_origins(client, bot, admin_headers):
    response = client.patch(
        f"/api/admin/bots/{bot['id']}",
        headers=admin_headers,
        json={"brand_color": "#FF0000", "allowed_origins": ["https://Client.com/", " "]},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["brand_color"] == "#FF0000"
    assert body["allowed_origins"] == ["https://client.com"]
    assert body["name"] == "Test Bot"


@pytest.mark.parametrize(
    "changes",
    [
        {"brand_color": "red"},
        {"allowed_origins": ["client.com/path"]},
        {"logo_url": "javascript:alert(1)"},
        {"name": ""},
    ],
)
def test_patch_rejects_invalid_values(client, bot, admin_headers, changes):
    assert client.patch(f"/api/admin/bots/{bot['id']}", headers=admin_headers, json=changes).status_code == 422


# ---------- uploads ----------

def test_upload_is_ingested_in_background(client, bot, admin_headers):
    response = upload(client, bot, admin_headers, ("policy.md", LEAVE_TEXT))
    assert response.status_code == 202
    assert response.json()[0]["status"] == "processing"

    documents = client.get(f"/api/admin/bots/{bot['id']}/documents", headers=admin_headers).json()
    assert [(d["filename"], d["status"], d["chunks"]) for d in documents] == [("policy.md", "ready", 1)]


def test_upload_rejects_unsupported_type(client, bot, admin_headers):
    response = upload(client, bot, admin_headers, ("notes.docx", b"data"))
    assert response.status_code == 400
    assert "Unsupported file type" in response.json()["detail"]
    assert db.list_documents(bot["id"]) == []


def test_upload_rejects_file_over_size_limit(client, bot, admin_headers):
    too_big = b"a" * (1024 * 1024 + 1)  # MAX_UPLOAD_MB=1 in tests
    response = upload(client, bot, admin_headers, ("big.txt", too_big))
    assert response.status_code == 400
    assert "larger than the 1 MB limit" in response.json()["detail"]


def test_one_bad_file_rejects_the_whole_batch(client, bot, admin_headers):
    response = upload(client, bot, admin_headers, ("ok.md", LEAVE_TEXT), ("bad.exe", b"MZ"))
    assert response.status_code == 400
    assert db.list_documents(bot["id"]) == []


def test_upload_filename_is_sanitized(client, bot, admin_headers, tmp_path):
    response = upload(client, bot, admin_headers, ("../../secret<script>.md", LEAVE_TEXT))
    assert response.status_code == 202
    document = response.json()[0]
    assert document["filename"] == "secret_script_.md"
    uploads_dir = tmp_path / "data" / "uploads" / bot["id"]
    assert [p.name for p in uploads_dir.iterdir()] == [f"{document['id']}.md"]


# ---------- deletion ----------

def test_delete_removes_document_vectors_and_file(client, bot, admin_headers, tmp_path):
    keep = upload(client, bot, admin_headers, ("keep.md", b"Opening hours are 9 to 5.")).json()[0]
    remove = upload(client, bot, admin_headers, ("remove.md", LEAVE_TEXT)).json()[0]
    collection = get_collection(bot["id"])
    assert collection.count() == 2

    response = client.delete(f"/api/admin/bots/{bot['id']}/documents/{remove['id']}", headers=admin_headers)
    assert response.status_code == 204

    remaining = collection.get(include=["metadatas"])["metadatas"]
    assert [m["document_id"] for m in remaining] == [keep["id"]]
    assert [d["id"] for d in db.list_documents(bot["id"])] == [keep["id"]]
    assert not (tmp_path / "data" / "uploads" / bot["id"] / f"{remove['id']}.md").exists()


def test_cannot_delete_another_bots_document(client, bot, admin_headers):
    other_bot = client.post("/api/admin/bots", headers=MASTER, json={"name": "Other"}).json()
    other_doc = upload(client, other_bot, {"X-Admin-Key": other_bot["admin_key"]}, ("x.md", LEAVE_TEXT)).json()[0]
    response = client.delete(f"/api/admin/bots/{bot['id']}/documents/{other_doc['id']}", headers=admin_headers)
    assert response.status_code == 404
    assert db.get_document(other_doc["id"]) is not None


# ---------- stats ----------

def test_stats_report_totals_and_unanswered_questions(client, bot, admin_headers):
    db.log_chat(bot["id"], "What is leave?", answered=True, latency_ms=10)
    db.log_chat(bot["id"], "Do you sell pizza?", answered=False, latency_ms=5)
    db.log_chat(bot["id"], "Is there parking?", answered=False, latency_ms=5)

    stats = client.get(f"/api/admin/bots/{bot['id']}/stats", headers=admin_headers).json()
    assert stats["total_chats"] == 3
    assert stats["answered_percent"] == 33.3
    assert [q["question"] for q in stats["recent_unanswered"]] == ["Is there parking?", "Do you sell pizza?"]
