"use client";
import { useEffect, useState } from "react";
import { apiGet, apiPost } from "@/lib/api";
type Entry = {
  digest: string;
  kind: string;
  period: string;
  actor: string;
  created: string;
};
type Report = {
  local: number;
  external: number;
  repeated?: boolean;
  differences: {
    key: string;
    state: string;
    local?: string;
    external?: string;
  }[];
};
export function Connectors({
  path,
  manage,
}: {
  path: string;
  manage: boolean;
}) {
  const [rows, set] = useState<Entry[]>([]);
  const [result, report] = useState<Report>();
  const [error, fail] = useState("");
  const [busy, wait] = useState(false);
  const [status, checked] = useState("");
  const [kind, select] = useState("erp");
  async function refresh() {
    set(await apiGet(path + "/reconcile", {}, { skipDedupe: true }));
  }
  useEffect(() => {
    refresh().catch(() => fail("历史记录读取失败"));
  }, [path]);
  async function run(fn: () => Promise<void>) {
    wait(true);
    fail("");
    report(undefined);
    try {
      await fn();
    } catch {
      fail("请检查格式、权限和会计期间。");
    } finally {
      wait(false);
    }
  }
  return (
    <fieldset
      disabled={busy}
      className="space-y-3 [&_button]:border [&_button]:rounded-md [&_button]:p-2 [&_select]:bg-muted [&_input]:bg-background [&_input]:border [&_input]:p-2"
    >
      <h2 className="font-semibold">运维与身份连接</h2>
      <p>
        Prometheus 采集路径 <code>/api{path}/metrics</code>
        ，需要系统集成权限。检查连接将访问管理员预设的只读端点。
      </p>
      {manage && (
        <div className="flex gap-2">
          {["grafana", "jira", "zentao", "ldap", "sso"].map((name) => (
            <button
              key={name}
              onClick={() => {
                checked("");
                run(async () => {
                  const r = await apiPost(
                    path + "/integrations/" + name + "/check",
                    {},
                  );
                  checked(name + " · " + r.status);
                });
              }}
            >
              检查 {name}
            </button>
          ))}
        </div>
      )}
      <p role="status">{status}</p>
      <h2 className="font-semibold">财务与资产核对</h2>
      {manage && (
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            const f = Object.fromEntries(new FormData(e.currentTarget));
            run(async () => {
              const rows = String(f.rows)
                .trim()
                .split(/\r?\n/)
                .map((line) => {
                  const parts = line.split("\t");
                  if (parts.length !== (kind === "cmdb" ? 1 : 2)) throw Error();
                  return { key: parts[0], amount: parts[1] };
                });
              report(await apiPost(path + "/reconcile", { ...f, kind, rows }));
              await refresh();
            });
          }}
        >
          <div className="flex gap-3">
            <select
              aria-label="核对来源"
              value={kind}
              onChange={(e) => {
                select(e.target.value);
                report(undefined);
              }}
            >
              <option value="erp">ERP</option>
              <option value="invoice">发票</option>
              <option value="cmdb">CMDB</option>
            </select>
            <input aria-label="核对月份" type="month" name="period" required />
            <select name="provider" key={kind} disabled={kind === "invoice"}>
              <option>aliyun</option>
              <option>aws</option>
              <option>azure</option>
            </select>
            <input
              key={"currency" + kind}
              name="currency"
              defaultValue="CNY"
              pattern="[A-Z]{3}"
              required
              readOnly={kind === "invoice"}
            />
          </div>
          <p>
            按月提交全量清单，最多 5000 行。
            {kind === "cmdb"
              ? "每行一个资源 ID，与账单可见资源比对。"
              : kind === "invoice"
                ? "从表格复制发票号码与金额两列，与登记台账核对。"
                : "从表格复制产品名与账单总额两列，按入账日汇总。"}{" "}
            差异仅供复核，不修改原账。
          </p>
          <textarea
            key={kind}
            aria-label="外部清单"
            className="bg-background border rounded w-full p-2"
            name="rows"
            required
            rows={4}
          />
          <button>核对并留档</button>
        </form>
      )}
      <select
        aria-label="核对历史"
        onChange={(e) => {
          const digest = e.target.value;
          if (digest)
            run(async () =>
              report(await apiGet(path + "/reconcile", { digest })),
            );
        }}
      >
        <option value="">最近 50 次核对</option>
        {rows.map((r) => (
          <option key={r.digest} value={r.digest}>
            {r.kind} · {r.period} · {r.actor} · {r.created}
          </option>
        ))}
      </select>
      {result && (
        <div className="max-h-72 overflow-auto">
          <strong>
            {result.repeated ? "已去重 · " : ""}本地 {result.local} · 外部{" "}
            {result.external} · 差异 {result.differences.length}
          </strong>
          {result.differences.map((r) => (
            <p key={r.key}>
              {r.key} · {r.state} · 本地 {r.local ?? "—"} / 外部{" "}
              {r.external ?? "—"}
            </p>
          ))}
        </div>
      )}
      {error && <p role="alert">{error}</p>}
    </fieldset>
  );
}
