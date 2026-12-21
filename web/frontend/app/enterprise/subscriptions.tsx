"use client";
import { useEffect, useState } from "react";
import { apiGet, apiPost } from "@/lib/api";

type Config = {
  topics: string[];
  labels: Record<string, string>;
  floor: number;
  tests: string[];
  pending: {
    topic: string;
    detail: string;
    period: string;
    due: string;
    raised: boolean;
  }[];
};
export function Subscriptions({ path }: { path: string }) {
  const [data, set] = useState<Config>();
  const [busy, wait] = useState(false);
  const [msg, show] = useState("");
  const [ids] = useState(new Map<string, string>());
  async function refresh() {
    set(await apiGet(path + "/subscriptions", {}, { skipDedupe: true }));
  }
  useEffect(() => {
    refresh().catch(() => show("无法读取订阅设置"));
  }, [path]);
  async function run(action: () => Promise<string>) {
    wait(true);
    try {
      show(await action());
      await refresh();
    } catch {
      show("操作失败，请检查绑定账号、权限和配置。");
    } finally {
      wait(false);
    }
  }
  return (
    <fieldset
      disabled={busy}
      className="rounded-xl border p-4 space-y-3 [&_button]:border [&_button]:p-2 [&_button]:rounded-lg"
    >
      <h2 className="font-semibold">组织简报与预警</h2>
      <p>
        使用绑定账号的账单。默认站内通知，外发由服务器启用。提醒 24
        小时未确认将升级给组织管理员。
      </p>
      {data && (
        <>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget);
              run(async () => {
                await apiPost(path + "/subscriptions", {
                  topics: f.getAll("topic"),
                  floor: f.get("floor"),
                });
                return "订阅已保存";
              });
            }}
          >
            <div className="grid grid-cols-4 gap-3 my-3">
              {Object.entries(data.labels).map(([k, label]) => (
                <label key={k}>
                  <input
                    type="checkbox"
                    defaultChecked={data.topics.includes(k)}
                    name="topic"
                    value={k}
                  />{" "}
                  {label}
                </label>
              ))}
            </div>
            <label>
              现金余额预警线 ¥{" "}
              <input
                className="bg-background border p-2"
                type="number"
                required
                min="0"
                step=".01"
                name="floor"
                defaultValue={data.floor}
              />
            </label>{" "}
            <button>保存订阅</button>
          </form>
          {data.pending.map((r) => (
            <div key={r.topic + r.period}>
              {r.detail} · {r.raised ? "已升级" : r.due}{" "}
              <button
                onClick={() =>
                  run(async () => {
                    await apiPost(
                      path + "/ack",
                      {},
                      { topic: r.topic, period: r.period },
                    );
                    return "已确认";
                  })
                }
              >
                确认处理
              </button>
            </div>
          ))}
          {data.tests.map((channel) => (
            <button
              key={channel}
              onClick={() => {
                if (!confirm("向独立测试群实际发送一条测试消息？")) return;
                const request_id =
                  ids.get(channel) || crypto.randomUUID().replaceAll("-", "");
                ids.set(channel, request_id);
                run(async () => {
                  const r = await apiPost(path + "/integrations/test", {
                    channel,
                    request_id,
                  });
                  return r.sent
                    ? "渠道已接受"
                    : "失败，已尝试 " + r.attempts + " / 3 次";
                });
              }}
            >
              测试 {channel}
            </button>
          ))}
        </>
      )}
      {msg && <p role="status">{msg}</p>}
    </fieldset>
  );
}
