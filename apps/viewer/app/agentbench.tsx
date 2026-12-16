import "./app.css";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider, useTheme } from "next-themes";
import { Toaster } from "sonner";
import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Button } from "~/components/ui/button";
import { Input } from "~/components/ui/input";
import { Badge } from "~/components/ui/badge";
import { Checkbox } from "~/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "~/components/ui/dialog";
import {
  Table,
  TableHeader,
  TableHead,
  TableBody,
  TableRow,
  TableCell,
} from "~/components/ui/table";

type Workspace = {
  name: string;
  api_url: string;
  url_mode: "auto" | "exact";
  ready: boolean;
  model: string;
  parallel: number;
  samples: number;
};
type Options = {
  names: string[];
  current: Workspace;
  datasets: Record<
    string,
    {
      label: string;
      tasks: string[];
      expected: number;
      url?: string;
      commit?: string;
    }
  >;
  agents: Record<string, string>;
};
async function api<T>(path: string, body?: object): Promise<T> {
  const res = await fetch(
    "/bench-api/" + path,
    body
      ? {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-AgentBench": "launch",
          },
          body: JSON.stringify(body),
        }
      : { cache: "no-store" },
  );
  if (!res.ok)
    throw Error(
      (await res.json().catch(() => null))?.detail ||
        "请求失败，请检查服务日志",
    );
  return res.json();
}
const select =
  "block h-9 w-full min-w-0 rounded-md border bg-background px-3 text-sm";
const label = "grid min-w-0 gap-2 text-sm font-medium";
export default function Bench() {
  const [params, set] = useSearchParams();
  const name = params.get("workspace") || "default";
  const query = useQuery({
    queryKey: ["bench", name],
    queryFn: () =>
      api<Options>("options?workspace=" + encodeURIComponent(name)),
    retry: false,
  });
  if (query.error)
    return (
      <div className="p-6">
        {query.error.message}{" "}
        <Link className="underline" to="/bench">
          返回默认工作区
        </Link>
      </div>
    );
  if (!query.data) return <p className="p-6">加载工作区…</p>;
  return (
    <WorkspacePage
      key={name}
      options={query.data}
      change={(next) => {
        if (next === name) void query.refetch();
        else set({ workspace: next });
      }}
    />
  );
}
function WorkspacePage({
  options,
  change,
}: {
  options: Options;
  change: (s: string) => void;
}) {
  const w = options.current;
  const [job, setJob] = useState("");
  const [modal, show] = useState<"create" | "edit" | "run" | null>(null);
  const [dataset, pick] = useState("tb");
  const [agents, choose] = useState(["deepseek-harness"]);
  const [task, setTask] = useState("");
  const [samples, repeat] = useState(w.samples);
  const [saving, busy] = useState(false);
  const [error, fail] = useState("");
  const [search, filter] = useState("");
  const creating = modal === "create";
  const ds = options.datasets[dataset] ?? options.datasets.tb;
  const complete = ds.tasks.length > 0 && ds.tasks.length === ds.expected;
  const rows = useQuery({
    queryKey: ["results", w.name],
    queryFn: () =>
      api<string[][]>("results?workspace=" + encodeURIComponent(w.name)),
    refetchInterval: 10000,
  });
  const visible = rows.data?.filter((row) =>
    row.slice(0, 4).join(" ").toLowerCase().includes(search.toLowerCase()),
  );
  function open(mode: typeof modal) {
    fail("");
    show(mode);
    repeat(w.samples);
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(event.currentTarget));
    busy(true);
    fail("");
    try {
      if (modal === "run") {
        await api("run", {
          ...data,
          workspace: w.name,
          dataset,
          agents,
          task,
          samples,
        });
        toast.success("评测已提交");
        void rows.refetch();
      } else {
        const saved = await api<Workspace>("workspace", {
          ...data,
          name: creating ? data.name : w.name,
          create: creating,
        });
        toast.success("已保存工作区");
        change(saved.name);
      }
      show(null);
    } catch (e) {
      fail((e as Error).message);
    } finally {
      busy(false);
    }
  }
  return (
    <main className="mx-auto max-w-[1500px] min-w-0 space-y-6 px-4 py-6 sm:px-8">
      <Details workspace={w.name} job={job} close={() => setJob("")} />
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="mr-2 text-xl font-semibold tracking-tight">工作区</h1>
        <select
          aria-label="切换工作区"
          className={select + " max-w-52"}
          value={w.name}
          onChange={(e) => change(e.target.value)}
        >
          {options.names.map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
        <Button variant="outline" onClick={() => open("create")}>
          ＋ 新建工作区
        </Button>
        {w.ready && (
          <Button variant="outline" onClick={() => open("edit")}>
            配置
          </Button>
        )}
        <Button
          className="ml-auto"
          onClick={() => open(w.ready ? "run" : "edit")}
        >
          {w.ready ? "＋ 新建评测" : "配置模型服务"}
        </Button>
      </div>
      <div className="flex flex-wrap items-center gap-3 text-sm text-muted-foreground">
        <Badge variant="secondary">
          {w.ready ? "密钥已配置" : "密钥未配置"}
        </Badge>
        <span>{w.api_url || "未设置模型服务地址"}</span>
        <span>·</span>
        <span>{w.model || "未设置默认模型"}</span>
        <span>·</span>
        <span>
          并发 {w.parallel} / 每题 {w.samples} 次
        </span>
      </div>
      <div className="flex items-center justify-between">
        <h2 className="font-semibold">评测题库</h2>
        <DatasetImport />
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        {Object.entries(options.datasets).map(([id, d]) => (
          <div
            key={id}
            className="flex items-center justify-between rounded-lg border p-4 text-sm"
          >
            <div className="min-w-0">
              <div className="truncate font-medium">{d.label}</div>
              {d.url ? (
                <a
                  className="text-xs text-muted-foreground hover:underline"
                  href={d.url.replace(/\.git$/, "")}
                  target="_blank"
                  rel="noreferrer"
                >
                  Git · {d.commit?.slice(0, 8)} ↗
                </a>
              ) : d.url === "" ? (
                <span className="text-xs text-muted-foreground">ZIP 导入</span>
              ) : (
                <a
                  className="text-xs text-muted-foreground hover:underline"
                  href={
                    id === "tb"
                      ? "https://github.com/laude-institute/terminal-bench-2/tree/69671fbaac6d67a7ef0dfec016cc38a64ef7a77c"
                      : "https://github.com/laude-institute/harbor-datasets/tree/86723674f04e4209ac479d0fb75d9d9f44b4377e/datasets/swebench-verified"
                  }
                  target="_blank"
                  rel="noreferrer"
                >
                  GitHub 参考版本 ↗
                </a>
              )}
            </div>
            <Badge variant="outline">
              {d.tasks.length} / {d.expected} 题
            </Badge>
          </div>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-base font-semibold">评测结果</h2>
        <Badge variant="secondary">{visible?.length ?? 0}</Badge>
        <Input
          className="ml-auto max-w-xs"
          placeholder="搜索批次、数据集、模型或 Agent"
          value={search}
          onChange={(e) => filter(e.target.value)}
        />
        <Button variant="outline" onClick={() => void rows.refetch()}>
          刷新
        </Button>
      </div>
      <div className="overflow-hidden rounded-lg border">
        <Table>
          <TableHeader>
            <TableRow>
              {[
                "评测批次",
                "Agent",
                "通过率",
                "异常",
                "进度",
                "数据集",
                "模型",
              ].map((t) => (
                <TableHead key={t} className="px-3">
                  {t}
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {visible?.map((row, i) => (
              <TableRow key={i}>
                {[row[0], row[3], row[5], row[6], row[4], row[1], row[2]].map(
                  (cell, j) => (
                    <TableCell
                      key={j}
                      title={String(cell)}
                      className={
                        "px-3 tabular-nums truncate " +
                        (j === 0
                          ? "max-w-56"
                          : j === 1
                            ? "max-w-36"
                            : j === 2
                              ? "font-semibold"
                              : "max-w-48")
                      }
                    >
                      {j === 0 ? (
                        <button
                          type="button"
                          className="block w-full cursor-pointer truncate text-left font-medium hover:underline"
                          onClick={() => setJob(row[0])}
                        >
                          {cell}
                        </button>
                      ) : j === 1 ? (
                        String(cell).split(":").pop()
                      ) : (
                        cell
                      )}
                    </TableCell>
                  ),
                )}
              </TableRow>
            ))}
            {!visible?.length && (
              <TableRow>
                <TableCell
                  colSpan={7}
                  className="h-32 text-center text-muted-foreground"
                >
                  {rows.error?.message ||
                    (rows.isPending
                      ? "正在读取记录…"
                      : search
                        ? "没有匹配的记录"
                        : "当前工作区暂无评测。新建评测后，结果会在这里自动更新。")}
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>
      <p className="text-xs text-muted-foreground">
        每 10
        秒刷新。通过率只统计有效的二值评分，异常单列。点击批次查看逐题结果。
      </p>
      <Dialog
        open={!!modal}
        onOpenChange={(value) => {
          if (!value && !saving) open(null);
        }}
      >
        <DialogContent className="max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>
              {creating
                ? "新建工作区"
                : modal === "run"
                  ? "新建评测"
                  : "工作区配置"}
            </DialogTitle>
            <DialogDescription>
              {modal === "run"
                ? w.name + " · " + w.api_url
                : "可直连模型服务，也可使用兼容网关。更换地址时需重新填写密钥。"}
            </DialogDescription>
          </DialogHeader>
          <form className="grid gap-4" onSubmit={submit} key={modal}>
            {modal === "run" ? (
              <>
                <label className={label}>
                  数据集
                  <select
                    className={select}
                    value={dataset}
                    onChange={(e) => {
                      pick(e.target.value);
                      setTask("");
                    }}
                  >
                    {Object.entries(options.datasets).map(([id, d]) => (
                      <option key={id} value={id}>
                        {d.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className={label}>
                  任务范围
                  <select
                    className={select}
                    value={task}
                    onChange={(e) => setTask(e.target.value)}
                  >
                    <option disabled={!complete} value="">
                      {complete ? "全部任务" : "数据不全，请选单题"}
                    </option>
                    {ds.tasks.map((t) => (
                      <option key={t}>{t}</option>
                    ))}
                  </select>
                </label>
                <div className="flex flex-wrap gap-4">
                  {Object.entries(options.agents).map(([id, title]) => (
                    <label key={id} className="flex items-center gap-2 text-sm">
                      <Checkbox
                        checked={agents.includes(id)}
                        onCheckedChange={(v) =>
                          choose(
                            v
                              ? [...agents, id]
                              : agents.filter((a) => a !== id),
                          )
                        }
                      />
                      {title}
                    </label>
                  ))}
                </div>
              </>
            ) : (
              <>
                {creating && (
                  <label className={label}>
                    工作区名称
                    <Input name="name" required maxLength={48} />
                  </label>
                )}
                <label className={label}>
                  模型服务地址（Base URL）
                  <Input
                    name="api_url"
                    type="url"
                    required
                    defaultValue={creating ? "" : w.api_url}
                    placeholder="https://api.example.com/v1"
                  />
                </label>
                <label className={label}>
                  地址处理
                  <select
                    name="url_mode"
                    className={select}
                    defaultValue={creating ? "auto" : w.url_mode}
                  >
                    <option value="auto">按 Agent 自动适配 /v1</option>
                    <option value="exact">使用填写的地址，不增减 /v1</option>
                  </select>
                </label>
                <label className={label}>
                  API Key
                  <Input
                    type="password"
                    name="api_key"
                    autoComplete="new-password"
                    required={creating || !w.ready}
                    placeholder={
                      creating || !w.ready ? "输入密钥" : "已配置，留空保持不变"
                    }
                  />
                </label>
              </>
            )}
            <label className={label}>
              模型 ID
              <Input
                name="model"
                required
                defaultValue={creating ? "" : w.model}
              />
            </label>
            <div className="grid grid-cols-2 gap-3">
              <label className={label}>
                并发数
                <Input
                  name="parallel"
                  type="number"
                  min={1}
                  max={16}
                  required
                  defaultValue={creating ? 2 : w.parallel}
                />
              </label>
              <label className={label}>
                每题次数
                <Input
                  type="number"
                  name="samples"
                  min={1}
                  max={10}
                  required
                  defaultValue={creating ? 1 : w.samples}
                  onChange={(e) => repeat(Number(e.target.value))}
                />
              </label>
            </div>
            {modal === "run" && (
              <p className="text-sm">
                预计执行{" "}
                {(task ? 1 : complete ? ds.tasks.length : 0) *
                  agents.length *
                  samples}{" "}
                次
              </p>
            )}
            {error && (
              <p role="alert" className="text-sm text-destructive">
                {error}
              </p>
            )}
            <Button
              disabled={
                saving ||
                (modal === "run" && (!agents.length || (!task && !complete)))
              }
            >
              {modal === "run" ? "开始评测" : "保存工作区"}
            </Button>
          </form>
        </DialogContent>
      </Dialog>
    </main>
  );
}

type Trial = {
  trial: string;
  task: string;
  agent: string;
  state: string;
  error: string;
};
function Details({
  workspace,
  job,
  close,
}: {
  workspace: string;
  job: string;
  close: () => void;
}) {
  const query = useQuery({
    queryKey: ["details", workspace, job],
    enabled: !!job,
    refetchInterval: 10000,
    queryFn: () =>
      api<Trial[]>("details?" + new URLSearchParams({ workspace, job })),
  });
  return (
    <Dialog
      open={!!job}
      onOpenChange={(v) => {
        if (!v) close();
      }}
    >
      <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle>逐题结果</DialogTitle>
          <DialogDescription className="break-all">{job}</DialogDescription>
        </DialogHeader>
        <Table>
          <TableHeader>
            <TableRow>
              {["任务", "Agent", "结果", "异常类型"].map((t) => (
                <TableHead key={t}>{t}</TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {query.data?.map((t) => (
              <TableRow key={t.trial}>
                <TableCell
                  title={t.trial}
                  className="whitespace-normal break-all"
                >
                  {t.task}
                </TableCell>
                <TableCell>{t.agent.split(":").pop()}</TableCell>
                <TableCell>
                  <Badge
                    variant={
                      t.state === "异常"
                        ? "destructive"
                        : t.state === "通过"
                          ? "default"
                          : "outline"
                    }
                  >
                    {t.state}
                  </Badge>
                </TableCell>
                <TableCell>{t.error || "—"}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {!query.data?.length && (
          <p className="text-sm text-muted-foreground">
            {query.error?.message ||
              (query.isPending ? "正在读取…" : "尚未生成逐题结果")}
          </p>
        )}
      </DialogContent>
    </Dialog>
  );
}
function Header() {
  const { resolvedTheme, setTheme } = useTheme();
  const dark = resolvedTheme === "dark";
  return (
    <header className="border-b bg-sidebar">
      <div className="mx-auto max-w-[1500px] flex h-14 items-center gap-3 px-4 sm:px-8">
        <svg viewBox="0 0 32 32" className="size-7" aria-hidden>
          <rect width="32" height="32" rx="6" className="fill-foreground" />
          <path
            className="stroke-background"
            strokeWidth="3"
            d="M8 24v-8m8 8V6m8 18V11"
          />
        </svg>
        <span className="text-lg font-semibold tracking-tight">AgentBench</span>
        <span className="border-l pl-3 text-sm text-muted-foreground">
          统一评测
        </span>
        <Button
          variant="ghost"
          size="sm"
          className="ml-auto"
          onClick={() => setTheme(dark ? "light" : "dark")}
        >
          {dark ? "浅色模式" : "深色模式"}
        </Button>
      </div>
    </header>
  );
}
createRoot(document.getElementById("root")!).render(
  <BrowserRouter>
    <ThemeProvider
      attribute="class"
      defaultTheme="system"
      storageKey="agentbench-theme"
    >
      <QueryClientProvider client={new QueryClient()}>
        <Header />
        <Bench />
        <Toaster theme="system" />
      </QueryClientProvider>
    </ThemeProvider>
  </BrowserRouter>,
);

function DatasetImport() {
  const client = useQueryClient();
  const [visible, show] = useState(false);
  const [mode, choose] = useState("git");
  const [pending, busy] = useState(false);
  const [error, fail] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const params = new URLSearchParams();
    for (const [key, value] of fields)
      if (typeof value === "string" && value.trim())
        params.set(key, value.trim());
    const file = fields.get("file");
    busy(true);
    fail("");
    try {
      const response = await fetch("/bench-api/datasets?" + params, {
        method: "POST",
        headers: { "X-AgentBench": "launch" },
        body: file instanceof File ? file : null,
      });
      const result = await response.json();
      if (!response.ok) throw Error(result.detail || "导入失败");
      await client.invalidateQueries({ queryKey: ["bench"] });
      toast.success(result.id + " 已导入 " + result.count + " 题");
      show(false);
    } catch (e) {
      fail((e as Error).message);
    } finally {
      busy(false);
    }
  }
  return (
    <>
      <Button
        variant="outline"
        size="sm"
        onClick={() => {
          show(true);
          fail("");
        }}
      >
        ＋ 导入题库
      </Button>
      <Dialog
        open={visible}
        onOpenChange={(v) => {
          if (!pending) show(v);
        }}
      >
        <DialogContent className="max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>导入题库</DialogTitle>
            <DialogDescription>
              全部工作区共享。评测会运行题库中的脚本，请仅导入可信来源。
            </DialogDescription>
          </DialogHeader>
          <form className="grid gap-4" onSubmit={submit}>
            <div className="flex gap-2">
              {[
                ["git", "Git 仓库"],
                ["zip", "上传 ZIP"],
              ].map(([key, title]) => (
                <Button
                  type="button"
                  key={key}
                  disabled={pending}
                  variant={mode === key ? "default" : "outline"}
                  onClick={() => {
                    choose(key);
                    fail("");
                  }}
                >
                  {title}
                </Button>
              ))}
            </div>
            <label className={label}>
              题库名称
              <Input
                name="name"
                required
                maxLength={64}
                placeholder="例如 internal-code-v1"
              />
            </label>
            {mode === "git" ? (
              <>
                <label className={label}>
                  仓库地址
                  <Input
                    name="url"
                    required
                    type="url"
                    placeholder="https://git.example.com/team/tasks.git"
                  />
                </label>
                <label className={label}>
                  分支、标签或提交号
                  <Input name="ref" placeholder="默认 HEAD" />
                </label>
              </>
            ) : (
              <label className={label}>
                ZIP 文件 · 最大 128 MiB
                <Input type="file" name="file" required accept=".zip" />
              </label>
            )}
            <label className={label}>
              题库子目录（可选）
              <Input name="subdir" placeholder="例如 datasets/my-tasks" />
            </label>
            <p className="text-xs leading-5 text-muted-foreground">
              每道题放在独立目录中，包含
              task.toml、instruction.md、环境和验证脚本。导入后使用本地快照，同名题库不会被覆盖。
            </p>
            {error && (
              <p role="alert" className="text-sm text-destructive">
                {error}
              </p>
            )}
            <Button disabled={pending}>
              {pending ? "正在导入并校验…" : "确认导入"}
            </Button>
          </form>
        </DialogContent>
      </Dialog>
    </>
  );
}
