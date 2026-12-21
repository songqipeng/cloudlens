"use client";
import { useState } from "react";
import { apiPost } from "@/lib/api";
import { Sparkles } from "lucide-react";

type Group = { name: string; rows: Record<string, string | number | null>[] };
type Reply = {
  context: {
    day: string;
    months: number;
    product: string;
    instance: string;
    mode: string;
    daily: boolean;
  };
  latest: string;
  start: string;
  end: string;
  notes: string[];
  sections: Group[];
};
const btn =
  "rounded-lg border bg-background px-3 py-2 hover:border-primary disabled:opacity-50";
function Evidence({ group }: { group: Group }) {
  const [size, expand] = useState(12);
  const [filter, change] = useState("");
  const rows = filter
    ? group.rows.filter((r) =>
        Object.values(r).some((v) =>
          String(v ?? "")
            .toLowerCase()
            .includes(filter.toLowerCase()),
        ),
      )
    : group.rows;
  const keys = Object.keys(group.rows[0] || {});
  return (
    <section className="rounded-xl border overflow-hidden min-w-0">
      <h3 className="bg-muted/60 p-3 font-medium">
        {group.name} · {group.rows.length} 条
      </h3>
      {group.rows.length > 12 && (
        <div className="p-2 flex gap-3 items-center">
          <input
            aria-label={"筛选" + group.name}
            className="bg-background border rounded-md px-3 py-2"
            placeholder="筛选实例、条款或状态"
            value={filter}
            onChange={(e) => {
              change(e.target.value);
              expand(12);
            }}
          />
          {filter && <span>匹配 {rows.length} 条</span>}
        </div>
      )}
      {keys.length > 0 && (
        <div className="overflow-auto max-h-96">
          <table className="min-w-full text-left text-sm whitespace-nowrap tabular-nums">
            <thead className="sticky top-0 bg-card text-muted-foreground">
              <tr>
                {keys.map((k) => (
                  <th key={k} className="px-3 py-2">
                    {k}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.slice(0, size).map((r, i) => (
                <tr key={i} className="border-t hover:bg-muted/40">
                  {keys.map((k) => (
                    <td key={k} className="px-3 py-2">
                      {r[k] ?? "—"}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          {size < rows.length && (
            <button
              type="button"
              className="p-3 text-primary"
              onClick={() => expand(size + 50)}
            >
              展开更多
            </button>
          )}
        </div>
      )}
    </section>
  );
}
export function Decisions({ path, audit }: { path: string; audit: boolean }) {
  const [history, save] = useState<{ q: string; context?: Reply["context"] }[]>(
    [],
  );
  const [result, set] = useState<Reply>();
  const [q, type] = useState("");
  const [busy, wait] = useState(false);
  const [error, warn] = useState("");
  const prompts = [
    "最近半年费用",
    "按产品列出实例",
    "本月异常根因",
    ...(audit
      ? ["本月预算", "合同折扣与续签", "经营报告", "目标降本20% 成本预测"]
      : []),
  ];
  async function ask(
    question: string,
    context: Reply["context"] | null | undefined = result?.context,
  ) {
    wait(true);
    warn("");
    try {
      const data = await apiPost<Reply>(path + "/decisions", {
        question,
        context: context ?? undefined,
      });
      set(data);
      save((prev) => [
        ...prev.slice(-9),
        { q: question, context: context ?? undefined },
      ]);
      type("");
    } catch (e) {
      warn(e instanceof Error ? e.message : "查询失败");
    } finally {
      wait(false);
    }
  }
  return (
    <fieldset disabled={busy} className="min-w-0 space-y-5">
      <div className="rounded-2xl border bg-card p-5 space-y-4 shadow-sm">
        <div className="flex gap-2 items-center">
          <Sparkles size={18} className="text-primary" />
          <h2 className="font-semibold">AI 决策中心</h2>
          <span className="text-muted-foreground">
            本组织 · 阿里云 · 本地分析
          </span>
          <button
            className="ml-auto text-primary"
            onClick={() => {
              set(undefined);
              save([]);
              warn("");
              type("");
            }}
          >
            新对话
          </button>
        </div>
        {audit && (
          <p className="text-sm text-muted-foreground">
            预测可输入「目标降本15% 月增长2%
            资源调整-500」按全账号估算，资源调整单位为元/月。
          </p>
        )}
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            void ask(q);
          }}
        >
          <input
            aria-label="决策问题"
            value={q}
            onChange={(e) => type(e.target.value)}
            maxLength={300}
            placeholder="例如 2026 年 12 月 ECS 费用，追问时可输入 实例=i-xxx"
            className="min-w-0 flex-1 rounded-lg border p-3 bg-background"
          />
          <button
            disabled={!q.trim()}
            className="rounded-lg bg-primary px-6 text-primary-foreground disabled:opacity-50"
          >
            {busy ? "分析中…" : "提问"}
          </button>
        </form>
        <div className="flex flex-wrap gap-2">
          {prompts.map((p) => (
            <button className={btn} key={p} onClick={() => ask(p)}>
              {p}
            </button>
          ))}
        </div>
        {history.length > 0 && (
          <div className="flex gap-3 items-center flex-wrap text-sm text-muted-foreground">
            本次对话 · 点击重新查询
            {history.map(({ q, context }, i) => (
              <button
                key={i}
                className="text-primary max-w-64 truncate"
                onClick={() => ask(q, context ?? null)}
              >
                {i + 1}. {q}
              </button>
            ))}
          </div>
        )}
        {error && (
          <p role="alert" className="text-destructive">
            {error}
          </p>
        )}
      </div>
      {result && !error && (
        <div className="space-y-4" key={history.map((h) => h.q).join("|")}>
          <div
            className="rounded-xl border bg-primary/5 p-5 space-y-2"
            aria-live="polite"
          >
            <h3 className="font-semibold break-words">{history.at(-1)?.q}</h3>
            <p className="text-muted-foreground">
              {result.start} 至 {result.end} ·{" "}
              {result.context.product || "全部产品"} ·{" "}
              {result.context.instance || "全部实例"} · 最新核对 {result.latest}
            </p>
            {result.notes.map((line, i) => (
              <p key={i}>{line}</p>
            ))}
          </div>
          {result.sections.map((group, i) => (
            <Evidence key={i} group={group} />
          ))}
        </div>
      )}
    </fieldset>
  );
}
