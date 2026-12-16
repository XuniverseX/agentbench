"""Import trusted Harbor task collections without running their code."""

import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

from harbor.models.task.task import Task

MAX_BYTES = 128 * 1024**2
NAME = re.compile(r"[A-Za-z0-9_一-鿿-][A-Za-z0-9_.一-鿿-]{0,63}")


def catalog(data: Path):
    return {
        p.parent.name: json.loads(p.read_text())
        for p in sorted((data / "datasets").glob("*/source.json"))
        if NAME.fullmatch(p.parent.name)
    }


def git_snapshot(url: str, ref: str, work: Path, archive: Path, subdir: str):
    try:
        u = urlsplit(url)
        if not (
            u.scheme in ("http", "https")
            and u.hostname
            and u.path.strip("/")
            and u.username is None
            and not u.query
            and not u.fragment
            and u.port != 0
        ) or re.search(r"[\\\s]", url):
            raise ValueError
    except ValueError:
        raise HTTPException(422, "请填写不带凭据的 HTTP(S) Git 仓库地址") from None
    if not re.fullmatch(r"[\w][\w./-]{0,160}", ref) or ".." in ref:
        raise HTTPException(422, "请检查 Git 分支、标签或提交号")

    def git(*args):
        return (
            subprocess.run(
                ["git", *args],
                cwd=work,
                capture_output=True,
                check=True,
                timeout=180,
                env={
                    **os.environ,
                    "GIT_TERMINAL_PROMPT": "0",
                    "GIT_ALLOW_PROTOCOL": "https:http",
                },
            )
            .stdout.decode()
            .strip()
        )

    try:
        git("init", "--bare", "--quiet")
        git("fetch", "--quiet", "--depth=1", "--no-tags", url, ref)
        commit = git("rev-parse", "--verify", "FETCH_HEAD^{commit}")
        git(
            "archive",
            "--format=zip",
            f"--output={archive}",
            commit,
            "--",
            *([f":(literal){subdir}"] if subdir else []),
        )
        return commit
    except (subprocess.SubprocessError, OSError):
        raise HTTPException(
            422, "Git 导入失败，请检查服务器网络、仓库地址、版本和访问权限"
        ) from None


def unpack(archive: Path, dest: Path):
    if archive.stat().st_size > MAX_BYTES:
        raise HTTPException(413, "压缩包不能超过 128 MiB")
    with zipfile.ZipFile(archive) as z:
        files = z.infolist()
        if len(files) > 50000 or sum(f.file_size for f in files) > 4 * MAX_BYTES:
            raise HTTPException(413, "解压限额为 512 MiB、50000 个文件")
        for f in files:
            p = Path(f.filename)
            mode = f.external_attr >> 16
            if (
                p.is_absolute()
                or ".." in p.parts
                or "\\" in f.filename
                or stat.S_ISLNK(mode)
                or ".git" in p.parts
            ):
                raise HTTPException(422, "压缩包包含不允许的路径、Git 元数据或软链接")
            if f.is_dir() or "__MACOSX" in p.parts:
                continue
            target = dest / p
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(f) as src, target.open("xb") as out:
                shutil.copyfileobj(src, out)
            if mode & 0o111:
                target.chmod(0o755)


def install(work: Path, name: str, url: str, ref: str, subdir: str):
    archive = work / "input.zip"
    source = {"url": url, "ref": ref if url else ""}
    if Path(subdir).is_absolute() or ".." in Path(subdir).parts or "\x00" in subdir:
        raise HTTPException(422, "题库目录必须为仓库或压缩包内的相对路径")
    if url:
        repo = work / "repo"
        repo.mkdir()
        source["commit"] = git_snapshot(url, ref, repo, archive, subdir)
    tree = work / "tree"
    try:
        unpack(archive, tree)
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile):
        raise HTTPException(
            422, "ZIP 无法读取，请检查文件是否完整、未加密且没有重复路径"
        ) from None
    root = tree / subdir
    if not subdir:
        while root.is_dir() and not (root / "task.toml").exists():
            children = [p for p in root.iterdir() if p.is_dir()]
            if len(children) != 1 or (children[0] / "task.toml").exists():
                break
            root = children[0]
    candidates = sorted(root.glob("*/task.toml"))
    if not candidates:
        raise HTTPException(422, "找不到「题目名/task.toml」，请检查题库子目录")
    snapshot = work / "snapshot"
    items = snapshot / name
    items.mkdir(parents=True)
    for cfg in candidates:
        task = cfg.parent
        if any(c in task.name for c in "*?[]") or not Task.is_valid_dir(task):
            raise HTTPException(
                422,
                f"任务 {task.name} 不符合 Harbor 格式，请检查任务配置、环境、指令及验证脚本",
            )
        task.rename(items / task.name)
    source.update(expected=len(candidates), subdir=str(root.relative_to(tree)))
    (snapshot / "source.json").write_text(json.dumps(source))
    try:
        snapshot.rename(work.parent / name)
    except OSError:
        raise HTTPException(409, "无法保存题库，请检查名称冲突或存储空间") from None
    return {"id": name, "count": len(candidates), **source}


async def import_dataset(
    request: Request, data: Path, name: str, url: str, ref: str, subdir: str
):
    if request.headers.get("x-agentbench") != "launch":
        raise HTTPException(403)
    if not NAME.fullmatch(name) or name.lower() in {
        "source.json",
        "tb",
        "swe",
        "terminal-bench",
        "swe-bench-verified",
        "__proto__",
        "constructor",
        "prototype",
    }:
        raise HTTPException(
            422, "请输入未保留的题库名称，支持中英文、数字、下划线和连字符"
        )
    base = data / "datasets"
    base.mkdir(parents=True, exist_ok=True)
    if (base / name).exists():
        raise HTTPException(409, "题库已存在，请使用新名称保存不同版本")
    with tempfile.TemporaryDirectory(dir=base, prefix=".import-") as temp:
        work = Path(temp)
        if not url:
            with (work / "input.zip").open("wb") as out:
                async for chunk in request.stream():
                    if out.tell() + len(chunk) > MAX_BYTES:
                        raise HTTPException(413, "压缩包不能超过 128 MiB")
                    out.write(chunk)
        return await run_in_threadpool(install, work, name, url, ref, subdir)
