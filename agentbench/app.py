"""Internal P0 launcher. Harbor owns execution, verification and trial artifacts."""

import json
import os
import shutil
import subprocess
import threading
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

ROOT = Path(__file__).resolve().parent
DATA = Path(os.getenv("AGENTBENCH_HOME", ROOT / ".local")).resolve()
JOBS = DATA / "jobs"
SETS = {
    "tb": ("Terminal-Bench 2.0", "terminal-bench"),
    "swe": ("SWE-bench Verified", "swe-bench-verified"),
}
EXPECTED = {"tb": 89, "swe": 500}
AGENTS = {"deepseek-harness": "dsh", "codex": "Codex", "claude-code": "Claude Code"}
app = FastAPI(docs_url=None, redoc_url=None)
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"]
)


class Run(BaseModel):
    dataset: str
    agents: list[str] = Field(min_length=1, max_length=4)
    model: str = Field(pattern=r"^[a-zA-Z0-9_.:/-]{1,128}$")
    task: str = ""
    parallel: int = Field(ge=1, le=16)
    samples: int = Field(ge=1, le=10)


def directory(key: str) -> Path:
    return Path(os.getenv(f"AGENTBENCH_{key.upper()}", DATA / SETS[key][1])).resolve()


def tasks(key: str) -> list[str]:
    return sorted(
        p.parent.name
        for p in directory(key).glob("*/task.toml")
        if (p.parent / "instruction.md").is_file()
    )


def agents():
    return {
        **AGENTS,
        **({"internal": "自研 Agent"} if os.getenv("AGENTBENCH_ADAPTER") else {}),
    }


def build(run: Run):
    if (
        run.dataset not in SETS
        or not set(run.agents) <= agents().keys()
        or len(set(run.agents)) != len(run.agents)
    ):
        raise HTTPException(422, "请选择有效的数据集和 Agent")
    names = tasks(run.dataset)
    if not run.task and len(names) != EXPECTED[run.dataset]:
        raise HTTPException(409, "题数与官方全集不符，请指定单题或完成导入")
    if not names or (run.task and run.task not in names):
        raise HTTPException(422, "数据集或题目不可用")
    base = os.getenv("NEW_API_URL", "").rstrip("/").removesuffix("/v1")
    if not base or not os.getenv("NEW_API_KEY"):
        raise HTTPException(409, "请在服务端配置 NEW_API_URL 和 NEW_API_KEY")
    configs = []
    for name in run.agents:
        cc = name == "claude-code"
        agent = (
            {"import_path": os.environ["AGENTBENCH_ADAPTER"]}
            if name == "internal"
            else {"name": name}
        )
        configs.append(
            dict(
                agent,
                model_name=("anthropic/" if cc else "openai/") + run.model,
                model_api_key_name="NEW_API_KEY",
                base_url=base if cc else base + "/v1",
            )
        )
    return {
        "job_name": datetime.now(UTC).strftime("ab-%Y%m%d-%H%M%S-") + uuid4().hex[:6],
        "jobs_dir": str(JOBS),
        "agents": configs,
        "environment": {"type": "docker"},
        "n_concurrent_trials": run.parallel,
        "n_samples": run.samples,
        "datasets": [
            {
                "path": str(directory(run.dataset)),
                "task_names": [run.task] if run.task else names,
            }
        ],
    }


@app.get("/")
def home():
    return FileResponse(ROOT / "index.html")


@app.get("/options")
def options():
    return {
        "datasets": {
            k: {"label": v[0], "expected": EXPECTED[k], "tasks": tasks(k)}
            for k, v in SETS.items()
        },
        "agents": agents(),
        "model": os.getenv("NEW_API_MODEL", ""),
        "ready": bool(os.getenv("NEW_API_URL") and os.getenv("NEW_API_KEY")),
    }


def wait_for_job(process: subprocess.Popen, folder: Path):
    code = process.wait()
    (folder / "exit").write_text(str(code))


@app.post("/run")
def launch(run: Run, request: Request):
    if request.headers.get("x-agentbench") != "launch":
        raise HTTPException(403)
    config = build(run)
    executable = shutil.which("harbor")
    if not executable:
        raise HTTPException(503, "Harbor 未安装")
    from harbor.models.job.config import JobConfig

    JobConfig.model_validate(config)
    folder = DATA / "runs" / config["job_name"]
    folder.mkdir(parents=True, mode=0o700)
    path = folder / "config.json"
    path.write_text(json.dumps(config))
    with (folder / "run.log").open("wb") as log:
        process = subprocess.Popen(
            [executable, "run", "-c", str(path)],
            stdout=log,
            stderr=subprocess.STDOUT,
            env={
                **os.environ,
                "HARBOR_TELEMETRY": "0",
                "LITELLM_LOCAL_MODEL_COST_MAP": "True",
            },
            start_new_session=True,
        )
    threading.Thread(target=wait_for_job, args=(process, folder), daemon=True).start()
    return {"job": folder.name}


def summarize(folder: Path):
    config = json.loads((folder / "config.json").read_text())
    dataset = config["datasets"][0]
    expected = len(dataset["task_names"]) * config["n_samples"]
    counts = {a.get("name", "internal"): [0, 0, 0] for a in config["agents"]}
    for result in (JOBS / folder.name).glob("*/result.json"):
        try:
            trial = json.loads(result.read_text())
        except json.JSONDecodeError:
            continue
        if not trial.get("finished_at"):
            continue
        name = trial["config"]["agent"].get("name") or "internal"
        if name not in counts:
            continue
        reward = ((trial.get("verifier_result") or {}).get("rewards") or {}).get(
            "reward"
        )
        if not trial.get(
            "reward_valid", not trial.get("exception_info")
        ) or reward not in (0, 1):
            counts[name][2] += 1
        else:
            counts[name][int(reward)] += 1
    status = folder / "exit"
    for agent, (failed, passed, errors) in counts.items():
        done = failed + passed + errors
        state = "完成" if done == expected else "未完成"
        if status.exists() and status.read_text().strip() != "0":
            state = "执行失败"
        yield [
            folder.name,
            Path(dataset["path"]).name,
            config["agents"][0]["model_name"].split("/", 1)[1],
            agent,
            f"{done}/{expected} · {state}",
            f"{passed / (passed + failed):.1%}" if passed + failed else "—",
            errors,
        ]


@app.get("/results")
def results():
    return [
        row
        for path in sorted((DATA / "runs").glob("ab-*/config.json"), reverse=True)
        for row in summarize(path.parent)
    ]
