# AgentBench 内网评测

基于 Harbor 执行引擎的独立评测站点。后端位于 agentbench/，前端入口为 apps/viewer/app/agentbench.tsx，复用上游 UI 组件和样式。仅供受信任的本机操作员使用。远程访问请通过 SSH 转发 8787。

## 准备

需要 Docker、Python 3.12、uv 0.13.5 或更高版本、Bun。构建机准备依赖、任务包及镜像。若通过网页导入，仅需执行前两条构建命令。

```bash
uv sync --frozen --python 3.12
(cd apps/viewer && bun install --frozen-lockfile && bun x vite build --config vite.bench.ts)
mkdir -p agentbench/.local
uv run harbor download terminal-bench@2.0 --registry-path registry.json --export -o agentbench/.local
uv run harbor download swe-bench/swe-bench-verified --export -o agentbench/.local
```

也可将已有两套任务目录分别设为 AGENTBENCH_TB、AGENTBENCH_SWE，每个目录下一级为各题的 task.toml 所在文件夹。全量入口仅在识别到 89 或 500 题时启用，题数检查无法验证版本和内容。SWE 默认取下载时的 latest，正式比较请保留同一份快照。任务文件不包含 Docker 镜像。需单独准备镜像、Agent 安装源、测试依赖、Git 及内网 mirrors。主机代理未必会自动传给沙箱，部署前应禁止公网出口并实际验证。

## 自定义题库

网页「导入题库」支持两种来源。所有工作区共享已导入的题库，导入前请确认任务脚本和 Dockerfile 可信。

- **Git 仓库**　输入 HTTP(S) 仓库地址、分支或提交号及相对目录。版本留空使用 HEAD。请勿在地址内放入凭据。私有仓库需提前为服务账号配置非交互式 Git 认证。内网可使用镜像仓库。[两套公开题库的 Git 地址和固定版本](../README.md#2-选择题库来源)。
- **上传 ZIP**　选择压缩包和可选相对目录。例如任务在 `repo/tasks/problem-a/task.toml`，子目录可填 `repo/tasks`。ZIP 最大 128 MiB，展开后最大 512 MiB、50000 个条目，不接受软链接。Git 导出的任务快照也遵循这些限额。

每题一个目录。最简单的单步任务可参考 [hello-world](../examples/tasks/hello-world)。从仓库根目录运行以下命令即可生成用于测试上传的单题 ZIP。

```bash
git archive --format=zip -o /tmp/demo.zip HEAD examples/tasks/hello-world
```

上传时将子目录设为 `examples/tasks`。Harbor 会校验任务结构。导入成功后，在「新建评测」中选择新题库和全量或单题。验证脚本应输出 0 或 1 的 reward，平台仅汇总有效二值评分。

快照位于 `$AGENTBENCH_HOME/datasets/<名称>/`，其中 `source.json` 记录来源、实际提交号（仅 Git）、子目录和题数。已导入版本不会自动更新。重新导入时使用新名称，不覆盖已完成评测所用的题库。

## 启动

首次启动后，在 AgentBench 中创建工作区或配置 default，填写直连模型服务或兼容网关的基础地址、密钥、模型和默认执行参数。没有配置文件时，default 可读取 `AGENTBENCH_API_URL`、`AGENTBENCH_API_KEY` 和 `AGENTBENCH_MODEL`。旧版环境变量仍可使用。请使用评测专用凭证，不要将密钥写入仓库。可选 AGENTBENCH_ADAPTER 为可导入的 Harbor Agent 类路径，如 company.agent:InternalAgent，默认使用 OpenAI 兼容配置。

```bash
bash agentbench/start.sh
```

在 http://127.0.0.1:8787/bench 选择同一模型和多个 Agent。先选单题验证工具调用。默认按 Agent 适配地址，dsh、Codex 使用 /v1，Claude Code 使用根地址。服务使用自定义路径时可选择「使用填写的地址」，平台会保留版本路径。请填写基础地址，具体请求路径由 Agent 拼接。直连服务需支持所选 Agent 的协议及工具调用。任务由 harbor run -c 执行。默认日志在 agentbench/.local/runs/批次/run.log，结果在 agentbench/.local/jobs。可用 AGENTBENCH_HOME 调整数据根目录。点击评测批次查看逐题结果。退出页面不会取消已提交的任务。

首页按 Agent 汇总有效二值 reward 的通过比例，重复执行逐次计数。无有效分数的已结束执行单列异常。该汇总不等于官方排行榜的 pass@k。定制页面不计算金额，原始日志保留上游字段。

## 工作区与结果

每个工作区的配置存放于 AGENTBENCH_HOME/workspaces/名称.json，默认目录为 agentbench/.local/workspaces。文件以 0600 权限保存明文密钥，仅限受信的单用户主机。更换地址需重新输入密钥，同地址留空保留旧值。配置接口不返回密钥，子进程通过环境变量获取。工作区是配置与筛选单元，无独立用户权限。未标记的任务归 default。可设置 AGENTBENCH_HISTORY 指向旧 Harbor jobs 目录，仅在 default 读取历史结果。

## 同步 Harbor

在开发分支运行 bash agentbench/sync.sh 查看 upstream/main 新提交。工作区干净后运行 bash agentbench/sync.sh --merge 本地合并并测试。不会强推或自动发布。若发生冲突，解决后继续合并或用 git merge --abort 退出。更新后重建 AgentBench 并检查两套数据和 Agent 协议。回归命令为 uv run pytest tests/unit/test_agentbench.py。
