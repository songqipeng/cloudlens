"use client";
import { useRef, useEffect, useState } from "react";
import { Search, X, ArrowUpRight } from "lucide-react";
import { apiGet } from "@/lib/api";
type Hit = { name: string; url: string; group: string };
export function Command({
  links,
  account,
  base,
  zh,
}: {
  links: Hit[];
  account: string;
  base: string;
  zh: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [q, setQ] = useState(""),
    [idx, select] = useState(0),
    [extra, setExtra] = useState<Hit[]>([]),
    [orgs, setOrgs] = useState<Hit[]>([]),
    [state, status] = useState(""),
    [open, toggle] = useState(false);
  function show() {
    setQ("");
    select(0);
    toggle(true);
    ref.current?.showModal();
    ref.current?.querySelector("input")?.focus();
  }
  useEffect(() => {
    function hot(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        show();
      }
    }
    window.addEventListener("keydown", hot);
    return () => window.removeEventListener("keydown", hot);
  }, []);
  useEffect(() => {
    if (!open) return;
    let live = true;
    apiGet("/enterprise")
      .then((r) => {
        if (live)
          setOrgs(
            (r.orgs || []).map((o: { name: string; id: string }) => ({
              name: o.name,
              url: "/enterprise?org=" + encodeURIComponent(o.id),
              group: zh ? "组织" : "Organization",
            })),
          );
      })
      .catch(() => {});
    return () => {
      live = false;
      setOrgs([]);
    };
  }, [open, zh]);
  const term = q.trim().toLowerCase();
  useEffect(() => {
    setExtra([]);
    status("");
    if (!account || !open || term.length < 2) return;
    let live = true;
    status(zh ? "正在查找已缓存的资源…" : "Searching inventory…");
    const timer = setTimeout(
      () =>
        apiGet("/resources/search/cached", { account, q: term })
          .then((r) => {
            if (live) {
              setExtra(
                r.data.map((x: { name: string; type: string; id: string }) => ({
                  name: [...new Set([x.name, x.id].filter(Boolean))].join(
                    " · ",
                  ),
                  group: x.type.toUpperCase(),
                  url:
                    base +
                    "/resources/" +
                    encodeURIComponent(x.id) +
                    "?type=" +
                    encodeURIComponent(x.type),
                })),
              );
              status("");
            }
          })
          .catch(() => {
            if (live) status(zh ? "资源缓存暂不可查" : "Inventory unavailable");
          }),
      300,
    );
    return () => {
      clearTimeout(timer);
      live = false;
    };
  }, [account, open, term, base, zh]);
  const hits = [...links, ...orgs]
    .filter((i) => (i.name + i.group + i.url).toLowerCase().includes(term))
    .concat(extra);
  const current = Math.min(idx, Math.max(0, hits.length - 1));
  const label = zh ? "搜索页面、组织、资源 ID" : "Find a page, org or resource";
  return (
    <>
      <button className="cl-search" onClick={show}>
        <Search size={15} />
        {label}
        <kbd>⌘ K</kbd>
      </button>
      <dialog
        ref={ref}
        aria-label={label}
        className="cl-dialog"
        onClose={() => toggle(false)}
        onClick={(e) => {
          if (e.target === ref.current) ref.current.close();
        }}
      >
        <div className="p-3">
          <div className="flex items-center gap-3 p-2 border-b">
            <Search size={18} />
            <input
              value={q}
              placeholder={label}
              maxLength={120}
              aria-label={label}
              onChange={(e) => {
                setQ(e.target.value);
                select(0);
              }}
              className="flex-1 outline-none"
              onKeyDown={(e) => {
                if (e.nativeEvent.isComposing) return;
                if (e.key === "Enter") {
                  e.preventDefault();
                  ref.current
                    ?.querySelector<HTMLAnchorElement>('[data-hit="true"]')
                    ?.click();
                }
                if (["ArrowUp", "ArrowDown"].includes(e.key) && hits.length) {
                  e.preventDefault();
                  const next =
                    (current + (e.key === "ArrowDown" ? 1 : -1) + hits.length) %
                    hits.length;
                  select(next);
                  ref.current
                    ?.querySelectorAll("a")
                    [next]?.scrollIntoView({ block: "nearest" });
                }
              }}
            />
            <button
              aria-label={zh ? "关闭" : "Close"}
              className="cl-icon"
              onClick={() => ref.current?.close()}
            >
              <X size={17} />
            </button>
          </div>
          <div className="max-h-[48vh] overflow-auto py-2">
            {hits.map((h, i) => (
              <a
                key={h.url}
                href={h.url}
                data-hit={current === i}
                className="flex items-center rounded-lg gap-3 px-3 py-2.5 text-sm hover:bg-muted data-[hit=true]:bg-accent"
                onClick={() => ref.current?.close()}
              >
                <span className="text-muted-foreground text-xs w-24 shrink-0">
                  {h.group}
                </span>
                <span className="truncate">{h.name}</span>
                <ArrowUpRight size={14} className="ml-auto" />
              </a>
            ))}
          </div>
          <p role="status" className="p-2 text-xs text-muted-foreground">
            {state ||
              (!hits.length
                ? zh
                  ? "未找到匹配项"
                  : "No matches"
                : zh
                  ? "↑ ↓ 选择 · 回车打开 · 资源仅查当前账号缓存，至少两个字符"
                  : "↑ ↓ Select · Enter to open · Cached resources, 2+ characters")}
          </p>
        </div>
      </dialog>
    </>
  );
}
