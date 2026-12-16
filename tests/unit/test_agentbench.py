import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from agentbench import app as ab
from harbor.models.job.config import JobConfig


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setitem(ab.EXPECTED, "tb", 1)
    monkeypatch.setattr(ab, "DATA", tmp_path)
    monkeypatch.setattr(ab, "JOBS", tmp_path / "jobs")
    monkeypatch.setenv("NEW_API_URL", "https://gateway.invalid/v1")
    monkeypatch.setenv("NEW_API_KEY", "test-secret")
    monkeypatch.setenv("AGENTBENCH_TB", str(tmp_path / "terminal-bench"))
    task = ab.directory("tb") / "example"
    task.mkdir(parents=True)
    (task / "task.toml").touch()
    (task / "instruction.md").touch()
    return TestClient(ab.app)


def request_config():
    return {
        "dataset": "tb",
        "agents": list(ab.AGENTS),
        "model": "model-id",
        "parallel": 2,
        "samples": 3,
    }


def test_config(client):
    config = ab.build(ab.Run(**request_config()))
    job = JobConfig.model_validate(config)
    assert job.n_samples == 3
    assert [a.base_url for a in job.agents] == ["https://gateway.invalid/v1"] * 2 + [
        "https://gateway.invalid"
    ]
    assert "test-secret" not in json.dumps(config)
    assert "test-secret" not in client.get("/options").text


def test_reject(client):
    assert client.post("/run", json=request_config()).status_code == 403
    for override in [
        {"task": "../x"},
        {"dataset": "unknown"},
        {"agents": ["os:system"]},
        {"samples": 0},
    ]:
        assert (
            client.post(
                "/run",
                json=request_config() | override,
                headers={"X-AgentBench": "launch"},
            ).status_code
            == 422
        )


def test_submit_and_score(client):
    with (
        patch.object(ab.subprocess, "Popen") as popen,
        patch.object(ab.shutil, "which", return_value="/bin/harbor"),
    ):
        popen.return_value.wait.return_value = 0
        result = client.post(
            "/run", json=request_config(), headers={"X-AgentBench": "launch"}
        )
        assert result.status_code == 200
        assert popen.call_args.args[0][:3] == ["/bin/harbor", "run", "-c"]
    for i, reward in enumerate([1, 0, None]):
        trial = ab.JOBS / result.json()["job"] / str(i)
        trial.mkdir(parents=True)
        (trial / "result.json").write_text(
            json.dumps(
                {
                    "finished_at": "done",
                    "config": {"agent": {"name": "codex"}},
                    "verifier_result": {"rewards": {"reward": reward}},
                }
            )
        )
    rows = client.get("/results").json()
    assert len(rows) == 3
    assert rows[1][-2:] == ["50.0%", 1]


def test_incomplete_dataset(client, monkeypatch):
    monkeypatch.setitem(ab.EXPECTED, "tb", 89)
    with pytest.raises(ab.HTTPException) as exc:
        ab.build(ab.Run(**request_config()))
    assert exc.value.status_code == 409
    assert ab.build(ab.Run(**request_config(), task="example"))["datasets"][0][
        "task_names"
    ] == ["example"]


def test_workspaces(client):
    headers = {"X-AgentBench": "launch"}
    data = {
        "create": True,
        "name": "研发",
        "api_url": "https://new.invalid/v1",
        "api_key": "new-secret",
        "model": "model",
    }

    def save(**changes):
        return client.post("/workspace", json=data | changes, headers=headers)

    assert client.post("/workspace", json=data).status_code == 403
    response = save()
    assert response.status_code == 200
    assert "new-secret" not in response.text
    assert (ab.DATA / "workspaces/研发.json").stat().st_mode & 0o777 == 0o600
    assert save().status_code == 409
    assert save(name="../leak").status_code == 422
    assert (
        save(create=False, api_key="", api_url="https://other.invalid").status_code
        == 422
    )
    assert save(create=False, api_key="", model="changed").status_code == 200
    assert "new-secret" not in client.get("/options?workspace=研发").text
    assert ab.read_workspace("研发").api_key.get_secret_value() == "new-secret"
    assert ab.read_workspace("default").api_key.get_secret_value() == "test-secret"
    with (
        patch.object(ab.subprocess, "Popen") as popen,
        patch.object(ab.shutil, "which", return_value="/bin/harbor"),
    ):
        popen.return_value.wait.return_value = 0
        result = client.post(
            "/run", json=request_config() | {"workspace": "研发"}, headers=headers
        )
        assert result.status_code == 200
        assert popen.call_args.kwargs["env"]["NEW_API_KEY"] == "new-secret"
    assert client.get("/results").json() == []
    assert len(client.get("/results?workspace=研发").json()) == 3
    assert (
        "new-secret"
        not in (ab.DATA / "runs" / result.json()["job"] / "config.json").read_text()
    )


def test_details_are_scoped_and_redacted(client):
    folder = ab.DATA / "runs" / "ab-fixture"
    folder.mkdir(parents=True)
    (folder / "config.json").write_text("{}")
    trial = ab.JOBS / folder.name / "trial1"
    trial.mkdir(parents=True)
    (trial / "result.json").write_text(
        json.dumps(
            {
                "task_name": "one",
                "finished_at": "done",
                "config": {"agent": {"name": "codex", "key": "private"}},
                "exception_info": {
                    "exception_type": "Timeout",
                    "exception_message": "private",
                },
            }
        )
    )
    result = client.get("/details?job=ab-fixture")
    assert result.json()[0]["state"] == "异常"
    assert "private" not in result.text
    (folder / "workspace").write_text("other")
    assert client.get("/details?job=ab-fixture").status_code == 404
    assert client.get("/details?job=../ab-fixture").status_code == 404


def example_zip():
    import io
    import zipfile
    from pathlib import Path

    buf = io.BytesIO()
    example = Path("examples/tasks/hello-world")
    with zipfile.ZipFile(buf, "w") as z:
        for f in example.rglob("*"):
            if f.is_file():
                z.write(f, "repo/tasks/" + str(f.relative_to(example.parent)))
    return buf.getvalue()


def test_zip_dataset(client):
    headers = {"X-AgentBench": "launch"}
    body = example_zip()
    url = "/datasets?name=demo"
    assert client.post(url, content=body).status_code == 403
    response = client.post(url, headers=headers, content=body)
    assert response.status_code == 200, response.text
    assert client.post(url, headers=headers, content=body).status_code == 409
    assert client.get("/options").json()["datasets"]["demo"]["tasks"] == ["hello-world"]
    run = ab.Run(**(request_config() | {"dataset": "demo"}))
    job = JobConfig.model_validate(ab.build(run))
    assert job.datasets[0].task_names == ["hello-world"]
    assert (job.datasets[0].path / "hello-world/tests/test.sh").is_file()


def test_invalid_imports(client):
    import io
    import zipfile

    headers = {"X-AgentBench": "launch"}
    for filename in ("../escape", "/absolute", "repo/broken/task.toml", "empty.txt"):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(filename, "bad")
        assert (
            client.post(
                "/datasets?name=bad", headers=headers, content=buf.getvalue()
            ).status_code
            == 422
        )
    for params in [
        {"name": "tb"},
        {"name": "../x"},
        {"name": "bad", "subdir": "../"},
        {"name": "bad", "url": "file:///tmp/demo"},
        {"name": "bad", "url": "https://user:pass@invalid.local/repo"},
    ]:
        assert (
            client.post(
                "/datasets", params=params, headers=headers, content=example_zip()
            ).status_code
            == 422
        )
    assert "bad" not in client.get("/options").json()["datasets"]


def test_git_dataset(client):
    body = example_zip()

    def snapshot(url, ref, repo, archive, subdir):
        archive.write_bytes(body)
        return "c" * 40

    with patch("agentbench.datasets.git_snapshot", side_effect=snapshot):
        response = client.post(
            "/datasets",
            params={
                "name": "release",
                "url": "https://git.invalid/repo.git",
                "ref": "v1",
                "subdir": "repo/tasks",
            },
            headers={"X-AgentBench": "launch"},
        )
    assert response.status_code == 200, response.text
    entry = client.get("/options").json()["datasets"]["release"]
    assert entry["commit"] == "c" * 40
    assert entry["tasks"] == ["hello-world"]


@pytest.mark.parametrize("path", ["/custom/v2", "/proxy/v1", ""])
def test_exact_model_endpoint(client, path):
    url = "https://model.invalid" + path
    response = client.post(
        "/workspace",
        headers={"X-AgentBench": "launch"},
        json={
            "name": "direct",
            "create": True,
            "api_url": url,
            "api_key": "test-direct",
            "model": "demo",
            "url_mode": "exact",
        },
    )
    assert response.status_code == 200
    assert "test-direct" not in response.text
    job = JobConfig.model_validate(
        ab.build(ab.Run(**request_config(), workspace="direct"))
    )
    assert all(agent.base_url == url for agent in job.agents)
    assert all(agent.model_api_key_name == "AGENTBENCH_API_KEY" for agent in job.agents)


def test_service_env_does_not_reuse_old_key(client, monkeypatch):
    monkeypatch.setenv("AGENTBENCH_API_URL", "https://service.invalid")
    assert not ab.read_workspace("default").api_key
    monkeypatch.setenv("AGENTBENCH_API_KEY", "new-key")
    assert ab.read_workspace("default").api_key.get_secret_value() == "new-key"
