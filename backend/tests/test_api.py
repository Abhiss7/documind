import json

DOC = b"""Refund policy. Customers can request a full refund within 30 days of purchase.
After 30 days, refunds are issued as store credit only.

Shipping. Orders above 500 rupees ship free. Standard delivery takes 3 to 5 business days.
"""


def _parse_sse(body: str) -> list[tuple[str, object]]:
    events = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


def _upload(client, headers, name="policy.txt", data=DOC):
    return client.post("/api/documents", headers=headers, files={"file": (name, data)})


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok"}


def test_register_login_and_me(client):
    creds = {"email": "Carol@Example.com", "password": "password123"}
    assert client.post("/api/auth/register", json=creds).status_code == 201
    assert client.post("/api/auth/register", json=creds).status_code == 409

    bad = client.post("/api/auth/login", json={**creds, "password": "wrong-pass"})
    assert bad.status_code == 401

    token = client.post("/api/auth/login", json=creds).json()["access_token"]
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.json()["email"] == "carol@example.com"


def test_protected_routes_need_token(client):
    assert client.get("/api/documents").status_code == 401
    bad = {"Authorization": "Bearer not-a-token"}
    assert client.get("/api/documents", headers=bad).status_code == 401


def test_upload_is_ingested(client, auth_headers):
    r = _upload(client, auth_headers)
    assert r.status_code == 202
    assert r.json()["status"] == "processing"

    doc = client.get(f"/api/documents/{r.json()['id']}", headers=auth_headers).json()
    assert doc["status"] == "ready"
    assert doc["chunk_count"] >= 1


def test_upload_validation(client, auth_headers):
    assert _upload(client, auth_headers, name="x.exe").status_code == 415
    assert _upload(client, auth_headers, data=b"").status_code == 400


def test_documents_are_private(client, auth_headers, other_headers):
    doc_id = _upload(client, auth_headers).json()["id"]
    assert client.get(f"/api/documents/{doc_id}", headers=other_headers).status_code == 404
    assert client.get("/api/documents", headers=other_headers).json() == []
    assert client.delete(f"/api/documents/{doc_id}", headers=other_headers).status_code == 404
    assert client.delete(f"/api/documents/{doc_id}", headers=auth_headers).status_code == 204


def test_chat_streams_answer_with_citations(client, auth_headers):
    _upload(client, auth_headers)
    _upload(client, auth_headers, name="other.txt", data=b"Unrelated text about mushrooms.")
    conv = client.post("/api/conversations", headers=auth_headers, json={}).json()

    r = client.post(
        f"/api/conversations/{conv['id']}/messages",
        headers=auth_headers,
        json={"content": "How many days do I have to get a refund?"},
    )
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")

    events = _parse_sse(r.text)
    kinds = [e[0] for e in events]
    assert kinds[0] == "sources" and kinds[-1] == "done" and "token" in kinds

    sources = events[0][1]
    assert sources[0]["filename"] == "policy.txt"
    assert sources[0]["page"] == 1

    messages = client.get(
        f"/api/conversations/{conv['id']}/messages", headers=auth_headers
    ).json()
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[1]["citations"][0]["filename"] == "policy.txt"

    convs = client.get("/api/conversations", headers=auth_headers).json()
    assert convs[0]["title"].startswith("How many days")


def test_retrieval_never_crosses_users(client, auth_headers, other_headers):
    _upload(client, auth_headers)
    conv = client.post("/api/conversations", headers=other_headers, json={}).json()
    r = client.post(
        f"/api/conversations/{conv['id']}/messages",
        headers=other_headers,
        json={"content": "refund policy"},
    )
    assert _parse_sse(r.text)[0] == ("sources", [])


def test_document_filter(client, auth_headers):
    _upload(client, auth_headers)
    other_id = _upload(client, auth_headers, name="b.txt", data=b"Refund rules for bikes.").json()[
        "id"
    ]
    conv = client.post("/api/conversations", headers=auth_headers, json={}).json()
    r = client.post(
        f"/api/conversations/{conv['id']}/messages",
        headers=auth_headers,
        json={"content": "refund", "document_ids": [other_id]},
    )
    sources = _parse_sse(r.text)[0][1]
    assert sources and {s["document_id"] for s in sources} == {other_id}
