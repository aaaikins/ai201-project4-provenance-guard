import pytest

import signals
from app import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    # Avoid real network calls in automated tests.
    monkeypatch.setattr(signals, "llm_signal", lambda text, client_factory=None: (0.9, {"reasoning": "stubbed"}))
    db_path = str(tmp_path / "test.db")
    app = create_app(db_path=db_path)
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def test_submission_requires_content(client):
    resp = client.post("/submissions", json={})
    assert resp.status_code == 400


def test_submission_golden_path(client):
    resp = client.post("/submissions", json={"content": "This is a short piece of writing to analyze."})
    assert resp.status_code == 201
    body = resp.get_json()
    assert body["id"] == 1
    assert body["status"] == "published"
    assert "verdict" in body
    assert "confidence" in body
    assert "label" in body
    assert set(body["signals"].keys()) == {"llm", "stylometric", "marker"}


def test_get_submission(client):
    created = client.post("/submissions", json={"content": "Some text here for testing."}).get_json()
    resp = client.get(f"/submissions/{created['id']}")
    assert resp.status_code == 200
    assert resp.get_json()["id"] == created["id"]


def test_get_submission_404(client):
    resp = client.get("/submissions/9999")
    assert resp.status_code == 404


def test_appeal_flow_updates_status_and_logs(client):
    created = client.post("/submissions", json={"content": "Some text here for testing."}).get_json()
    assert created["status"] == "published"

    appeal_resp = client.post(
        f"/submissions/{created['id']}/appeal",
        json={"reasoning": "I wrote this myself, the tool is wrong."},
    )
    assert appeal_resp.status_code == 201
    appeal_body = appeal_resp.get_json()
    assert appeal_body["status"] == "under_review"

    updated = client.get(f"/submissions/{created['id']}").get_json()
    assert updated["status"] == "under_review"

    log_entries = client.get("/log").get_json()
    event_types = [e["event_type"] for e in log_entries if e["submission_id"] == created["id"]]
    assert "submission" in event_types
    assert "appeal" in event_types


def test_appeal_queue_shows_original_context(client):
    created = client.post("/submissions", json={"content": "Some text here for testing."}).get_json()
    client.post(
        f"/submissions/{created['id']}/appeal",
        json={"reasoning": "I wrote this myself, the tool is wrong."},
    )
    queue = client.get("/appeals").get_json()
    assert len(queue) == 1
    entry = queue[0]
    assert entry["submission_id"] == created["id"]
    assert entry["original_verdict"] == created["verdict"]
    assert entry["reasoning"] == "I wrote this myself, the tool is wrong."
    assert entry["status"] == "under_review"


def test_appeal_requires_reasoning(client):
    created = client.post("/submissions", json={"content": "Some text here for testing."}).get_json()
    resp = client.post(f"/submissions/{created['id']}/appeal", json={})
    assert resp.status_code == 400


def test_appeal_on_missing_submission_404(client):
    resp = client.post("/submissions/9999/appeal", json={"reasoning": "not mine"})
    assert resp.status_code == 404


def test_log_has_entries_after_multiple_submissions(client):
    for i in range(3):
        client.post("/submissions", json={"content": f"Sample writing number {i} for the log test."})
    log_entries = client.get("/log").get_json()
    assert len(log_entries) >= 3


def test_rate_limit_blocks_excessive_submissions(client):
    responses = [
        client.post("/submissions", json={"content": f"Rate limit probe {i} with enough words to pass validation."})
        for i in range(15)
    ]
    statuses = [r.status_code for r in responses]
    assert 429 in statuses
