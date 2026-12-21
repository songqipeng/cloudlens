import { useState } from "react";

const dayMs = 86400000;
const iso = (time: number) => new Date(time).toISOString().slice(0, 10);
const yuan = (cents: number) =>
  (cents / 100).toLocaleString("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });

export function compareRenewal(
  start: string,
  pay: string,
  months: number,
  price: string,
  percent: string,
) {
  const origin = Date.parse(start);
  if (
    ![start, pay].every(
      (d) =>
        /^20\d\d-\d\d-\d\d$/.test(d) &&
        Number.isFinite(Date.parse(d)) &&
        iso(Date.parse(d)) === d,
    )
  )
    return;
  if (pay > start || !Number.isInteger(months) || months < 1 || months > 36)
    return;
  if (
    ![price, percent].every(
      (s) => /^\d+(\.\d{1,2})?$/.test(s) && Number(s) > 0,
    ) ||
    Number(percent) > 100 ||
    Number(price) > 100000000
  )
    return;
  const monthly = Math.round(Number(price) * 100);
  const base = monthly * months;
  const total = Math.round((base * Math.round(Number(percent) * 100)) / 10000);
  const date = new Date(origin);
  const boundary = (n: number) =>
    Math.min(
      Date.UTC(
        date.getUTCFullYear(),
        date.getUTCMonth() + n,
        date.getUTCDate(),
      ),
      Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + n + 1, 0),
    );
  const end = boundary(months);
  const rows = new Map<
    string,
    { month: string; cash: number; cost: number; regular: number; days: number }
  >();
  function row(d: string) {
    const month = d.slice(0, 7);
    if (!rows.has(month))
      rows.set(month, { month, cash: 0, cost: 0, regular: 0, days: 0 });
    return rows.get(month)!;
  }
  row(pay).cash = total;
  for (let i = 0; i < months; i++) row(iso(boundary(i))).regular += monthly;
  // Cumulative rounding preserves the exact prepaid total across month boundaries.
  let allocated = 0;
  for (let t = origin; t < end; t += dayMs) {
    const line = row(iso(t));
    const cumulative = Math.round(
      (total * ((t + dayMs - origin) / dayMs)) / ((end - origin) / dayMs),
    );
    line.cost += cumulative - allocated;
    line.days++;
    allocated = cumulative;
  }
  return {
    base,
    total,
    last: iso(end - dayMs),
    rows: Array.from(rows.values()),
  };
}

type Budget = {
  month: string;
  resource: number | string | null;
  cash: number | string | null;
};
export function RenewalComparison({
  today,
  budgets,
}: {
  today: string;
  budgets: Budget[];
}) {
  const [start, setStart] = useState(today);
  const [pay, setPay] = useState(today);
  const [months, setMonths] = useState(12);
  const [price, setPrice] = useState("");
  const [percent, setPercent] = useState("");
  const result = compareRenewal(start, pay, months, price, percent);
  const share = (amount: number, budget: Budget["cash"]) =>
    budget == null
      ? "—"
      : Number(budget) === 0
        ? amount
          ? "超预算"
          : "—"
        : (amount / Number(budget)).toFixed(1) + "%";
  return (
    <>
      <h2>按月续订与一次预付</h2>
      <p className="text-muted-foreground">
        按相同资源和服务期比较。月付按每期起始日扣款，预付按实际服务天数摊销。报价请使用相同税费口径。
      </p>
      <div className="grid grid-cols-5 gap-3 [&_label]:grid [&_label]:gap-2 [&_input]:min-w-0 [&_input]:w-full">
        <label>
          月付报价（元）
          <input
            type="number"
            min="0.01"
            step="0.01"
            placeholder="资源合计月价"
            value={price}
            onChange={(e) => setPrice(e.target.value)}
          />
        </label>
        <label>
          预付应付比例（%）
          <input
            type="number"
            min="0.01"
            max="100"
            step="0.01"
            placeholder="八折填 80"
            value={percent}
            onChange={(e) => setPercent(e.target.value)}
          />
        </label>
        <label>
          服务期（月）
          <input
            type="number"
            min="1"
            max="36"
            value={months || ""}
            onChange={(e) => setMonths(Number(e.target.value))}
          />
        </label>
        <label>
          服务开始日
          <input
            type="date"
            value={start}
            onChange={(e) => setStart(e.target.value)}
          />
        </label>
        <label>
          预付款日
          <input
            type="date"
            max={start}
            value={pay}
            onChange={(e) => setPay(e.target.value)}
          />
        </label>
      </div>
      {!result ? (
        <p role="status">
          {pay > start
            ? "预付款日不能晚于服务开始日。"
            : "请输入有效日期、1 至 36 个整月、正数月价（最高一亿元）和不超过 100% 的正数比例，金额和比例最多两位小数。"}
        </p>
      ) : (
        <>
          <div className="grid grid-cols-3 gap-4" aria-live="polite">
            {[
              ["月付合计", result.base],
              ["一次预付", result.total],
              ["预计节省", result.base - result.total],
            ].map(([name, value]) => (
              <div className="rounded-xl bg-muted p-4" key={name}>
                {name}
                <strong className="block text-xl tabular-nums">
                  ¥{yuan(Number(value))}
                </strong>
              </div>
            ))}
          </div>
          <p>
            服务至 {result.last}（含）。占比按 {budgets[0]?.month.slice(0, 4)}{" "}
            年整月预算计算，未扣除其他开支。缺少预算时显示 —
            。仅列有付款或服务的月份。
          </p>
          <div className="overflow-auto max-h-[460px] border rounded-lg">
            <table className="w-full text-right tabular-nums [&_td]:p-3 [&_th]:p-3">
              <thead className="sticky top-0 bg-muted">
                <tr>
                  {[
                    "月份",
                    "服务天数",
                    "月付扣款",
                    "预付扣款",
                    "预付占付款预算",
                    "预付摊销",
                    "摊销占成本预算",
                  ].map((k) => (
                    <th key={k}>{k}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {result.rows.map((r) => {
                  const b = budgets.find((m) => m.month === r.month);
                  return (
                    <tr key={r.month} className="border-t">
                      <td>{r.month}</td>
                      <td>{r.days}</td>
                      <td>{yuan(r.regular)}</td>
                      <td>{yuan(r.cash)}</td>
                      <td
                        className={
                          b?.cash != null &&
                          r.cash > Math.round(Number(b.cash) * 100)
                            ? "text-amber-700 font-bold"
                            : ""
                        }
                      >
                        {share(r.cash, b?.cash ?? null)}
                      </td>
                      <td>{yuan(r.cost)}</td>
                      <td
                        className={
                          b?.resource != null &&
                          r.cost > Math.round(Number(b.resource) * 100)
                            ? "text-amber-700 font-bold"
                            : ""
                        }
                      >
                        {share(r.cost, b?.resource ?? null)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      )}
      <p className="text-muted-foreground">
        仅供试算，离开标签后重置。不会下单、修改付款计划或计入已验收降本。
      </p>
    </>
  );
}
