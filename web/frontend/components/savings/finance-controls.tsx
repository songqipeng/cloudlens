import { useState } from "react";
type Amount = string | number;
type Month = {
  month: string;
  resource: Amount | null;
  cost: Amount | null;
  cash: Amount | null;
  net: Amount | null;
};
const display = (v: number) =>
  v.toLocaleString("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
const table =
  "w-full text-right tabular-nums [&_td]:p-2 [&_th]:p-2 [&_tr]:border-b [&_thead]:bg-muted";
export function Execution({ months }: { months: Month[] }) {
  function cell(
    group: Month[],
    plan: "resource" | "cash",
    actual: "cost" | "net",
  ) {
    const known = group.filter((m) => m[actual] != null);
    const limit = group.every((m) => m[plan] != null)
      ? group.reduce((n, m) => n + Number(m[plan]), 0)
      : null;
    const amount = known.reduce((n, m) => n + Number(m[actual]), 0);
    return (
      <>
        <td>{limit == null ? "—" : display(limit)}</td>
        <td>
          {known.length ? display(amount) : "—"}{" "}
          <small>
            ({known.length}/{group.length}月)
          </small>
        </td>
        <td
          className={
            limit != null && amount > limit ? "text-amber-700 font-bold" : ""
          }
        >
          {!known.length || limit == null
            ? "—"
            : limit === 0
              ? amount > 0
                ? "超预算"
                : "—"
              : ((amount / limit) * 100).toFixed(1) + "%"}
        </td>
      </>
    );
  }
  return (
    <>
      <h2>年度与季度执行 · 仅累计有完整数据的月份</h2>
      <table className={table}>
        <thead>
          <tr>
            {[
              "期间",
              "成本预算",
              "已摊销",
              "成本执行率",
              "付款预算",
              "净扣款",
              "付款执行率",
            ].map((k) => (
              <th key={k}>{k}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {["全年", "一季度", "二季度", "三季度", "四季度"].map((name, i) => {
            const group = i === 0 ? months : months.slice((i - 1) * 3, i * 3);
            return (
              <tr key={name}>
                <td>{name}</td>
                {cell(group, "resource", "cost")}
                {cell(group, "cash", "net")}
              </tr>
            );
          })}
        </tbody>
      </table>
      <h2>月度执行明细</h2>
    </>
  );
}

type Term = {
  code: string;
  target: string;
  duration: string;
  families: string[];
  rate: Amount;
};
export type Version = {
  active: boolean;
  name: string;
  start: string;
  end: string;
  remaining: number | null;
  terms: Term[];
};
function index(v: Version) {
  const byKey = new Map<string, Set<number>>();
  for (const t of v.terms) {
    const key = JSON.stringify([t.code, t.target, t.duration, t.families]);
    if (!byKey.has(key)) byKey.set(key, new Set());
    byKey.get(key)!.add(Number(t.rate));
  }
  return byKey;
}
export function Contracts({ versions: all }: { versions: Version[] }) {
  const versions = all.filter((v) => v.terms.length > 0);
  const [old, O] = useState(1),
    [next, N] = useState(0),
    [gross, G] = useState("");
  if (!all.length) return null;
  const a = versions[old],
    b = versions[next];
  const left = a ? index(a) : new Map<string, Set<number>>(),
    right = b ? index(b) : new Map<string, Set<number>>();
  const keys = Array.from(new Set([...left.keys(), ...right.keys()]));
  const rate = (v?: Set<number>) =>
    !v ? "无条款" : v.size !== 1 ? "冲突" : display([...v][0] * 100) + "%";
  return (
    <details
      className="rounded-lg border p-4 space-y-3"
      open={all.some(
        (v) =>
          v.active &&
          v.remaining != null &&
          v.remaining >= 0 &&
          v.remaining <= 90,
      )}
    >
      <summary className="cursor-pointer font-semibold">
        合同到期与续签比较 ·{" "}
        {
          all.filter(
            (v) =>
              v.active &&
              v.remaining != null &&
              v.remaining >= 0 &&
              v.remaining <= 90,
          ).length
        }{" "}
        份核查中的合同在 90 天内到期
      </summary>
      {all.map((v, i) => (
        <p key={i}>
          {i + 1}. {v.active ? "【当前核查】" : ""}
          {v.name} · {v.start} 至 {v.end} · {v.terms.length} 条价格条款 ·{" "}
          {v.remaining == null
            ? "日期未知"
            : v.remaining < 0
              ? "已过期"
              : v.remaining === 0
                ? "今日到期"
                : "剩余 " + v.remaining + " 天"}
        </p>
      ))}
      {versions.length < 2 && (
        <p>已保存的可比合同不足两份。可使用下方 PDF 试算新报价。</p>
      )}
      {versions.length > 1 && (
        <>
          <p>
            从已保存版本中选择两份合同。按商品、计费项、期限及规格族完全一致的条款对比。每行单独使用输入的原价试算，不能直接累加。
          </p>
          <div className="flex flex-wrap gap-3">
            {["旧合同", "新合同"].map((label, i) => (
              <label key={label}>
                {label}{" "}
                <select
                  className="max-w-60"
                  value={i ? next : old}
                  onChange={(e) => (i ? N : O)(Number(e.target.value))}
                >
                  {versions.map((v, j) => (
                    <option key={j} value={j}>
                      {j + 1}. {v.name}
                    </option>
                  ))}
                </select>
              </label>
            ))}
            <input
              aria-label="单项原价"
              type="number"
              min="0"
              value={gross}
              onChange={(e) => G(e.target.value)}
              placeholder="单项原价（元）"
            />
          </div>
          {old === next ? (
            <p>请选不同合同</p>
          ) : (
            <div className="max-h-72 overflow-auto">
              <table className={table}>
                <thead>
                  <tr>
                    <th>适用范围</th>
                    <th>旧应付</th>
                    <th>新应付</th>
                    <th>变化</th>
                    <th>预计节省（元）</th>
                  </tr>
                </thead>
                <tbody>
                  {keys.map((k) => {
                    const x = left.get(k),
                      y = right.get(k);
                    const delta =
                      x?.size === 1 && y?.size === 1
                        ? [...x][0] - [...y][0]
                        : null;
                    const [code, target, term, families] = JSON.parse(k);
                    return (
                      <tr key={k}>
                        <td className="text-left">
                          {[code, target, term, families.join("、")]
                            .filter(Boolean)
                            .join(" · ")}
                        </td>
                        <td>{rate(x)}</td>
                        <td>{rate(y)}</td>
                        <td>
                          {!x
                            ? "新增"
                            : !y
                              ? "移除"
                              : delta == null
                                ? "待核实"
                                : delta > 0
                                  ? "降价"
                                  : delta < 0
                                    ? "涨价"
                                    : "不变"}
                        </td>
                        <td>
                          {delta != null && Number(gross) > 0
                            ? display(Number(gross) * delta)
                            : "—"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </details>
  );
}

export type Change = {
  version: number;
  recorded: string;
  actor: string;
  action: string;
  rule_data: Rule;
};
export type Rule = {
  field_name: string;
  source_value: string;
  targets: { department: string; project: string; percent: number }[];
};
function describe(r: Rule) {
  return (
    r.field_name +
    " · " +
    r.source_value +
    " → " +
    r.targets
      .map((t) => t.department + "/" + t.project + " " + t.percent + "%")
      .join("、")
  );
}
export function RuleHistory({
  rules,
  changes,
}: {
  rules: Rule[];
  changes: Change[];
}) {
  return (
    <details className="border p-3 rounded-lg">
      <summary className="cursor-pointer">
        本期分摊规则（{rules.length}）与历史版本
      </summary>
      {rules.map((r, i) => (
        <p key={i}>{describe(r)}</p>
      ))}
      <h3 className="font-semibold mt-3">
        账号最近 100 次规则变更 · 从开启记录起
      </h3>
      {!changes.length && <p>暂无变更记录</p>}
      {changes.map((c) => (
        <p key={c.version}>
          #{c.version} · {c.recorded} · {c.actor} ·{" "}
          {c.action === "add" ? "新增" : "移除"} · {describe(c.rule_data)}
        </p>
      ))}
    </details>
  );
}
