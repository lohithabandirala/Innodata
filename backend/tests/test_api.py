import csv
import io
import json
import time
import zipfile

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _wait(c, url, key="status", done=("completed", "failed"), timeout=300):
    t0 = time.time()
    while time.time() - t0 < timeout:
        d = c.get(url).json()
        if d[key] in done:
            return d
        time.sleep(0.5)
    raise TimeoutError(url)


@pytest.fixture(scope="module")
def dataset(client):
    r = client.post("/api/datasets/generate", json={"name": "api-test", "image_count": 14, "questions_per_image": 4,
                                                    "counterfactual_pairs": 1, "robustness_boards": 1, "seed": 31})
    assert r.status_code == 202
    d = _wait(client, f"/api/datasets/{r.json()['id']}")
    assert d["status"] == "completed", d["message"]
    return d


@pytest.fixture(scope="module")
def run(client, dataset):
    r = client.post("/api/evaluations/run", json={"dataset_id": dataset["id"], "model_ids": ["mock:random-baseline", "mock:constant-baseline"]})
    assert r.status_code == 202
    return _wait(client, f"/api/evaluations/{r.json()['id']}/progress")


def test_dataset_generated_with_specs(client, dataset):
    assert dataset["stats"]["images"] == 14
    samples = client.get(f"/api/datasets/{dataset['id']}/samples", params={"limit": 100}).json()["items"]
    assert len(samples) == 14
    for s in samples[:4]:
        full = client.get(f"/api/samples/{s['id']}").json()
        assert full["scene_spec"]["board_id"] == s["board_id"]
        assert full["render_annotations"]["components"]
        img = client.get(s["image_url"])
        assert img.status_code == 200 and img.headers["content-type"] == "image/png"


def test_splits_do_not_leak_designs(client, dataset):
    samples = client.get(f"/api/datasets/{dataset['id']}/samples", params={"limit": 100}).json()["items"]
    by_group = {}
    for s in samples:
        by_group.setdefault(s["group_id"], set()).add(s["split"])
    assert all(len(v) == 1 for v in by_group.values())
    assert {s["split"] for s in samples} == {"train", "validation", "test"}


def test_questions_public_endpoint_hides_gold(client, dataset):
    qs = client.get("/api/questions", params={"dataset_id": dataset["id"], "limit": 500}).json()["items"]
    assert qs and all("gold_answer" not in q for q in qs)
    one = client.get(f"/api/questions/{qs[0]['question_id']}", params={"include_gold": True}).json()
    assert "gold_answer" in one


def test_inspector_token_gates_ground_truth(client, dataset):
    qs = client.get("/api/questions", params={"dataset_id": dataset["id"], "limit": 1}).json()["items"]
    settings.inspector_token = "secret"
    try:
        r = client.get(f"/api/questions/{qs[0]['question_id']}", params={"include_gold": True})
        assert r.status_code == 403
        r = client.get(f"/api/questions/{qs[0]['question_id']}", params={"include_gold": True}, headers={"X-Inspector-Token": "secret"})
        assert r.status_code == 200
    finally:
        settings.inspector_token = None


def test_mock_evaluation_and_leaderboard(client, run):
    assert run["status"] == "completed" and run["processed"] == run["total"] > 0
    lb = client.get("/api/analytics/leaderboard").json()
    mocks = [r for r in lb["rows"] if r["is_mock"]]
    assert mocks and all(r["rank"] is None for r in mocks)  # mock baselines never ranked
    det = client.get(f"/api/evaluations/{run['id']}").json()
    m = det["scores"][0]["metrics"]
    assert 0 <= m["overall_score"] <= 100 and m["capabilities"]
    assert m["robustness"] is not None and m["counterfactual"] is not None


def test_duplicate_run_is_deduplicated(client, dataset, run):
    r = client.post("/api/evaluations/run", json={"dataset_id": dataset["id"], "model_ids": ["mock:constant-baseline", "mock:random-baseline"]})
    assert r.json()["created"] is False and r.json()["id"] == run["id"]


def test_unconfigured_model_rejected(client, dataset):
    r = client.post("/api/evaluations/run", json={"dataset_id": dataset["id"], "model_ids": ["openai:gpt-4.1"]})
    assert r.status_code == 400 and "credentials" in r.json()["detail"]


def test_report_and_exports(client, dataset, run):
    md = client.get(f"/api/export/report/{run['id']}")
    assert md.status_code == 200 and "Limitations" in md.text and "MOCK" in md.text
    js = client.get(f"/api/export/report/{run['id']}", params={"format": "json"}).json()
    assert js["run_id"] == run["id"]
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/export/dataset/{dataset['id']}").content))
    names = set(z.namelist())
    assert {"manifest.json", "questions.jsonl", "questions.csv", "annotations_coco.json"} <= names
    manifest = json.loads(z.read("manifest.json"))
    assert manifest["generator_version"] and all(len(i["sha256"]) == 64 for i in manifest["images"])
    coco = json.loads(z.read("annotations_coco.json"))
    assert coco["images"] and coco["annotations"] and coco["categories"]
    public = [json.loads(l) for l in z.read("questions_public.jsonl").decode().splitlines()]
    assert all("gold_answer" not in q for q in public)
    ez = zipfile.ZipFile(io.BytesIO(client.get(f"/api/export/evaluation/{run['id']}").content))
    rows = list(csv.DictReader(io.StringIO(ez.read("responses.csv").decode())))
    assert len(rows) == run["total"]
    lb = client.get("/api/analytics/leaderboard.csv")
    assert lb.status_code == 200 and "overall_score" in lb.text


def test_failures_and_compare(client, run):
    f = client.get("/api/analytics/failures", params={"run_id": run["id"], "limit": 5}).json()
    assert f["total"] > 0
    item = f["items"][0]
    assert item["gold_answer"] is not None and item["failure_category"]
    cmp = client.get(f"/api/analytics/compare/{item['question_id']}").json()
    assert len(cmp["responses"]) >= 1


def test_review_flow(client, dataset):
    s = client.get("/api/review/sample", params={"dataset_id": dataset["id"], "n": 5}).json()
    q = s["items"][0]
    r = client.post("/api/review", json={"question_id": q["question_id"], "reviewer": "tester", "verdict": "ok", "reviewer_answer": q["gold_answer"]})
    assert r.json()["agrees_with_gold"] is True
    summ = client.get("/api/review/summary", params={"dataset_id": dataset["id"]}).json()
    assert summ["reviews"] == 1 and summ["answer_agreement"] == 1.0


def test_overlay_and_path_safety(client, dataset):
    s = client.get(f"/api/datasets/{dataset['id']}/samples").json()["items"][0]
    o = client.get(f"/api/samples/{s['id']}/image", params={"kind": "overlay", "layers": "component_boxes,defect_masks"})
    assert o.status_code == 200
    from app.dataset_management.service import safe_data_path
    with pytest.raises(PermissionError):
        safe_data_path("../../etc/passwd")


def test_real_transfer_import(client):
    root = settings.data_dir / "imports" / "visa_fixture"
    (root / "img").mkdir(parents=True, exist_ok=True)
    img = np.full((120, 160, 3), 60, np.uint8)
    cv2.imwrite(str(root / "img" / "a.png"), img)
    cv2.imwrite(str(root / "img" / "b.png"), img)
    mask = np.zeros((120, 160), np.uint8)
    mask[20:40, 30:70] = 255
    cv2.imwrite(str(root / "img" / "b_mask.png"), mask)
    (root / "image_anno.csv").write_text("object,split,label,image,mask\npcb1,test,normal,img/a.png,\npcb1,test,anomaly,img/b.png,img/b_mask.png\n")
    r = client.post("/api/datasets/import-real", json={"folder_name": "visa_fixture"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["kind"] == "real_transfer" and d["stats"]["images"] == 2 and d["stats"]["questions"] == 3
    assert "counting" in d["stats"]["unsupported_capabilities"]
    bad = client.post("/api/datasets/import-real", json={"folder_name": "../etc"})
    assert bad.status_code == 400
