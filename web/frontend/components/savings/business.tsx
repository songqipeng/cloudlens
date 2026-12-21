"use client";
import { useState } from "react";

type Value = number | string;
type Binding = { system: string; org: string; owner: string; env: string };
type Asset = {
  key: string;
  product: string;
  instance: string;
  department: string;
  project: string;
  cost: Value;
  binding?: Binding;
  previous?: Binding;
};
export type BusinessData = {
  systems: SystemRow[];
  departments: Department[];
  changes: Change[] | null;
  unknown_saving: Value;
  rev: number;
  actor?: string;
  assets: Asset[];
  before: Value;
  after: Value;
  unassigned: Value;
};
type Save = (path: string, data: Record<string, unknown>) => void;
const num = (n: Value) =>
  Number(n).toLocaleString("zh-CN", { maximumFractionDigits: 4 });
const cash = (v: Value | null | undefined) => (v == null ? "—" : "¥" + num(v));
const input = "w-full min-w-0";
function Resources({
  data,
  locked,
  save,
}: {
  data: BusinessData;
  locked: boolean;
  save: Save;
}) {
  const [q, search] = useState("");
  const [only, filter] = useState(false);
  const [selected, choose] = useState<Asset>();
  const initial = selected?.binding ?? selected?.previous;
  const rows = data.assets.filter(
    (r) =>
      (!only || !r.binding) &&
      [
        r.instance,
        r.product,
        r.department,
        r.project,
        r.binding?.owner,
        r.binding?.system,
        r.binding?.org,
        r.binding?.env,
      ]
        .join(" ")
        .toLowerCase()
        .includes(q.toLowerCase()),
  );
  return (
    <div className="space-y-3">
      <h2>资源归属与公共设施分摊</h2>
      <p>
        沿用部门月结规则。公共资源按分摊去向分别关联业务，未归属部分保留在总成本中。归属按月保存。
      </p>
      <div className="flex gap-4 items-center">
        <input
          placeholder="搜索资源、系统、组织或负责人"
          value={q}
          onChange={(e) => search(e.target.value)}
          className="w-80"
        />
        <label>
          <input
            type="checkbox"
            checked={only}
            onChange={(e) => filter(e.target.checked)}
          />{" "}
          只看未归属
        </label>{" "}
        共 {rows.length} 条
      </div>
      {selected && !locked && (
        <form
          key={selected.key}
          className="p-3 rounded-lg bg-muted items-end"
          onSubmit={(e) => {
            e.preventDefault();
            save("business", {
              rev: data.rev,
              key: selected.key,
              kind: "bindings",
              binding: Object.fromEntries(new FormData(e.currentTarget)),
            });
          }}
        >
          <strong className="w-full break-all">
            {selected.product} · {selected.instance || "无实例编号"} ·{" "}
            {selected.department} / {selected.project}
          </strong>
          {selected.previous && (
            <p className="w-full">
              已预填上月相同实例及分摊去向的归属，确认保存后才计入本月。
            </p>
          )}
          {(["system", "org", "owner"] as const).map((k, i) => (
            <label key={k}>
              {["业务系统", "多级组织（用 / 分层）", "负责人"][i]}
              <input
                name={k}
                required
                maxLength={k === "org" ? 200 : 100}
                className={input}
                defaultValue={
                  initial?.[k] ||
                  (k === "org" && selected.department !== "未分配"
                    ? selected.department
                    : "")
                }
              />
            </label>
          ))}
          <label>
            环境
            <select
              name="env"
              className="block"
              required
              defaultValue={initial?.env || ""}
            >
              <option value="">请选择</option>
              {["生产", "测试", "开发", "其他"].map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
          </label>
          <button className="bg-primary text-primary-foreground">
            保存归属
          </button>
          {selected.binding && (
            <button
              type="button"
              onClick={() =>
                save("business", {
                  rev: data.rev,
                  key: selected.key,
                  kind: "bindings",
                  remove: true,
                })
              }
            >
              解除归属
            </button>
          )}
          <button type="button" onClick={() => choose(undefined)}>
            取消
          </button>
        </form>
      )}
      <div className="max-h-96 overflow-auto">
        <table className="w-full text-left">
          <thead className="sticky top-0 bg-card">
            <tr>
              {[
                "产品 / 实例",
                "部门 / 项目",
                "分摊后成本",
                "系统 / 环境",
                "组织 / 负责人",
                "",
              ].map((h) => (
                <th key={h}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.key} className="border-t">
                <td className="max-w-72 break-all py-2">
                  {r.product} · {r.instance || "无实例编号"}
                </td>
                <td>
                  {r.department} / {r.project}
                </td>
                <td>{cash(r.cost)}</td>
                <td>
                  {r.binding
                    ? r.binding.system + " · " + r.binding.env
                    : "未归属"}
                </td>
                <td>
                  {r.binding ? r.binding.org + " · " + r.binding.owner : "—"}
                </td>
                <td>
                  {!locked && (
                    <button type="button" onClick={() => choose(r)}>
                      {r.previous ? "复核上月归属" : "编辑归属"}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

const labels = {
  api: "API 调用次数",
  orders: "订单数",
  users: "活跃用户数",
  gb: "流量 GB",
  customers: "客户数",
  output: "业务产出金额（元）",
};
type Metrics = Partial<Record<keyof typeof labels, Value | null>> & {
  source?: string;
};
type SystemRow = {
  name: string;
  cost: Value;
  count: number;
  metrics: Metrics;
  units: Record<string, Value | null>;
  multiple: Value | null;
};
function Systems({
  data,
  save,
  locked,
}: {
  data: BusinessData;
  save: Save;
  locked: boolean;
}) {
  const [selected, select] = useState<SystemRow>();
  return (
    <div className="space-y-3">
      <h2>单位业务成本与系统产出</h2>
      <p>
        按系统汇总已归属的服务期成本。五个指标分别使用同一笔费用，不可相加。产出倍数为业务产出金额
        ÷ 云成本，不代表利润。
      </p>
      {selected && !locked && (
        <form
          key={selected.name}
          className="bg-muted p-3 rounded-lg items-end"
          onSubmit={(e) => {
            e.preventDefault();
            const metrics = Object.fromEntries(
              Array.from(new FormData(e.currentTarget)).map(([k, v]) => [
                k,
                v === "" ? null : v,
              ]),
            );
            save("business", {
              kind: "metrics",
              key: selected.name,
              rev: data.rev,
              metrics,
            });
          }}
        >
          <strong className="w-full">
            {selected.name} · 填写本期业务总量，未知留空
          </strong>
          {(Object.keys(labels) as (keyof typeof labels)[]).map((k) => (
            <label className="w-44" key={k}>
              {labels[k]}
              <input
                className={input}
                type="number"
                min="0"
                step={k === "gb" ? "0.000001" : k === "output" ? "0.01" : "1"}
                name={k}
                defaultValue={selected.metrics[k] ?? ""}
              />
            </label>
          ))}
          <label>
            取数依据
            <input
              className={input}
              name="source"
              maxLength={200}
              required
              defaultValue={selected.metrics.source}
            />
          </label>
          <button className="bg-primary text-primary-foreground">
            保存业务量
          </button>
          <button type="button" onClick={() => select(undefined)}>
            取消
          </button>
        </form>
      )}
      {data.systems.length === 0 ? (
        <p>先为下方资源关联业务系统，再录入业务量。</p>
      ) : (
        data.systems.map((s) => (
          <details key={s.name} className="border rounded-lg p-3" open>
            <summary className="cursor-pointer font-medium">
              {s.name} · {s.count} 项资源 · {cash(s.cost)}
            </summary>
            <div className="grid grid-cols-6 gap-2 my-3">
              {(Object.keys(labels) as (keyof typeof labels)[]).map((k, i) => {
                const raw = s.metrics[k],
                  value = s.units[k];
                return (
                  <div key={k} className="p-2 bg-muted rounded-lg">
                    <p>
                      {
                        [
                          "每万次 API",
                          "每千订单",
                          "每活跃用户",
                          "每 GB",
                          "每客户",
                          "产出倍数",
                        ][i]
                      }
                    </p>
                    <strong>
                      {k === "output"
                        ? s.multiple == null
                          ? "无法计算"
                          : num(s.multiple) + " 倍"
                        : value != null
                          ? "¥" +
                            Number(value).toLocaleString("zh-CN", {
                              maximumSignificantDigits: 7,
                            })
                          : raw == null
                            ? "缺少业务量"
                            : "分母为零"}
                    </strong>
                    <p>
                      {labels[k]} · {raw == null ? "—" : num(raw)}
                    </p>
                  </div>
                );
              })}
            </div>
            <span>取数依据 · {s.metrics.source || "未录入"}</span>{" "}
            {!locked && <button onClick={() => select(s)}>编辑业务量</button>}
          </details>
        ))
      )}
    </div>
  );
}

type Department = {
  name: string;
  cost: Value;
  saving: Value | null;
  budget: Value | null;
  execution: Value | null;
};
type Change = {
  name: string;
  status: string;
  growth?: Value | null;
  delta?: Value;
  volumes?: Record<string, Value | null>;
  added: number;
  removed: number;
};
const pct = (n?: Value | null) => (n == null ? "—" : num(n) + "%");
function Departments({
  data,
  save,
  locked,
}: {
  data: BusinessData;
  save: Save;
  locked: boolean;
}) {
  const [depth, set] = useState(1);
  const atLevel = data.departments.filter(
    (d) => d.name.split("/").length === depth,
  );
  const ordered = atLevel.sort(
    (a, b) => Number(b.saving ?? -Infinity) - Number(a.saving ?? -Infinity),
  );
  return (
    <div className="space-y-2">
      <h2>部门预算执行与降本排名</h2>
      <p>
        上级汇总下级成本。按同层级已入账净收益排序，共享实例按各部门成本占比分摊。未能匹配的收益{" "}
        {cash(data.unknown_saving)}，未入账显示为 —。
      </p>
      {data.departments.length > 0 ? (
        <>
          <label>
            组织层级{" "}
            <select value={depth} onChange={(e) => set(Number(e.target.value))}>
              {Array.from(
                new Set(data.departments.map((d) => d.name.split("/").length)),
              )
                .sort((a, b) => a - b)
                .map((n) => (
                  <option key={n} value={n}>
                    第 {n} 级
                  </option>
                ))}
            </select>
          </label>
          <table className="text-left w-full">
            <thead>
              <tr>
                {[
                  "排名",
                  "组织",
                  "已验证降本",
                  "资源成本",
                  "本月预算",
                  "执行率",
                  "",
                ].map((h) => (
                  <th key={h}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {ordered.map((d, i) => (
                <tr key={d.name} className="border-t">
                  <td>{d.saving == null ? "—" : i + 1}</td>
                  <td>{d.name}</td>
                  <td>{cash(d.saving)}</td>
                  <td>{cash(d.cost)}</td>
                  <td>{cash(d.budget)}</td>
                  <td
                    className={
                      Number(d.execution) > 100 ? "text-amber-600" : ""
                    }
                  >
                    {pct(d.execution)}
                  </td>
                  <td>
                    {!locked && (
                      <form
                        className="py-2"
                        onSubmit={(e) => {
                          e.preventDefault();
                          const budget = new FormData(e.currentTarget).get(
                            "budget",
                          );
                          save("business", {
                            rev: data.rev,
                            key: d.name,
                            kind: "budgets",
                            budget,
                          });
                        }}
                      >
                        <input
                          aria-label={d.name + "月预算"}
                          type="number"
                          className="w-32"
                          min="0.01"
                          step="0.01"
                          required
                          name="budget"
                          defaultValue={d.budget ?? ""}
                        />
                        <button>保存预算</button>
                      </form>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      ) : (
        <p>资源归属后将显示组织及预算。</p>
      )}
    </div>
  );
}

export function Business({
  data,
  save,
  locked,
  official,
  through,
}: {
  data?: BusinessData;
  save: Save;
  locked: boolean;
  official: boolean;
  through: string;
}) {
  if (!data)
    return <p>该账期已结账，历史快照未保存业务明细，无法按当前规则重算。</p>;
  return (
    <div className="space-y-6 divide-y [&>div]:pt-3" data-testid="business">
      <header>
        <h2>业务成本与经营分析</h2>
        <p>
          截至 {through} · {official ? "官方摊销" : "服务期估算"} ·{" "}
          {locked ? "已结账，只读" : "未结账"} · 版本 {data.rev} {data.actor}
        </p>
      </header>
      <div className="grid grid-cols-4 gap-3 tabular-nums">
        {[
          ["分摊前成本", cash(data.before)],
          ["分摊后成本", cash(data.after)],
          ["未归属成本", cash(data.unassigned)],
          ["业务系统", data.systems.length],
        ].map(([k, v]) => (
          <div key={k} className="rounded-lg bg-muted p-3">
            {k}
            <strong className="block text-xl">{v}</strong>
          </div>
        ))}
      </div>
      <Resources data={data} save={save} locked={locked} />
      <Systems data={data} save={save} locked={locked} />
      <Departments data={data} save={save} locked={locked} />
      <div className="space-y-2">
        <h2>业务增长与成本异动</h2>
        <p>
          相邻完整月按同一成本口径比较。成本变化达到 20%
          时提示复核，涨幅比任一业务量高至少 10
          个百分点时提示增长偏快。归属变化也会影响资源数量和成本。
        </p>
        {data.changes?.length ? (
          <table className="w-full text-left">
            <thead>
              <tr>
                {[
                  "系统",
                  "变化提示",
                  "成本增减",
                  "成本环比",
                  "资源增 / 减",
                  "API",
                  "订单",
                  "活跃用户",
                  "流量",
                  "客户",
                ].map((k) => (
                  <th key={k}>{k}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.changes.map((r) => (
                <tr key={r.name} className="border-t">
                  <td>{r.name}</td>
                  <td>{r.status}</td>
                  <td>{cash(r.delta)}</td>
                  <td>{pct(r.growth)}</td>
                  <td>
                    +{r.added} / −{r.removed}
                  </td>
                  {["api", "orders", "users", "gb", "customers"].map((k) => (
                    <td key={k}>{pct(r.volumes?.[k])}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p>暂无可比较的完整月份或业务系统。</p>
        )}
      </div>
    </div>
  );
}
