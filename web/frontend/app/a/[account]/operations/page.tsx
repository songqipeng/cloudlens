"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useAccount } from "@/contexts/account-context";
import { DashboardLayout } from "@/components/layout/dashboard-layout";
import {
  Execution,
  Contracts,
  RuleHistory,
  type Rule,
  type Change,
  type Version,
} from "@/components/savings/finance-controls";
import { Business, type BusinessData } from "@/components/savings/business";
import { RenewalComparison } from "@/components/savings/renewal-comparison";

import { apiGet, apiPost, apiDownload, apiUploadForm } from "@/lib/api";

type Row = Record<string, React.ReactNode>;
type Amount = number | string;
type Payment = {
  product: string;
  instance: string;
  day: string;
  amount: Amount;
  rev?: number;
};
type BudgetMonth = {
  month: string;
  resource: Amount | null;
  cash: Amount | null;
  cost: Amount | null;
  net: Amount | null;
};
type Saving = { month: string; net: Amount | null; target: Amount | null };
type Projection = {
  months: { month: string; amount: Amount }[];
  model: string;
  tests: number;
  samples: number;
  errors: Record<string, Amount>;
};
type Overview = {
  today: string;
  latest: string;
  periods: string[];
  annual?: {
    rev: number;
    payload: {
      weights: number[];
      cash_weights?: number[];
      resource: Amount;
      cash: Amount;
      growth: Amount;
    };
  };
  history: Saving[];
  queue: Row[];
  months: BudgetMonth[];
  forecast: Projection;
  funds: Projection;
  payments: Payment[];
  archives: string[];
  inventory: {
    name: string;
    checked: string;
    stale: boolean;
    count: number;
    unknown: number;
  }[];
  expiry: {
    renew?: string;
    day: string;
    product: string;
    instance: string;
    source?: string;
  }[];
  versions: Version[];
  ruleChanges: Change[];
  contracts: Row[];
  drafts: string[];
  audit: Row[];
};
type Line = {
  instance: string;
  product: string;
  code: string;
  part: string;
  status: string;
  rate: Amount;
  gross: Amount;
  amount: Amount;
  difference: Amount;
  subject?: string;
  first?: string;
  last?: string;
  decision?: {
    actor: string;
    rev: number;
    payload: { state: string; note: string };
  };
  actions?: string[];
  reason?: string;
};
type Detail = {
  business?: BusinessData;
  route: string;
  period: string;
  through: string;
  days: number;
  details: number;
  complete: boolean;
  locked: boolean;
  actor: string;
  official: boolean;
  cost: Amount;
  net: Amount | null;
  booked: Amount;
  invoiced: Amount | null;
  cash_through?: string;
  usage: { label?: string; volume?: Amount };
  unit_cost?: Amount;
  unit_rev: number;
  invoices: Row[];
  checks?: Row[];
  rules?: Rule[];
  allocation: Record<string, Row[]>;
  accrued_allocation?: Record<string, Row[]>;
  gaap_through?: string;
  model?: {
    day: string;
    expected: number;
    actual: number;
    delta: number;
    tests: number;
    mae: number | null;
  };
  batches?: { day: string; count: number }[];
  rows?: Line[];
};

const labels: Record<string, string> = {
  review: "待复核",
  scope: "条件待核实",
  outside: "未匹配条款",
  within: "符合或更优",
  order: "订购或续订",
  refund: "退款",
  appeared: "本期出现",
  absent: "本期未见",
  usage: "按量或价格变化",
  verified: "已验证",
  verify: "待验收",
  overlap: "同实例重叠",
  candidate: "待处理",
  median: "三月中位数",
  trend: "趋势",
  missing: "样本不足",
};
const ratio = (actual: Amount | null, limit: Amount | null) =>
  actual == null || limit == null
    ? "—"
    : Number(limit) === 0
      ? Number(actual) > 0
        ? "超预算"
        : "—"
      : ((Number(actual) / Number(limit)) * 100).toFixed(1) + "%";
const money = (v: unknown) =>
  v == null
    ? "—"
    : Number(v).toLocaleString("zh-CN", {
        maximumFractionDigits: 4,
        minimumFractionDigits: 2,
      });
const sum = (rows: { amount: Amount }[]) =>
  rows.reduce((a, r) => a + Number(r.amount), 0);
const tabs = [
  "成本与降本",
  "预算与预测",
  "资金与到期",
  "合同核查",
  "部门月结",
  "决策分析",
  "续订试算",
  "业务核算",
];
function Table({ rows, cols }: { rows: Row[]; cols: Record<string, string> }) {
  return rows.length ? (
    <div className="max-h-[460px] overflow-auto rounded-lg border">
      <table className="w-full text-left">
        <thead className="sticky top-0 bg-muted">
          <tr>
            {Object.entries(cols).map(([k, c]) => (
              <th
                className={
                  "whitespace-nowrap px-3 py-3 font-medium " +
                  (k.startsWith("$") ? "text-right" : "")
                }
                key={c}
              >
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr className="border-t hover:bg-muted/40" key={i}>
              {Object.keys(cols).map((k) => (
                <td
                  key={k}
                  className={
                    "p-3 max-w-sm tabular-nums " +
                    (k.startsWith("$")
                      ? "whitespace-nowrap text-right"
                      : "[overflow-wrap:anywhere]")
                  }
                >
                  {k.startsWith("$")
                    ? money(r[k.slice(1)])
                    : ["state", "status", "reason"].includes(k)
                      ? (labels[String(r[k])] ?? r[k])
                      : (r[k] ?? "—")}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  ) : (
    <p className="text-muted-foreground">暂无符合条件的记录</p>
  );
}
export default function Page() {
  const { currentAccount } = useAccount();
  return (
    <DashboardLayout>
      <div className="cl-financial-wrap px-5 pb-24 min-w-0">

        {currentAccount && (
          <Desk key={currentAccount} account={currentAccount} />
        )}
      </div>
    </DashboardLayout>
  );
}
function Desk({ account }: { account: string }) {
  const [year, Y] = useState(new Date().getFullYear()),
    [tab, T] = useState(0),
    [month, M] = useState(""),
    [tick, R] = useState(0);
  useEffect(()=>{
    const n=Number(new URLSearchParams(location.search).get("tab"))
    if(Number.isInteger(n)&&tabs[n])T(n)
  },[])
  function switchTab(n:number){
    const url=new URL(location.href)
    url.searchParams.set("tab",String(n))
    history.replaceState(history.state,"",url)
    T(n);Q("");F("")
  }
  const [summary, S] = useState<Overview>(),
    [detail, D] = useState<Detail>(),
    [msg, F] = useState(""),
    [busy, B] = useState(false);
  const [span, H] = useState("month"),
    [filter, A] = useState("review"),
    [search, Q] = useState(""),
    [balance, C] = useState<{
      cash: Amount;
      checked: string;
      days: Row[];
      first: { day: string; remaining: Amount } | null;
      shortfall: Amount;
    }>();
  const [cashError, setCashError] = useState("");
  const [balanceRev, recheck] = useState(0);
  useEffect(() => {
    let live = true;
    C(undefined);
    setCashError("");
    if (tab === 2)
      apiGet("/operations/balance", { account })
        .then((r) => {
          if (live) C(r);
        })
        .catch((e) => {
          if (live) setCashError(e.message);
        });
    return () => {
      live = false;
    };
  }, [account, tab, tick, balanceRev]);
  const period = month || summary?.periods[0] || "";
  useEffect(() => {
    let live = true;
    S(undefined);
    apiGet("/operations", { account, year })
      .then((r) => {
        if (live) S(r);
      })
      .catch((e) => {
        if (live) F(e.message);
      });
    return () => {
      live = false;
    };
  }, [account, year, tick]);
  const route = ["month", "", "", "audit", "month", "insights", "", "business"][tab];
  useEffect(() => {
    let live = true;
    D(undefined);
    if (route && period)
      apiGet("/operations/" + route, { account, period })
        .then((r) => {
          if (live) D({ ...r, route, period });
        })
        .catch((e) => {
          if (live) F(e.message);
        });
    return () => {
      live = false;
    };
  }, [account, period, route, tick]);
  async function run(action: () => Promise<unknown>) {
    B(true);
    F("");
    try {
      await action();
    } catch (e) {
      F(e instanceof Error ? e.message : "操作失败");
    } finally {
      B(false);
    }
  }
  function save(path: string, data: Record<string, unknown>) {
    void run(async () => {
      await apiPost("/operations/" + path, data, { account, period });
      F("已保存");
      R((n) => n + 1);
    });
  }
  function form(path: string, rev = 0) {
    return (e: FormEvent<HTMLFormElement>) => {
      e.preventDefault();
      const values = Object.fromEntries(new FormData(e.currentTarget));
      save(
        path,
        path === "annual"
          ? {
              ...values,
              rev,
              year,
              cash_weights: String(values.cash_weights || "").trim()
                ? String(values.cash_weights)
                    .trim()
                    .split(/[,， ]+/)
                    .map(Number)
                : null,
              weights: String(values.weights)
                .trim()
                .split(/[,， ]+/)
                .map(Number),
            }
          : { ...values, rev },
      );
    };
  }
  const s = summary,
    d =
      detail?.route === route && detail?.period === period ? detail : undefined;
  const plan = s?.annual?.payload,
    paid = s?.payments.filter((x) => x.day >= s.today) ?? [];
  const shortage = balance?.first;
  const upcoming =
    s?.expiry.filter(
      (x) => Date.parse(x.day) - Date.parse(s.today) <= 30 * 86400000,
    ) || [];
  const contractDue =
    s?.versions?.filter(
      (v) =>
        v.active &&
        v.remaining != null &&
        v.remaining >= 0 &&
        v.remaining <= 90,
    ) || [];
  const audit: Line[] = d?.rows || [],
    terms = search.trim().toLowerCase();
  const changes = audit.filter(
    (r) =>
      !terms ||
      [r.product, r.instance].some(
        (v) => v && terms.includes(String(v).toLowerCase()),
      ) ||
      String(r.instance).toLowerCase().includes(terms),
  );
  const dateQuery = terms.match(
    /(?:(\d{4})[-年])?(\d{1,2})[月-](\d{1,2})(?:日|号|$)/,
  );
  const intent = /付款|扣款|支付/.test(terms)
    ? "net"
    : /成本|摊销/.test(terms)
      ? "cost"
      : /降本|节省/.test(terms)
        ? "save"
        : /折扣|合同/.test(terms)
          ? "audit"
          : "change";
  return (
    <section className="cl-finance text-sm space-y-5 [&_button]:border [&_button]:rounded-lg [&_button]:px-4 [&_button]:py-2 [&_input]:border [&_input]:rounded-lg [&_input]:p-2 [&_input]:bg-background [&_select]:p-2 [&_select]:bg-muted [&_select]:rounded-lg [&_form]:flex [&_form]:flex-wrap [&_form]:gap-3 [&_h2]:font-semibold [&_h2]:text-base">
      <header className="flex items-center gap-4">
        <h1 className="text-2xl font-semibold">经营分析与月结</h1>
        <span>
          {account} · 人民币 · 账单核对至 {s?.latest}
        </span>
        {s && route && (
          <select
            className="ml-auto"
            aria-label="分析月份"
            value={period}
            onChange={(e) => {
              H("month");
              M(e.target.value);
              F("");
            }}
          >
            {s.periods.map((v: string) => (
              <option key={v}>{v}</option>
            ))}
          </select>
        )}
      </header>
      <nav className="cl-tabs" aria-label="财务工作区">
        {tabs.map((t, i) => (
          <button
            disabled={busy}
            key={t}
            aria-pressed={i === tab}
            className="aria-pressed:bg-primary aria-pressed:text-primary-foreground"
            onClick={() => {
              switchTab(i);
            }}
          >
            {t}
          </button>
        ))}
      </nav>
      <div className="cl-guidance">{[
        "按服务期看资源成本，按账单日看入账，按资金流水看扣款。金额单位为元。",
        "分开编制成本预算和资金预算，核对年度拆分与月度执行。",
        "先看资金缺口，再按日期核对计划付款与到期资源。",
        "按分析月份核对合同条款、订单、资金和发票。复杂条款需要人工确认。",
        "核对公共分摊与部门差额后再锁定月份。",
        "从成本和用量变化追溯到业务来源。",
        "试算会影响未来的成本与付款预测，不会创建续订订单。",
        "按业务指标核算单位成本，查看归属与历史分摊。"
      ][tab]}</div>
      {tab === 0 && (upcoming.length > 0 || contractDue.length > 0) && (
        <div className="flex items-center gap-2 bg-muted p-3 rounded-lg">
          <strong>近期提醒</strong>
          {upcoming.length > 0 && (
            <button onClick={() => switchTab(2)}>
              30 天内到期 {upcoming.length} 条 · 查看资金安排
            </button>
          )}
          {contractDue.length > 0 && (
            <button onClick={() => switchTab(3)}>
              90 天内到期合同 {contractDue.length} 份
            </button>
          )}
        </div>
      )}
      {msg && (
        <p role="status" className="bg-muted p-3 break-words">
          {msg}
        </p>
      )}
      {!s || (route && !d) ? (
        !msg && <p>正在核对数据…</p>
      ) : (
        <fieldset
          disabled={busy}
          key={period + ":" + tick + ":" + tab}
          className="p-5 space-y-4 border rounded-xl bg-card min-w-0"
        >
          {tab === 7 && d && <Business data={d.business} locked={d.locked} official={d.official} through={d.through} save={save}/>}
          {tab === 6 && (
            <RenewalComparison today={s.today} budgets={s.months} />
          )}
          {tab === 0 && d && (
            <>
              <h2>
                {period} · 截至 {d.through} · 已核对 {d.days} 天
              </h2>
              <div className="grid grid-cols-4 gap-3">
                {[
                  [d.official ? "官方摊销" : "估算资源成本", d.cost],
                  ["账单净额", d.booked],
                  ["账户净扣款", d.net],
                  [
                    d.usage.label ? "每" + d.usage.label + "成本" : "单位成本",
                    d.unit_cost,
                  ],
                ].map(([k, v],i) => (
                  <div key={k} className="cl-panel p-4">
                    {k}
                    <strong className="block text-xl mt-2" title={money(v)}>{v==null||i===3?money(v):Number(v).toLocaleString("zh-CN",{style:"currency",currency:"CNY"})}</strong>
                  </div>
                ))}
              </div>
              <p>
                扣款流水截至 {d.cash_through || "暂无"}
                。预付订单按服务期摊销，续订当日的扣款可能覆盖多个月。
              </p>
              {!d.locked && (
                <form onSubmit={form("units", d.unit_rev)}>
                  <input
                    name="label"
                    required
                    placeholder="业务单位，如订单"
                    defaultValue={d.usage.label}
                  />
                  <input
                    required
                    name="volume"
                    type="number"
                    min=".0001"
                    step=".0001"
                    placeholder="本月业务量"
                    defaultValue={d.usage.volume}
                  />
                  <button>保存业务量</button>
                </form>
              )}
              <h2>最近六个月降本</h2>
              <Table
                rows={s.history.map((r) => ({
                  ...r,
                  gap:
                    r.net != null && r.target != null
                      ? Number(r.target) - Number(r.net)
                      : null,
                }))}
                cols={{
                  month: "月份",
                  $target: "目标",
                  $net: "已验收净节省",
                  $gap: "距目标",
                }}
              />
              <h2>当前治理优先级 · 同实例建议需排重</h2>
              <Table
                rows={s.queue}
                cols={{
                  title: "任务",
                  instance: "实例",
                  state: "状态",
                  $annual: "预计年节省",
                  $net: "当月验收",
                }}
              />
            </>
          )}
          {tab === 1 && (
            <>
              <h2>
                <select
                  aria-label="预算年度"
                  value={year}
                  onChange={(e) => Y(+e.target.value)}
                >
                  {[-1, 0, 1, 2].map((n) => (
                    <option key={n}>{Number(s.today.slice(0, 4)) + n}</option>
                  ))}
                </select>{" "}
                年度预算 · 按 12 个月权重分配
              </h2>
              <form onSubmit={form("annual", s.annual?.rev)}>
                {[
                  ["resource", "资源预算"],
                  ["cash", "付款预算"],
                  ["growth", "预测月增长 %"],
                ].map(([name, label]) => (
                  <label key={name}>
                    {label}{" "}
                    <input
                      className="w-32"
                      type="number"
                      step=".01"
                      name={name}
                      required
                      defaultValue={
                        plan?.[name as "resource" | "cash" | "growth"] ??
                        (name === "growth" ? 0 : "")
                      }
                    />
                  </label>
                ))}
                <label>
                  成本权重{" "}
                  <input
                    aria-label="月度权重"
                    name="weights"
                    required
                    defaultValue={(plan?.weights || Array(12).fill(1)).join(
                      ",",
                    )}
                  />
                </label>
                <label>
                  付款权重{" "}
                  <input
                    name="cash_weights"
                    aria-label="付款权重"
                    placeholder="留空沿用成本权重"
                    defaultValue={plan?.cash_weights?.join(",") || ""}
                  />
                </label>
                <button>保存年度预算</button>
              </form>
              <p>
                按 1 至 12 月顺序填写 12
                个非负整数，以逗号分隔。可给集中续订月份设置较高的付款权重，成本权重可独立保持均匀。
              </p>
              <Execution months={s.months} />
              <Table
                rows={s.months.map((m) => ({
                  ...m,
                  utilization: ratio(m.cost, m.resource),
                  cashRate: ratio(m.net, m.cash),
                  left:
                    m.cost != null && m.resource != null
                      ? Number(m.resource) - Number(m.cost)
                      : null,
                  remain:
                    m.cash != null && m.net != null
                      ? Number(m.cash) - Number(m.net)
                      : null,
                }))}
                cols={{
                  month: "月份",
                  $resource: "资源预算",
                  $cost: "官方摊销",
                  utilization: "成本执行",
                  $left: "资源结余",
                  $cash: "付款预算",
                  $net: "净扣款",
                  cashRate: "付款执行",
                  $remain: "资金结余",
                }}
              />
              <h2>从下月起滚动预测 · 仅使用连续完整月份</h2>
              {[s.forecast, s.funds].map((f, i) => (
                <p key={i}>
                  {i ? "净扣款" : "资源成本"} · {labels[f.model]} · {f.samples}{" "}
                  个月 · 回测 {f.tests || 0} 期 · 日均加权绝对百分比误差{" "}
                  {money(f.errors[f.model])}%
                </p>
              ))}
              <Table
                rows={[3, 6, 12].map((n) => ({
                  n,
                  c: s.forecast.months.length
                    ? sum(s.forecast.months.slice(0, n))
                    : null,
                  p: s.funds.months.length
                    ? sum(s.funds.months.slice(0, n))
                    : null,
                }))}
                cols={{
                  n: "未来月数",
                  $c: "预计累计成本",
                  $p: "历史趋势预计扣款",
                }}
              />
              <Table
                rows={(s.forecast.months.length
                  ? s.forecast.months
                  : s.funds.months
                ).map((r, i: number) => {
                  const budget = s.months.find((m) => m.month === r.month);
                  const amount = s.forecast.months[i]?.amount;
                  const net = s.funds.months[i]?.amount;
                  const scheduled = sum(
                    paid.filter((x) => x.day.startsWith(r.month)),
                  );
                  return {
                    month: r.month,
                    amount,
                    net,
                    scheduled,
                    warning:
                      [
                        budget?.resource != null &&
                        amount != null &&
                        Number(amount) > Number(budget.resource)
                          ? "成本超预算"
                          : "",
                        budget?.cash != null &&
                        Math.max(scheduled, Number(net || 0)) >
                          Number(budget.cash)
                          ? "付款超预算"
                          : "",
                      ]
                        .filter(Boolean)
                        .join(" · ") || "—",
                  };
                })}
                cols={{
                  month: "月份",
                  $amount: "资源预测",
                  $net: "付款趋势",
                  $scheduled: "已排期付款",
                  warning: "所选年度预警",
                }}
              />
            </>
          )}
          {tab === 2 && (
            <>
              <h2>未来一年确认付款 {money(sum(paid))} 元</h2>
              <button onClick={() => recheck((n) => n + 1)}>
                查询现金余额
              </button>
              {cashError ? (
                <p role="alert">{cashError}，暂无法计算充值缺口。</p>
              ) : !balance ? (
                <p>正在查询账户余额…</p>
              ) : (
                <p>
                  可用现金 {money(balance.cash)} · 已排期资金缺口{" "}
                  {money(balance.shortfall)} 元 · 未含未排期支出 ·{" "}
                  {balance.checked?.slice(0, 19).replace("T", " ")} 北京时间
                </p>
              )}
              {shortage && (
                <p
                  role="alert"
                  className="border-l-4 border-amber-500 p-3 bg-muted"
                >
                  充值提醒 · 请在 {shortage.day} 扣款前至少补足{" "}
                  {money(-Number(shortage.remaining))}{" "}
                  元，覆盖截至该日的已排期付款。
                </p>
              )}
              <form id="payment-plan" onSubmit={form("payment")}>
                <input required name="product" placeholder="产品" />
                <input required name="instance" placeholder="实例 ID" />
                <input required name="day" type="date" min={s.today} />
                <input
                  required
                  name="amount"
                  placeholder="确认付款金额"
                  type="number"
                  step=".01"
                  min=".01"
                />
                <button>登记计划</button>
              </form>
              <Table
                rows={paid.map((x) => ({
                  ...x,
                  action: x.rev ? (
                    <button
                      onClick={() => save("payment", { ...x, void: true })}
                    >
                      取消计划
                    </button>
                  ) : (
                    "续费方案"
                  ),
                }))}
                cols={{
                  day: "付款日",
                  product: "产品",
                  instance: "实例",
                  $amount: "金额",
                  action: "来源或操作",
                }}
              />
              {balance && paid.length > 0 && (
                <Table
                  rows={balance.days || []}
                  cols={{
                    day: "付款日",
                    $total: "当天计划",
                    $remaining: "扣除累计计划后余额",
                  }}
                />
              )}
              <h2>统一付款与到期日历 · 未来一年</h2>
              <button
                onClick={() =>
                  run(async () => {
                    const response = await apiPost(
                      "/operations/expiry",
                      {},
                      { account },
                    );
                    F(
                      response.failed.length
                        ? "部分来源更新失败，保留上次快照：" +
                            response.failed.join("、")
                        : "已更新订阅与资源包",
                    );
                    R((n) => n + 1);
                  })
                }
              >
                刷新云端到期日
              </button>
              {(s.inventory || []).map((i) => (
                <p key={i.name}>
                  {i.name} · {i.checked.slice(0, 16).replace("T", " ")} 北京时间
                  · 可识别 {i.count} 条 · 缺信息或重复 {i.unknown} 条{" "}
                  {i.stale ? " · 快照已过期" : ""}
                </p>
              ))}
              {!s.inventory?.length && <p>未获取云端订阅快照，请刷新。</p>}
              <p>
                到期事件不计入付款金额。订单和摊销推算日期需与资源实际状态核对，未排期金额不计入充值提醒。
              </p>
              <Table
                rows={[
                  ...paid.map((x) => ({
                    ...x,
                    event: "计划付款",
                    source: x.rev ? "手工登记" : "续费方案",
                  })),
                  ...s.expiry.map((x) => ({
                    ...x,
                    event: "资源到期",
                    renew:
                      x.renew === "AutoRenewal"
                        ? "自动续费"
                        : x.renew === "ManualRenewal"
                          ? "手动续费"
                          : x.renew || "—",
                    source: x.source || "订单或摊销推算",
                    action: (
                      <button
                        type="button"
                        onClick={() => {
                          const f = document.getElementById(
                            "payment-plan",
                          ) as HTMLFormElement;
                          for (const name of [
                            "product",
                            "instance",
                            "day",
                          ] as const)
                            (
                              f.elements.namedItem(name) as HTMLInputElement
                            ).value = x[name];
                          const amount = f.elements.namedItem(
                            "amount",
                          ) as HTMLInputElement;
                          amount.value = "";
                          amount.focus();
                        }}
                      >
                        填入计划
                      </button>
                    ),
                  })),
                ].sort((a, b) => a.day.localeCompare(b.day))}
                cols={{
                  day: "日期",
                  event: "事件",
                  product: "产品",
                  instance: "实例",
                  $amount: "付款金额",
                  renew: "续费状态",
                  source: "依据",
                  action: "操作",
                }}
              />
            </>
          )}
          {tab === 3 && (
            <>
              <Contracts versions={s.versions || []} />
              <Reprice
                key={account + period}
                account={account}
                period={period}
              />
              <Table
                rows={s.contracts}
                cols={{
                  start: "合同生效",
                  end: "合同截止",
                  terms: "价格条款数",
                }}
              />
              <p>
                已核对 {d?.days} 天，已同步全产品计费项 {d?.details}{" "}
                天。按人民币订购与按量账单匹配，超出约定金额一分以上列为待复核。缺少分项或适用条款时无法判定。
              </p>
              {audit.some((r) => r.status === "review") && (
                <p className="border-l-4 border-amber-500 p-3 bg-muted">
                  疑似多计{" "}
                  {money(audit.reduce((a, r) => a + Number(r.difference), 0))}{" "}
                  元 · 其中待复核{" "}
                  {money(
                    audit
                      .filter(pendingReview)
                      .reduce((a, r) => a + Number(r.difference), 0),
                  )}{" "}
                  元 · 复核记录不改变账单
                </p>
              )}
              <div className="flex gap-2">
                {["review", "scope", "outside", "within"].map((k) => (
                  <button
                    key={k}
                    aria-pressed={filter === k}
                    className="aria-pressed:bg-muted"
                    onClick={() => A(k)}
                  >
                    {labels[k]} {audit.filter((r) => r.status === k).length}
                  </button>
                ))}
                <input
                  placeholder="搜索产品、实例或计费项"
                  value={search}
                  onChange={(e) => Q(e.target.value)}
                />
              </div>
              <Table
                rows={audit
                  .filter(
                    (r) =>
                      r.status === filter &&
                      [r.instance, r.code, r.product, r.part]
                        .join(" ")
                        .toLowerCase()
                        .includes(terms),
                  )
                  .map((r) => ({
                    ...r,
                    decision: undefined,
                    product: (
                      <div className="min-w-28 max-w-44">
                        <strong className="font-medium">{r.product}</strong>
                        <div className="mt-1 text-xs text-muted-foreground">
                          {r.code}
                        </div>
                      </div>
                    ),
                    instance: (
                      <span className="block min-w-40">
                        {r.instance || "—"}
                      </span>
                    ),
                    part: (
                      <span className="block min-w-24">{r.part || "—"}</span>
                    ),
                    explanation: (
                      <div className="min-w-40">
                        {r.reason}
                        <br />
                        {r.first} 至 {r.last}
                        {r.subject && (
                          <details key={r.subject + "-" + r.decision?.rev}>
                            <summary className="cursor-pointer text-blue-600">
                              {
                                reviewLabels[
                                  r.decision?.payload.state || "pending"
                                ]
                              }{" "}
                              · 复核
                            </summary>
                            {r.decision && (
                              <p>
                                {r.decision.actor} · {r.decision.payload.note}
                              </p>
                            )}
                            <form
                              onSubmit={(e) => {
                                e.preventDefault();
                                save("audit/review", {
                                  ...Object.fromEntries(
                                    new FormData(e.currentTarget),
                                  ),
                                  subject: r.subject,
                                  rev: r.decision?.rev || 0,
                                });
                              }}
                            >
                              <select
                                name="state"
                                aria-label="复核结论"
                                defaultValue={r.decision?.payload.state}
                              >
                                {Object.entries(reviewLabels).map(([k, v]) => (
                                  <option key={k} value={k}>
                                    {v}
                                  </option>
                                ))}
                              </select>
                              <input
                                required
                                name="note"
                                maxLength={300}
                                placeholder="依据或工单号"
                              />
                              <button>保存复核</button>
                            </form>
                          </details>
                        )}
                      </div>
                    ),
                    difference: r.status === "review" ? r.difference : null,
                    pct: r.rate ? money(Number(r.rate) * 100) + "%" : "—",
                    actual: r.gross
                      ? money((100 * Number(r.amount)) / Number(r.gross)) + "%"
                      : "—",
                  }))}
                cols={{
                  product: "产品 / 商品",
                  instance: "实例",
                  part: "计费项",
                  count: "行数",
                  pct: "合同应付",
                  actual: "实际比例",
                  $amount: "应付",
                  $difference: "疑似多计",
                  explanation: "判断依据与复核",
                }}
              />
            </>
          )}
          {tab === 4 && d && (
            <>
              <h2>
                {d.locked ? "已锁定 · " + d.actor : "月结草稿"} · 按账单净额分摊
                · {d.days} 天
              </h2>
              <div className="grid grid-cols-2 gap-3">
                {["department", "project"].map((k, i) => (
                  <Table
                    key={k}
                    rows={d.allocation[k]}
                    cols={{ name: i ? "项目" : "部门", $amount: "入账金额" }}
                  />
                ))}
              </div>
              {d.accrued_allocation && (
                <>
                  <h2>
                    资源成本分摊 · {d.official ? "官方摊销" : "估算摊销"}{" "}
                    {money(d.cost)} 元 · 截至 {d.gaap_through || d.through}
                  </h2>
                  <div className="grid grid-cols-2 gap-3">
                    {["department", "project"].map((k, i) => (
                      <Table
                        key={k}
                        rows={d.accrued_allocation![k]}
                        cols={{
                          name: i ? "项目" : "部门",
                          $amount: "摊销金额",
                        }}
                      />
                    ))}
                  </div>
                </>
              )}
              <RuleHistory
                rules={d.rules || []}
                changes={s.ruleChanges || []}
              />
              <h2>自动对账 · 截至 {d.through}</h2>
              {d.checks ? (
                <Table
                  rows={d.checks}
                  cols={{
                    name: "核对项目",
                    result: "核对结果",
                    $gap: "差额（元）",
                  }}
                />
              ) : (
                <p>历史快照没有逐项核对记录。</p>
              )}
              <p>
                核对已获取的续订、新购、升级订单及同账期流水。按量费用不计入订单匹配。发票按已登记税前金额汇总。
              </p>
              <p>
                账单净额 {money(d.booked)} · 税前开票 {money(d.invoiced)} ·
                未开票差额{" "}
                {money(
                  d.invoiced == null
                    ? null
                    : Number(d.booked) - Number(d.invoiced),
                )}{" "}
                · 净扣款 {money(d.net)}
              </p>
              <Table
                rows={d.invoices.map((x: Row) => ({
                  ...x,
                  op: d.locked ? (
                    "已锁定"
                  ) : (
                    <button
                      onClick={() => save("invoice", { ...x, void: true })}
                    >
                      作废
                    </button>
                  ),
                }))}
                cols={{ number: "发票号码", $amount: "税前金额", op: "操作" }}
              />
              {!d.locked && (
                <InvoiceImport
                  key={account + period}
                  account={account}
                  period={period}
                  through={d.through}
                  onSaved={(msg) => {
                    F(msg);
                    R((n) => n + 1);
                  }}
                />
              )}
              {!d.locked && (
                <form onSubmit={form("invoice")}>
                  <input required name="number" placeholder="发票号码" />
                  <input
                    required
                    name="amount"
                    type="number"
                    step=".01"
                    placeholder="税前金额，红票填负数"
                  />
                  <button>登记发票</button>
                </form>
              )}
              <div className="flex gap-2">
                <select
                  aria-label="报表周期"
                  value={span}
                  onChange={(e) => H(e.target.value)}
                >
                  <option value="month">月报</option>
                  {s.drafts?.includes(period) && (
                    <option value="draft">月初自动留档</option>
                  )}
                  <option value="quarter">季报</option>
                  <option value="year">年报</option>
                  {s.archives?.includes(
                    period.slice(0, 4) +
                      "-Q" +
                      Math.ceil(Number(period.slice(5)) / 3),
                  ) && <option value="quarterArchive">季报自动留档</option>}
                  {s.archives?.includes(period.slice(0, 4)) && (
                    <option value="yearArchive">年报自动留档</option>
                  )}
                </select>
                {["xlsx", "pdf"].map((fmt) => (
                  <button
                    key={fmt}
                    onClick={() =>
                      run(() =>
                        apiDownload(
                          "/operations/report",
                          period + "-" + span + "." + fmt,
                          { account, period, span, fmt },
                        ),
                      )
                    }
                  >
                    下载 {fmt.toUpperCase()}
                  </button>
                ))}
                {!d.locked && d.complete && d.official && d.net != null && (
                  <button
                    className="ml-auto"
                    onClick={() =>
                      confirm(
                        "确认永久锁定 " +
                          account +
                          " " +
                          period +
                          " 的分摊、业务量和发票？",
                      ) && save("close", {})
                    }
                  >
                    锁定账期
                  </button>
                )}
              </div>
              <details>
                <summary>近期变更记录</summary>
                <Table
                  rows={s.audit}
                  cols={{
                    recorded: "时间",
                    actor: "操作人",
                    kind: "类型",
                    subject: "对象",
                    rev: "版本",
                  }}
                />
              </details>
            </>
          )}
          {tab === 5 && d && (
            <>
              <h2>本地决策分析 · {period}</h2>
              <input
                className="w-full"
                placeholder="问本月扣款、资源成本、降本、折扣，或输入产品代码查看变化"
                value={search}
                onChange={(e) => Q(e.target.value)}
              />
              <p className="text-muted-foreground">
                输入日期查看账单日变化，例如“12月16日为什么上涨”。
              </p>
              {dateQuery ? (
                <DailyDrivers
                  key={account + period + dateQuery[0]}
                  account={account}
                  day={[
                    dateQuery[1] || period.slice(0, 4),
                    dateQuery[2].padStart(2, "0"),
                    dateQuery[3].padStart(2, "0"),
                  ].join("-")}
                />
              ) : intent !== "change" ? (
                <Answer
                  key={period + intent}
                  account={account}
                  period={period}
                  intent={intent}
                  history={s.history}
                />
              ) : (
                <>
                  {d.model && (
                    <p>
                      {d.model.day} 按量费用 · 本地模型预期{" "}
                      {money(d.model.expected)} · 实际 {money(d.model.actual)} ·
                      偏差 {money(d.model.delta)} 元 · 前 {d.model.tests}{" "}
                      日回测平均绝对误差 {money(d.model.mae)} 元
                    </p>
                  )}
                  <p>
                    {d.days
                      ? "与上月前 " + d.days + " 天比较，按账单变化绝对值排序。"
                      : "缺少连续可比账单。"}
                  </p>
                  {!terms &&
                    d.batches?.map((b) => (
                      <p key={b.day} className="rounded-lg bg-muted p-3">
                        {b.day} 有 {b.count}{" "}
                        个实例集中产生订购费用。请核对是否批量续订，按服务期判断资源成本变化。
                      </p>
                    ))}
                  {changes.length > 0 && (
                    <p>
                      优先核查 {changes[0].product} · {changes[0].instance}，
                      {changes[0].reason === "order"
                        ? "对照续订订单和服务期，检查是否批量预付。"
                        : "对照用量、规格及单价，确认变化是否符合预期。"}
                    </p>
                  )}
                  <Table
                    rows={changes.map((r) => ({
                      ...r,
                      decision: undefined,
                      linked: r.actions?.join("、") || "—",
                    }))}
                    cols={{
                      product: "产品",
                      instance: "实例",
                      reason: "变化类型",
                      linked: "同期治理任务",
                      $before: "上期",
                      $after: "本期",
                      $delta: "变化",
                    }}
                  />
                </>
              )}
            </>
          )}
        </fieldset>
      )}
    </section>
  );
}
const reviewLabels: Record<string, string> = {
  pending: "待复核",
  confirmed: "确认差异",
  excluded: "已排除",
  refunded: "已返还",
};
const pendingReview = (r: Line) =>
  r.status === "review" &&
  (!r.decision || r.decision.payload.state === "pending");

function DailyDrivers({ account, day }: { account: string; day: string }) {
  const [result, setResult] = useState<{
    delta: number;
    advice: string[];
    rows: Row[];
  }>();
  const [error, setError] = useState("");
  useEffect(() => {
    const timer = setTimeout(
      () =>
        apiGet("/operations/drivers", { account, day })
          .then(setResult)
          .catch((e) => setError(e.message)),
      300,
    );
    return () => clearTimeout(timer);
  }, [account, day]);
  if (!result) return <p>{error || "正在核对订单…"}</p>;
  return (
    <>
      <h2>
        {day} 人民币账单较前日变化 {money(result.delta)} 元
      </h2>
      {result.advice.map((a) => (
        <p key={a}>{a}</p>
      ))}
      <Table
        rows={result.rows}
        cols={{
          product: "产品",
          instance: "实例",
          item: "账单类型",
          $before: "前日",
          $after: "当日",
          $delta: "主要变化（按绝对值取前五）",
        }}
      />
    </>
  );
}

function Answer({
  account,
  period,
  intent,
  history,
}: {
  account: string;
  period: string;
  intent: string;
  history: Row[];
}) {
  const [text, set] = useState("查询中…");
  useEffect(() => {
    if (intent === "save") return;
    apiGet("/operations/" + (intent === "audit" ? "audit" : "month"), {
      account,
      period,
    })
      .then((r) => {
        if (intent === "audit") {
          const rows = r.rows.filter(pendingReview);
          set(
            "待复核 " +
              rows.length +
              " 组，疑似多计 " +
              money(
                rows.reduce(
                  (v: number, x: Line) => v + Number(x.difference),
                  0,
                ),
              ) +
              " 元",
          );
          return;
        }
        set(
          (intent === "net"
            ? "账户净扣款"
            : r.official
              ? "官方摊销"
              : "估算成本") +
            "（元） " +
            money(r[intent]),
        );
      })
      .catch((e) => set(e.message));
  }, [account, period, intent, history]);
  if (intent === "save")
    return (
      <p>
        已验收净节省（元） {money(history.find((x) => x.month === period)?.net)}
      </p>
    );
  return <p>{text}</p>;
}

type PricingPreview = {
  start: string;
  end: string;
  warnings: string[];
  matched: number;
  skipped: number;
  excluded: Amount;
  totals: { old: Amount | null; new: Amount | null; saving: Amount | null };
  rows: (Row & { before: Amount; after: Amount })[];
};
function Reprice({ account, period }: { account: string; period: string }) {
  const [result, set] = useState<PricingPreview>();
  const [loading, busy] = useState(false);
  const [error, fail] = useState("");
  return (
    <details className="rounded-lg border p-4 space-y-3">
      <summary className="font-semibold cursor-pointer">
        用 {period} 账单试算续签 PDF
      </summary>
      <p>
        选择当前账号的阿里云合同。仅在本地服务解析，不保存文件，不切换合同。按原价、规格和期限不变估算，不含优惠叠加、地域例外和返还。
      </p>
      <input
        aria-label="选择续签合同"
        type="file"
        accept=".pdf"
        disabled={loading}
        onChange={async (e) => {
          const file = e.target.files?.[0];
          if (!file) return;
          e.target.value = "";
          set(undefined);
          fail("");
          busy(true);
          const form = new FormData();
          form.append("file", file);
          try {
            set(
              await apiUploadForm<PricingPreview>(
                "/operations/renewal-preview",
                form,
                { account, period },
              ),
            );
          } catch (err) {
            fail(err instanceof Error ? err.message : "解析失败");
          } finally {
            busy(false);
          }
        }}
      />
      {loading && <p role="status">正在核对合同与账单…</p>}
      {error && <p role="alert">{error}</p>}
      {result && (
        <>
          <p>
            报价有效期 {result.start} 至 {result.end} · 可比 {result.matched} 行
            · 排除 {result.skipped} 行（对应账单应付 {money(result.excluded)}{" "}
            元）
          </p>
          {result.warnings?.map((w, i) => (
            <p key={i} className="text-amber-700">
              {w}
            </p>
          ))}
          {result.matched ? (
            <>
              <p className="bg-muted p-3">
                原合同估算 {money(result.totals.old)} 元 · 新报价{" "}
                {money(result.totals.new)} 元 · 预计节省{" "}
                {money(result.totals.saving)} 元（负数为涨价）
              </p>
              <Table
                rows={result.rows.map((r) => ({
                  ...r,
                  before: money(Number(r.before) * 100) + "%",
                  after: money(Number(r.after) * 100) + "%",
                }))}
                cols={{
                  product: "产品",
                  code: "商品",
                  part: "计费项",
                  count: "行数",
                  before: "原应付",
                  after: "新应付",
                  $gross: "可比原价",
                  $saving: "预计节省",
                }}
              />
            </>
          ) : (
            <p>没有双方均可唯一匹配的价格条款，无法估算收益。</p>
          )}
        </>
      )}
    </details>
  );
}

type InvoiceBatch = {
  token: string;
  errors: number;
  added: number;
  skipped: number;
  total: string;
  projected: string | null;
  gap: string | null;
  lines: Row[];
};
function InvoiceImport({
  account,
  period,
  through,
  onSaved,
}: {
  account: string;
  period: string;
  through: string;
  onSaved: (msg: string) => void;
}) {
  const [preview, setPreview] = useState<{ file: File; plan: InvoiceBatch }>();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  async function submit(file: File, confirm?: string) {
    setLoading(true);
    setError("");
    setPreview(undefined);
    const data = new FormData();
    data.append("file", file);
    try {
      const plan = await apiUploadForm<InvoiceBatch>(
        "/operations/invoices/import",
        data,
        confirm ? { account, period, confirm } : { account, period },
      );
      if (confirm)
        onSaved(
          "已导入 " + plan.added + " 张发票，跳过 " + plan.skipped + " 张",
        );
      else setPreview({ file, plan });
    } catch (e) {
      setError(e instanceof Error ? e.message : "发票导入失败");
    } finally {
      setLoading(false);
    }
  }
  const [downloading, download] = useState(false);
  const [onlyErrors, filterErrors] = useState(false);
  async function exportFile(review: boolean) {
    setError("");
    download(true);
    try {
      if (review && preview) {
        const form = new FormData();
        form.append("file", preview.file);
        await apiDownload(
          "/operations/invoices/review",
          "发票核对-" + period + ".xlsx",
          { account, period, token: preview.plan.token },
          form,
        );
      } else
        await apiDownload("/operations/invoices/template", "发票模板.xlsx");
    } catch (e) {
      setError(e instanceof Error ? e.message : "下载失败");
    } finally {
      download(false);
    }
  }
  const plan = preview?.plan;
  return (
    <details className="rounded-lg border p-4 space-y-3">
      <summary className="cursor-pointer font-semibold">
        批量导入发票 · CSV / Excel
      </summary>
      <p>
        仅导入 {account} 的 {period} 发票。支持 UTF-8 CSV 或单工作表 XLSX，最多
        500 行、1 MB。票号按文本填写以保留前导零，红票填负数。
      </p>
      <a
        className="underline mr-4"
        download={"发票模板-" + period + ".csv"}
        href={
          "data:text/csv;charset=utf-8," +
          encodeURIComponent("\uFEFF账号,账期,发票号码,税前金额\r\n")
        }
      >
        下载 CSV 模板
      </a>
      <button
        className="mr-4"
        type="button"
        disabled={loading || downloading}
        onClick={() => exportFile(false)}
      >
        下载 Excel 模板
      </button>
      <input
        aria-label="选择发票 CSV 或 Excel"
        disabled={loading || downloading}
        type="file"
        accept=".csv,text/csv,.xlsx"
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = "";
          if (file) {
            filterErrors(false);
            void submit(file);
          }
        }}
      />
      {loading && <p role="status">正在核对发票…</p>}
      {error && <p role="alert">{error}</p>}
      {preview && plan && (
        <>
          <p>
            {preview.file.name} · 待新增 {plan.added} 张 · 跳过 {plan.skipped}{" "}
            张 · 错误 {plan.errors} 行
          </p>
          {plan.errors ? (
            <p role="alert" className="text-amber-700">
              整批未写入，请修正后重新选择文件。
            </p>
          ) : (
            <p className="bg-muted p-3">
              新增税前净额 {money(plan.total)} 元 · 导入后累计{" "}
              {money(plan.projected)} 元 · 截至 {through} 账单减开票{" "}
              {money(plan.gap)} 元
            </p>
          )}
          <div className="flex items-center gap-4">
            <button
              type="button"
              disabled={downloading || loading}
              onClick={() => exportFile(true)}
            >
              导出核对清单
            </button>
            {!!plan.errors && (
              <label>
                <input
                  type="checkbox"
                  checked={onlyErrors}
                  onChange={(e) => filterErrors(e.target.checked)}
                />{" "}
                只看错误行
              </label>
            )}
          </div>
          <Table
            rows={
              onlyErrors
                ? plan.lines.filter((r) => r.action === "error")
                : plan.lines
            }
            cols={{
              line: "文件行号",
              number: "发票号码",
              $amount: "税前金额",
              reason: "核对结果",
            }}
          />
          <div className="flex gap-3">
            <button
              type="button"
              disabled={!!plan.errors || !plan.added || loading || downloading}
              className="bg-primary text-primary-foreground disabled:opacity-40"
              onClick={() => submit(preview.file, plan.token)}
            >
              确认导入发票
            </button>
            <button type="button" onClick={() => setPreview(undefined)}>
              取消预览
            </button>
          </div>
        </>
      )}
    </details>
  );
}
