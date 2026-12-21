import { ArrowUpRight } from "lucide-react";
import Link from "next/link";

export type Management = {
  through: string;
  accrued: number;
  previous: number | null;
  booked: number;
  carried: number;
  discount: number | null;
  estimated: number;
  confirmed: number;
  unknown: number;
  payments: Record<string, number>;
  paid: number | null;
};

const money = (n: number | null) =>
  n == null
    ? "—"
    : n.toLocaleString("zh-CN", { style: "currency", currency: "CNY" });

export function ManagementCost({
  data,
  finance,
  root,
  zh,
  forecast,
}: {
  data: Management;
  finance: boolean;
  root: string;
  zh: boolean;
  forecast: number | null;
}) {
  const explorer = root + "/cost/explorer?end=" + data.through;
  const cards = finance
    ? [
        [
          zh ? "本月账单净额" : "Billed MTD",
          money(data.booked),
          explorer + "&basis=billed",
        ],

        [
          zh ? "已付续订订单 · 税前" : "Paid renewal orders",
          money(
            Object.keys(data.payments).length
              ? Object.values(data.payments).reduce((a, b) => a + Number(b), 0)
              : null,
          ),
          root + "/operations?tab=2",
        ],
        [
          zh ? "月末账单预测 · 不含未来续订" : "Forecast excl. future renewals",
          money(forecast),
          root + "/budgets",
        ],
      ]
    : [
        [
          zh ? "本月资源成本 · 估算" : "Resource cost · estimate",
          money(data.accrued),
          explorer,
        ],
        [
          zh ? "较上月同期增减" : "Change vs prior month to date",
          (data.previous != null && data.accrued > data.previous ? "+" : "") +
            money(data.previous == null ? null : data.accrued - data.previous),
          explorer,
        ],
        [
          zh ? "本期摊销折扣" : "Allocated invoice discounts",
          money(data.discount),
          explorer,
        ],
      ];
  return (
    <section className="space-y-2 text-sm" data-testid="management-cost">
      <div className="cl-meta">
        <span>
          {zh ? "已核对账单截至" : "Verified through"} {data.through}
        </span>{" "}
        · {zh ? "人民币税前 · 北京时间" : "CNY pretax · China time"}
        <details>
          <summary>{zh ? "口径与订单依据" : "Basis and orders"}</summary>
          {finance ? (
            <div className="rounded-xl border bg-card p-4 space-y-2">
              <strong>
                {zh ? "已核对的续订付款日" : "Verified renewal payment dates"}
              </strong>
              {Object.entries(data.payments).map(([day, value]) => (
                <Link
                  className="flex justify-between border-t pt-2 text-primary"
                  key={day}
                  href={root + "/cost/attribution?day=" + day}
                >
                  <span>{day} ↗</span>
                  <b>{money(value)}</b>
                </Link>
              ))}
              {!Object.keys(data.payments).length && (
                <p>{zh ? "暂无可匹配订单" : "No matching orders available"}</p>
              )}
              <p className="text-muted-foreground">
                {zh
                  ? "仅列已匹配的已付款续订订单，金额为税前订单额，已含在账单中。实际扣款见下方账户现金流水。"
                  : "Matched paid renewals only. Pretax order amounts are already billed. See the account ledger below for debits."}
              </p>
            </div>
          ) : (
            <div className="text-muted-foreground space-y-1">
              <p>
                {zh ? "其中前期订购转入" : "Carried in"} {money(data.carried)} ·{" "}
                {zh ? "已匹配服务期" : "Verified service periods"}{" "}
                {data.confirmed} ·{" "}
                {zh ? "按入账日估算" : "Estimated from bill date"}{" "}
                {data.estimated} · {zh ? "其中期限不明" : "Unknown terms"}{" "}
                {data.unknown}
              </p>
              <p>
                {zh
                  ? "仅含已核对历史。退款按入账日冲减，折扣已反映在成本中。优化净节省按任务确认，可能与折扣重叠，两项不相加。"
                  : "Verified history only. Refunds apply on booking. Discounts are reflected in cost and may overlap confirmed optimization savings. Do not add them."}
              </p>
            </div>
          )}
        </details>
      </div>
      <div className="cl-values">
        {cards.map(([label, value, url]) => (
          <Link key={label} href={url} className="cl-panel">
            <span>
              {label}
              <ArrowUpRight size={15} />
            </span>
            <p className="mt-2">{value}</p>
          </Link>
        ))}
      </div>
    </section>
  );
}
