# AgentBench · 内网 Agent 评测平台

使用独立 Web 页面管理工作区、选择模型、批量运行 dsh、Codex、Claude Code 和自研 Agent。平台复用 Harbor 的 Docker 执行环境与官方任务验证器，按批次查看通过率、异常和逐题结果，不统计金额。

| 数据集 | 全量题数 | 默认目录 |
| --- | ---: | --- |
| Terminal-Bench 2.0 | 89 | `agentbench/.local/terminal-bench` |
| SWE-bench Verified | 500 | `agentbench/.local/swe-bench-verified` |

**交付分支为 `feature/internal-evals`。** 直接克隆默认分支可能只得到上游 Harbor。详细配置、在线下载题库和上游同步步骤见 [内网部署与维护指南](agentbench/README.md)。

## 内网快速部署

在可访问代码仓库的机器上拉取交付分支。也可在内网将地址替换为内部 Git 镜像。

```bash
git clone --branch feature/internal-evals --single-branch https://github.com/XuniverseX/agentbench.git
cd agentbench
git rev-parse HEAD
```

### 1. 准备环境

使用 Python 3.12、uv ≥ 0.13.5、Bun、Docker 和 Docker Compose v2。先配置公司依赖镜像，再从仓库根目录执行以下命令。

```bash
docker info
docker compose version
uv sync --frozen --python 3.12
(cd apps/viewer && bun install --frozen-lockfile && bun x vite build --config vite.bench.ts)
```

### 2. 选择题库来源

平台代码不附带评测题库、密钥、历史结果或 Docker 镜像。可以直接启动空平台，在「导入题库」中填写 Git 仓库地址、版本和子目录，或上传 ZIP。内网环境可改填已同步的 Git 镜像地址。导入时保存本地快照，后续评测从本地读取。

以下参考版本来自本仓库的 [registry.json](registry.json)。网页中的 Git 地址使用仓库根地址，提交号与子目录分别填写。GitHub 链接仅供查看，内网运行无需打开。

| 题库 | Git 地址 | 版本 | 子目录 |
| --- | --- | --- | --- |
| [Terminal-Bench 2.0](https://github.com/laude-institute/terminal-bench-2/tree/69671fbaac6d67a7ef0dfec016cc38a64ef7a77c) | `https://github.com/laude-institute/terminal-bench-2.git` | `69671fbaac6d67a7ef0dfec016cc38a64ef7a77c` | 留空 |
| [SWE-bench Verified](https://github.com/laude-institute/harbor-datasets/tree/86723674f04e4209ac479d0fb75d9d9f44b4377e/datasets/swebench-verified) | `https://github.com/laude-institute/harbor-datasets.git` | `86723674f04e4209ac479d0fb75d9d9f44b4377e` | `datasets/swebench-verified` |

网页导入会新增一个命名快照，例如 `tb-v2`，保留原有两个预设目录。如需直接填充预设目录，参见[部署指南](agentbench/README.md)。自定义题库遵循 [Harbor 示例题格式](examples/tasks/hello-world)。

任务运行时还可能拉取基础镜像、Git 仓库和测试依赖。请在宿主机和容器中分别检查内网镜像代理、DNS 与证书。Agent 安装脚本中的外部下载地址也要提前验证。

### 3. 启动与验收

```bash
bash agentbench/start.sh
```

访问 [AgentBench](http://127.0.0.1:8787/)。服务仅监听本机。远程使用时，在客户端执行 `ssh -N -L 8787:127.0.0.1:8787 user@server`，再访问同一地址。

1. 确认所选题库的题数符合来源版本。创建工作区，填写容器可访问的模型服务或兼容网关的基础地址、专用密钥和模型 ID。
2. 先选择一个 Agent、一题、并发 1、重复 1。确认工具调用、验证器和逐题结果均正常，再扩大范围。
3. 对每个 Agent 和两套题库分别验证。禁止公网出口后复测，检查模型服务及镜像访问日志。仅完成安装和题库导入还不足以证明全流程可离线运行。

**部署边界**　当前面向可信操作员，工作区没有用户权限隔离。密钥以明文保存在服务端权限为 0600 的 JSON 文件中。请勿直接开放服务端口或将数据目录加入版本控制。

---

## 上游 Harbor 项目说明

以下保留上游文档。内网平台请使用上面的启动命令。

# Harbor

 [![](https://dcbadge.limes.pink/api/server/https://discord.gg/QVvyhRw5UQ)](https://discord.gg/QVvyhRw5UQ)
[![Docs](https://img.shields.io/badge/Docs-000000?style=for-the-badge&logo=mdbook&color=105864)](https://harborframework.com/docs)
[![Cookbook](https://img.shields.io/badge/Cookbook-000000?style=for-the-badge&logo=mdbook&color=105864)](https://github.com/harbor-framework/harbor-cookbook)
[![DOI](https://zenodo.org/badge/1032170083.svg)](https://doi.org/10.5281/zenodo.20953922)



Harbor is a framework from the creators of [Terminal-Bench](https://www.tbench.ai) for evaluating and optimizing agents and language models. You can use Harbor to:

- Evaluate arbitrary agents like Claude Code, OpenHands, Codex CLI, and more.
- Build and share your own benchmarks and environments.
- Conduct experiments in thousands of environments in parallel through providers like Daytona, Modal, LangSmith, Blaxel, Novita Sandbox, Tensorlake, Runta, Sail, and Thunder Compute.
- Generate rollouts for RL optimization.

Check out the [Harbor Cookbook](https://github.com/harbor-framework/harbor-cookbook) for end-to-end examples and guides.

## Installation

```bash tab="uv"
uv tool install harbor
```
or
```bash tab="pip"
pip install harbor
```


## Example: Running Terminal-Bench-2.0
Harbor is the official harness for [Terminal-Bench-2.0](https://github.com/laude-institute/terminal-bench-2):

```bash 
export ANTHROPIC_API_KEY=<YOUR-KEY> 
harbor run --dataset terminal-bench@2.0 \
   --agent claude-code \
   --model anthropic/claude-opus-5-5 \
   --n-concurrent 4 
```

This will launch the benchmark locally using Docker. To run it on a cloud provider (like Daytona) pass the `--env` flag as below:

```bash 
export ANTHROPIC_API_KEY=<YOUR-KEY> 
export DAYTONA_API_KEY=<YOUR-KEY>
harbor run --dataset terminal-bench@2.0 \
   --agent claude-code \
   --model anthropic/claude-opus-5-5 \
   --n-concurrent 100 \
   --env daytona
```

To see all supported agents, and other options run:

```bash
harbor run --help
```

To explore all supported third party benchmarks (like SWE-Bench and Aider Polyglot) run:

```bash
harbor datasets list
```

To evaluate an agent and model one of these datasets, you can use the following command:

```bash
harbor run -d "<dataset@version>" -m "<model>" -a "<agent>"
```

## Citation

If you use **Harbor** in academic work, please cite it using the “Cite this repository” button on GitHub or the following BibTeX entry:

```bibtex
@software{Harbor_Framework,
author = {{Harbor Framework Team}},
title = {{Harbor: A framework for evaluating and optimizing agents and models in container environments}},
year = {2026},
doi = {10.5281/zenodo.20953922},
url = {https://doi.org/10.5281/zenodo.20953922}
}
```

The DOI above is the **concept DOI**, which always resolves to the latest release and aggregates citations across all versions. To cite a specific version instead, use that version's DOI from the [Zenodo record](https://doi.org/10.5281/zenodo.20953922).
