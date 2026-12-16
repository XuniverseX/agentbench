"""Internal P0 launcher. Harbor owns execution, verification and trial artifacts."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, SecretStr
from starlette.middleware.trustedhost import TrustedHostMiddleware

from agentbench.datasets import catalog, import_dataset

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


class Workspace(BaseModel):
    name: str = Field(pattern=r"^[a-zA-Z0-9_一-鿿-]{1,48}$")
    api_url: str
    url_mode: Literal["auto", "exact"] = "auto"
    api_key: SecretStr = SecretStr("")
    model: str = Field(max_length=128)
    parallel: int = Field(default=2, ge=1, le=16)
    samples: int = Field(default=1, ge=1, le=10)
    create: bool = False


@app.exception_handler(RequestValidationError)
async def bad_request(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422, content={"detail": "请检查名称、模型和评测参数"}
    )


def read_workspace(name: str):
    if not re.fullmatch(r"[a-zA-Z0-9_一-鿿-]{1,48}", name):
        raise HTTPException(422, "工作区名称仅支持中英文、数字、连字符和下划线")
    path = DATA / "workspaces" / f"{name}.json"
    if path.is_file():
        return Workspace.model_validate_json(path.read_bytes())
    if name != "default":
        raise HTTPException(404, "工作区不存在")
    prefix = (
        "AGENTBENCH"
        if any(
            key in os.environ for key in ("AGENTBENCH_API_URL", "AGENTBENCH_API_KEY")
        )
        else "NEW"
    )
    return Workspace(
        name=name,
        api_url=os.getenv(f"{prefix}_API_URL", ""),
        api_key=SecretStr(os.getenv(f"{prefix}_API_KEY", "")),
        model=os.getenv("AGENTBENCH_MODEL", os.getenv("NEW_API_MODEL", "")),
    )


def public(w: Workspace):
    return {
        **w.model_dump(exclude={"api_key", "create"}),
        "ready": bool(w.api_key and w.api_url),
    }


lock = threading.Lock()


@app.post("/workspace")
def save(w: Workspace, request: Request):
    if request.headers.get("x-agentbench") != "launch":
        raise HTTPException(403)
    w.api_url = w.api_url.strip().rstrip("/")
    try:
        u = urlsplit(w.api_url)
        if (
            u.scheme not in ("http", "https")
            or not u.hostname
            or u.username is not None
            or u.query
            or u.fragment
            or u.port == 0
            or re.search(r"\s|\\", w.api_url)
        ):
            raise ValueError
    except ValueError:
        raise HTTPException(
            422, "请填写模型服务的 HTTP(S) 基础地址，不要包含账号、密码或查询参数"
        ) from None
    path = DATA / "workspaces" / f"{w.name}.json"
    with lock:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if w.create and (path.exists() or w.name == "default"):
            raise HTTPException(409, "工作区名称已存在")
        old = None if w.create else read_workspace(w.name)
        key = w.api_key.get_secret_value().strip()
        if not key and old and old.api_url.rstrip("/") == w.api_url:
            key = old.api_key.get_secret_value()
        if not key or any(c in key for c in ("\r", "\n", "\x00")):
            raise HTTPException(
                422, "新建工作区或更换模型服务地址时，请填写新的 API Key"
            )
        w.api_key = SecretStr(key)
        with tempfile.NamedTemporaryFile(
            dir=path.parent, delete=False, mode="w"
        ) as tmp:
            json.dump(
                {**w.model_dump(exclude={"api_key", "create"}), "api_key": key},
                tmp,
                ensure_ascii=False,
                indent=2,
            )
        os.replace(tmp.name, path)
    return public(w)


class Run(BaseModel):
    workspace: str = "default"
    dataset: str
    agents: list[str] = Field(min_length=1, max_length=4)
    model: str = Field(pattern=r"^[a-zA-Z0-9_.:/-]{1,128}$")
    task: str = ""
    parallel: int = Field(ge=1, le=16)
    samples: int = Field(ge=1, le=10)


@app.post("/datasets")
async def add_dataset(
    request: Request, name: str, url: str = "", ref: str = "HEAD", subdir: str = ""
):
    return await import_dataset(request, DATA, name, url, ref, subdir)


def directory(key: str) -> Path:
    if key not in SETS:
        if key not in catalog(DATA):
            raise HTTPException(404, "题库不存在")
        return DATA / "datasets" / key / key
    return Path(os.getenv(f"AGENTBENCH_{key.upper()}", DATA / SETS[key][1])).resolve()


def tasks(key: str) -> list[str]:
    return sorted(
        p.parent.name
        for p in directory(key).glob("*/task.toml")
        if key not in SETS or (p.parent / "instruction.md").is_file()
    )


def agents():
    return {
        **AGENTS,
        **({"internal": "自研 Agent"} if os.getenv("AGENTBENCH_ADAPTER") else {}),
    }


def build(run: Run, workspace: Workspace | None = None):
    workspace = workspace or read_workspace(run.workspace)
    custom = catalog(DATA)
    if (
        run.dataset not in SETS
        and run.dataset not in custom
        or not set(run.agents) <= agents().keys()
        or len(set(run.agents)) != len(run.agents)
    ):
        raise HTTPException(422, "请选择有效的数据集和 Agent")
    names = tasks(run.dataset)
    if not run.task and len(names) != (
        EXPECTED[run.dataset]
        if run.dataset in SETS
        else custom[run.dataset]["expected"]
    ):
        raise HTTPException(409, "题数与预期不符，请指定单题或完成导入")
    if not names or (run.task and run.task not in names):
        raise HTTPException(422, "数据集或题目不可用")
    base = workspace.api_url.rstrip("/").removesuffix("/v1")
    if not base or not workspace.api_key:
        raise HTTPException(409, "请先配置模型服务")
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
                model_api_key_name="AGENTBENCH_API_KEY",
                base_url=workspace.api_url.rstrip("/")
                if workspace.url_mode == "exact"
                else (base if cc else base + "/v1"),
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


@app.get("/options")
def options(workspace: str = "default"):
    w = read_workspace(workspace)
    return {
        "datasets": {
            k: {"label": v[0], "expected": EXPECTED[k], "tasks": tasks(k)}
            for k, v in SETS.items()
        }
        | {k: {"label": k, "tasks": tasks(k), **v} for k, v in catalog(DATA).items()},
        "agents": agents(),
        "current": public(w),
        "names": sorted(
            {"default", *(p.stem for p in (DATA / "workspaces").glob("*.json"))}
        ),
    }


def wait_for_job(process: subprocess.Popen, folder: Path):
    code = process.wait()
    (folder / "exit").write_text(str(code))


@app.post("/run")
def launch(run: Run, request: Request):
    if request.headers.get("x-agentbench") != "launch":
        raise HTTPException(403)
    w = read_workspace(run.workspace)
    config = build(run, w)
    executable = shutil.which("harbor")
    if not executable:
        raise HTTPException(503, "Harbor 未安装")
    from harbor.models.job.config import JobConfig

    JobConfig.model_validate(config)
    folder = DATA / "runs" / config["job_name"]
    folder.mkdir(parents=True, mode=0o700)
    (folder / "workspace").write_text(w.name)
    path = folder / "config.json"
    path.write_text(json.dumps(config))
    with (folder / "run.log").open("wb") as log:
        process = subprocess.Popen(
            [executable, "run", "-c", str(path)],
            stdout=log,
            stderr=subprocess.STDOUT,
            env={
                **os.environ,
                "AGENTBENCH_API_KEY": w.api_key.get_secret_value(),
                "AGENTBENCH_API_URL": w.api_url,
                "AGENTBENCH_MODEL": run.model,
                "NEW_API_KEY": w.api_key.get_secret_value(),
                "NEW_API_URL": w.api_url,
                "HARBOR_TELEMETRY": "0",
                "LITELLM_LOCAL_MODEL_COST_MAP": "True",
            },
            start_new_session=True,
        )
    threading.Thread(target=wait_for_job, args=(process, folder), daemon=True).start()
    return {"job": folder.name}


def trials(job: Path):
    for result in sorted(job.glob("*/result.json")):
        try:
            trial = json.loads(result.read_text())
        except (OSError, ValueError):
            continue
        exception = trial.get("exception_info") or {}
        reward = ((trial.get("verifier_result") or {}).get("rewards") or {}).get(
            "reward"
        )
        if not trial.get("finished_at"):
            state = "运行中"
        elif not trial.get("reward_valid", not exception) or reward not in (0, 1):
            state = "异常"
        else:
            state = "通过" if reward else "未通过"
        yield {
            "trial": result.parent.name,
            "task": trial.get("task_name") or result.parent.name,
            "agent": trial["config"]["agent"].get("name") or "internal",
            "state": state,
            "error": exception.get("exception_type") or "",
        }


def summarize(folder: Path, history=False):
    job = folder if history else JOBS / folder.name
    config = json.loads((folder / "config.json").read_text())
    dataset = (config.get("datasets") or [{}])[0]
    expected = (
        len(dataset.get("task_names") or []) + len(config.get("tasks") or [])
    ) * config.get("n_samples", config.get("n_attempts", 1))
    label = dataset.get("name") or Path(dataset.get("path") or "").name or "单题"
    counts = {a.get("name") or "internal": [0, 0, 0] for a in config["agents"]}
    for item in trials(job):
        name = item["agent"]
        if name in counts and item["state"] != "运行中":
            counts[name][{"未通过": 0, "通过": 1, "异常": 2}[item["state"]]] += 1
    status = folder / "exit"
    for agent, (failed, passed, errors) in counts.items():
        done = failed + passed + errors
        state = (
            "完成"
            if (expected and done == expected)
            or (not expected and (job / "result.json").is_file())
            else "未完成"
        )
        if status.exists() and status.read_text().strip() != "0":
            state = "执行失败"
        yield [
            ("历史 · " if history else "") + folder.name,
            label,
            next(
                (
                    a.get("model_name") or "—"
                    for a in config["agents"]
                    if (a.get("name") or "internal") == agent
                ),
                "—",
            )
            .removeprefix("openai/")
            .removeprefix("anthropic/"),
            agent,
            f"{done}/{expected or '—'} · {state}",
            f"{passed / (passed + failed):.1%}" if passed + failed else "—",
            errors,
        ]


def batches(workspace: str):
    read_workspace(workspace)
    folders = {p.parent.name: p.parent for p in JOBS.glob("*/config.json")}
    folders.update(
        {p.parent.name: p.parent for p in (DATA / "runs").glob("ab-*/config.json")}
    )
    for folder in sorted(
        folders.values(), key=lambda f: f.stat().st_mtime, reverse=True
    ):
        marker = folder / "workspace"
        if (marker.read_text() if marker.exists() else "default") != workspace:
            continue
        yield folder.name, folder, False
    history = os.getenv("AGENTBENCH_HISTORY")
    if workspace == "default" and history and Path(history).resolve() != JOBS.resolve():
        for path in sorted(Path(history).glob("*/config.json"), reverse=True):
            yield "历史 · " + path.parent.name, path.parent, True


@app.get("/results")
def results(workspace: str = "default"):
    rows = []
    for _, folder, history in batches(workspace):
        try:
            rows.extend(summarize(folder, history))
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            continue
    return rows


@app.get("/details")
def details(job: str, workspace: str = "default"):
    for name, folder, history in batches(workspace):
        if name == job:
            return list(trials(folder if history else JOBS / folder.name))
    raise HTTPException(404, "当前工作区未找到该批次")


def platform():
    static = ROOT.parent / "apps/viewer/build/agentbench"
    root = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    root.mount("/bench-api", app)
    for directory in ("assets", "fonts"):
        root.mount("/" + directory, StaticFiles(directory=static / directory))

    @root.get("/")
    @root.get("/bench")
    def home():
        return FileResponse(
            static / "bench.html", headers={"Cache-Control": "no-cache"}
        )

    return root
