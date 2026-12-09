"""Kiểm tra search API trên dữ liệu nhỏ: 1–N, N–1, trace, danh tính có audit, M–N."""

from __future__ import annotations

import time
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from screening_matching.api.app import DB_HEADER, TOTAL_HEADER, create_app
from screening_matching.api.redact import redact
from screening_matching.config.paths import find_repo_root
from screening_matching.gen.oracle_cli import load_oracle
from screening_matching.gen.pipeline import GenerationPlan
from screening_matching.matching.env import load_env
from screening_matching.matching.features import load_open_jds
from screening_matching.matching.funnel import run_funnel
from screening_matching.storage.connection import connect
from tests.gen_helpers import run_generation


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    """API trên một DB nhỏ đã chạy phễu."""
    root = tmp_path_factory.mktemp("api")
    conn, _, _ = run_generation(root, GenerationPlan(80, 0, 1, 80))
    repo = find_repo_root()
    load_oracle(conn, repo.configs)
    env = load_env(repo)
    env.indexer().rebuild(conn)
    run_funnel(conn, env, load_open_jds(conn), include_archive=True)
    conn.close()
    with TestClient(create_app(root / "mock.sqlite")) as test_client:
        yield test_client


def _first_jd(client: TestClient) -> str:
    """Một JD có ứng viên."""
    for index in range(1, 10):
        jd_id = f"jd-{index:04d}"
        if client.get(f"/jds/{jd_id}/candidates", params={"k": 1}).json().get("items"):
            return jd_id
    pytest.fail("không JD nào có ứng viên")


def test_candidates_are_sorted_and_compact(client: TestClient) -> None:
    """1–N trả điểm giảm dần, không có evidence nếu không yêu cầu, có header thời gian."""
    jd_id = _first_jd(client)
    response = client.get(f"/jds/{jd_id}/candidates", params={"k": 5})
    items = response.json()["items"]
    assert [i["score"] for i in items] == sorted((i["score"] for i in items), reverse=True)
    assert "evidence" not in items[0]["components"]
    assert float(response.headers[DB_HEADER]) <= float(response.headers[TOTAL_HEADER])
    detailed = client.get(f"/jds/{jd_id}/candidates", params={"k": 1, "detail": 1}).json()
    assert "evidence" in detailed["items"][0]["components"]
    assert "full_name" not in response.text


def test_unknown_jd_is_404(client: TestClient) -> None:
    """JD không tồn tại trả 404."""
    assert client.get("/jds/jd-9999/candidates").status_code == 404


def test_jobs_and_trace(client: TestClient) -> None:
    """N–1 trả JD theo điểm; trace có IR nhưng không có danh tính."""
    jobs = client.get("/cvs/cv-s-0000001/jobs", params={"k": 3}).json()
    assert len(jobs["items"]) == 3
    trace = client.get("/cvs/cv-s-0000001/trace").json()
    assert trace["ir"]["ir"]["skills"]
    assert trace["ground_truth"] is None
    assert "identity" not in trace["ir"]["ir"]


def test_identity_reveal_is_audited(client: TestClient) -> None:
    """Mỗi lần mở danh tính ghi một dòng audit_log với người xem."""
    response = client.get("/cvs/cv-s-0000001/identity", headers={"X-Actor": "tester"})
    assert response.json()["identity"]["full_name"]
    jd_id = _first_jd(client)
    client.get(f"/jds/{jd_id}/candidates/identity", params={"k": 2}, headers={"X-Actor": "tester"})
    db = client.app.state.api.db.path  # type: ignore[attr-defined]  # Starlette app có state động
    conn = connect(db, read_only=True)
    rows = conn.execute("SELECT actor, action, object_ref FROM audit_log").fetchall()
    conn.close()
    assert len(rows) == 3
    assert all(row[0] == "tester" for row in rows)


def test_assignment_job_completes(client: TestClient) -> None:
    """POST /assignments trả batch_id; GET nhận kết quả khi xong."""
    job = client.post("/assignments", json={"solver": "min_cost_flow"}).json()
    result: dict[str, object] = {}
    for _ in range(100):
        result = client.get(f"/assignments/{job['batch_id']}").json()
        if result["status"] != "running":
            break
        time.sleep(0.05)
    assert result["status"] == "done"
    assert result["pairs"]
    assert client.post("/assignments", json={"solver": "nope"}).status_code == 400


def test_assignment_minimum_uses_cp_sat(client: TestClient) -> None:
    """Có ``min_per_jd`` thì mặc định giải bằng CP-SAT; ép solver khác thì 400."""
    body = {"min_per_jd": 1, "min_score": 0.0}
    assert client.post("/assignments", json={**body, "solver": "lsa"}).status_code == 400
    job = client.post("/assignments", json=body).json()
    result: dict[str, object] = {}
    for _ in range(400):
        result = client.get(f"/assignments/{job['batch_id']}").json()
        if result["status"] != "running":
            break
        time.sleep(0.05)
    assert result["status"] == "done"
    assert result["solver"] == "cp_sat"


def test_redact_hides_identity_values() -> None:
    """Tên, email, số điện thoại (khác cách viết) và năm sinh nguyên từ đều bị che."""
    text = "Nguyễn Văn A | Email: a@example.com | ĐT: 0901 234 567 | Năm sinh 1990, làm từ 2019"
    values = ["Nguyễn Văn A", "a@example.com", "0901234567", "1990"]
    out = redact(text, values)
    assert "Nguyễn" not in out
    assert "example" not in out
    assert "234" not in out
    assert "1990" not in out
    assert "2019" in out
