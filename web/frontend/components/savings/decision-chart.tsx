"use client";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ArrowUpRight } from "lucide-react";
type Point = {
  month: string;
  cost: number | null;
  cash: { net: number | null } | null;
  days: number;
  official: boolean;
};
const fmt = (v: number | null) =>
  v == null
    ? "—"
    : v.toLocaleString("zh-CN", { style: "currency", currency: "CNY" });
export function DecisionChart({
  history,
  zh,
  index,
  select,
  finance,
  root,
}: {
  history: Point[];
  zh: boolean;
  index: number;
  select: (n: number) => void;
  finance: boolean;
  root: string;
}) {
  const rows = history.map((m) => ({
    month: m.month,
    cost: m.cost,
    paid: m.cash?.net ?? null,
  }));
  const cost = zh ? "服务期成本" : "Accrued",
    paid = zh ? "账户净扣款" : "Net debits";
  const first = finance ? "paid" : "cost",
    second = finance ? "cost" : "paid";
  const highlight = rows[index];
  const month = history[index];
  const end =
    month.days > 0
      ? month.month + "-" + String(month.days).padStart(2, "0")
      : "";

  return (
    <section className="cl-panel cl-trend">
      <div className="flex items-center gap-4">
        <h2>{zh ? "近半年成本与付款" : "Cost and cash · 6 months"}</h2>
        <a
          href={root + "/cost/explorer" + (end ? "?end=" + end : "")}
          className="ml-auto text-primary flex items-center gap-1 text-xs"
        >
          {zh ? "成本透视" : "Explore"}
          <ArrowUpRight size={14} />
        </a>
      </div>
      <div className="cl-key">
        <span>{finance ? paid : cost}</span>
        <span>{finance ? cost : paid}</span>
        <small>
          {zh ? "本月为截至当日累计 · 元" : "Current month to date · CNY"}
        </small>
      </div>
      <ResponsiveContainer width="100%" height={168}>
        <ComposedChart
          data={rows}
          margin={{ top: 10, right: 17, left: -4, bottom: 0 }}
          onClick={(s) => {
            const n = Number(s?.activeTooltipIndex);
            if (rows[n]) select(n);
          }}
        >
          <defs>
            <linearGradient id="cl-fill" x1="0" x2="0" y1="0" y2="1">
              <stop offset="0%" stopColor="var(--chart)" stopOpacity=".21" />
              <stop offset="100%" stopColor="var(--chart)" stopOpacity=".01" />
            </linearGradient>
          </defs>
          <CartesianGrid
            vertical={false}
            stroke="var(--border)"
            strokeDasharray="4 4"
          />
          <XAxis dataKey="month" hide padding={{ left: 8, right: 4 }} />
          <YAxis
            axisLine={false}
            tickLine={false}
            width={65}
            tick={{ fill: "var(--muted-foreground)", fontSize: 11 }}
            tickFormatter={(v) => Number(v).toLocaleString("zh-CN")}
          />
          <Tooltip
            isAnimationActive={false}
            filterNull={false}
            content={({ active, label }) => {
              const row = rows.find((x) => x.month === label);
              return active && row ? (
                <div className="cl-panel p-3 text-xs space-y-1">
                  <b>{row.month}</b>
                  <p>
                    {cost}　{fmt(row.cost)}
                  </p>
                  <p>
                    {paid}　{fmt(row.paid)}
                  </p>
                </div>
              ) : null;
            }}
          />
          <Area
            isAnimationActive={false}
            type="linear"
            dataKey={first}
            fill="url(#cl-fill)"
            stroke="var(--chart)"
            strokeWidth={2.6}
            dot={{ r: 3.4, strokeWidth: 2, fill: "var(--card)" }}
          />
          <Line
            isAnimationActive={false}
            type="linear"
            dataKey={second}
            stroke="var(--success)"
            strokeDasharray="6 4"
            strokeWidth={2}
            dot={{ r: 2.5, fill: "var(--card)" }}
          />
        </ComposedChart>
      </ResponsiveContainer>
      <div className="cl-months">
        {rows.map((r, i) => (
          <button
            key={r.month}
            aria-pressed={i === index}
            aria-label={
              r.month + " " + cost + fmt(r.cost) + " " + paid + fmt(r.paid)
            }
            onClick={() => select(i)}
          >
            {r.month.slice(5)}
            {zh ? "月" : ""}
          </button>
        ))}
      </div>
      <div className="cl-caption" aria-live="polite">
        {highlight.month} · {history[index].days} {zh ? "天" : "days"}
        {!history[index].official && (zh ? " · 估算" : " · Est.")}　{cost}{" "}
        <b>{fmt(highlight.cost)}</b>　{paid} <b>{fmt(highlight.paid)}</b>
      </div>
    </section>
  );
}
