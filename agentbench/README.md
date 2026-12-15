# AgentBench 内网评测

在仓库根目录运行。使用当前 checkout 的 Harbor 和原生 Viewer，后端位于 agentbench/，前端位于 apps/viewer/app/routes/bench.tsx。上游集成点为 routes.ts 和 navbar.tsx。面向可信的本机操作员，未提供多人认证，请勿直接开放端口。远程访问可通过 SSH 同时转发 8787。

## 准备

需要 Docker、Python 3.12、uv 0.13.5 或更高版本、Bun。构建机准备依赖、任务包及镜像。

```bash
uv sync --frozen --python 3.12
(cd apps/viewer && bun install --frozen-lockfile && bun run build)
mkdir -p agentbench/.local
uv run harbor download terminal-bench@2.0 --registry-path registry.json --export -o agentbench/.local
uv run harbor download swe-bench/swe-bench-verified --export -o agentbench/.local
```

也可将已有两套任务目录分别设为 AGENTBENCH_TB、AGENTBENCH_SWE，每个目录下一级为各题的 task.toml 所在文件夹。全量入口仅在识别到 89 或 500 题时启用，题数检查无法验证版本和内容。SWE 默认取下载时的 latest，正式比较请保留同一份快照。任务文件不包含 Docker 镜像。需单独准备镜像、Agent 安装源、测试依赖、Git 及内网 mirrors。主机代理未必会自动传给沙箱，部署前应禁止公网出口并实际验证。

## 启动

首次启动后，在 AgentBench 中创建工作区或配置 default，填写网关根地址（可带 /v1）、密钥、模型和默认执行参数。没有配置文件时 default 可读取 NEW_API_URL、NEW_API_KEY 和 NEW_API_MODEL。请使用评测专用凭证，不要将密钥写入仓库。可选 AGENTBENCH_ADAPTER 为可导入的 Harbor Agent 类路径，如 company.agent:InternalAgent，默认使用 OpenAI 兼容配置。

```bash
bash agentbench/start.sh
```

在 http://127.0.0.1:8787/bench 选择同一模型和多个 Agent。先选单题验证工具调用。dsh、Codex 使用 /v1，Claude Code 使用根地址。任务由 harbor run -c 执行。默认日志在 agentbench/.local/runs/批次/run.log，结果在 agentbench/.local/jobs。可用 AGENTBENCH_HOME 调整数据根目录。操作员可以在 http://127.0.0.1:8787/ 查看轨迹。退出页面不会取消已提交的任务。

首页按 Agent 汇总有效二值 reward 的通过比例，重复执行逐次计数。无有效分数的已结束执行单列异常。该汇总不等于官方排行榜的 pass@k。定制页面不计算金额，上游 Viewer 和原始日志保留原有字段。

## 工作区与结果

每个工作区的配置存放于 AGENTBENCH_HOME/workspaces/名称.json，默认目录为 agentbench/.local/workspaces。文件以 0600 权限保存明文密钥，仅限受信的单用户主机。更换地址需重新输入密钥，同地址留空保留旧值。配置接口不返回密钥，子进程通过环境变量获取。工作区是配置与筛选单元，无独立用户权限。原生 Jobs 可查看所有工作区的任务。未标记的任务归 default。可设置 AGENTBENCH_HISTORY 指向旧 Harbor jobs 目录，仅在 default 汇总历史结果。

## 同步 Harbor

在开发分支运行 bash agentbench/sync.sh 查看 upstream/main 新提交。工作区干净后运行 bash agentbench/sync.sh --merge 本地合并并测试。不会强推或自动发布。若发生冲突，解决后继续合并或用 git merge --abort 退出。更新后重建 Viewer 并检查两套数据和 Agent 协议。回归命令为 uv run pytest tests/unit/test_agentbench.py。
