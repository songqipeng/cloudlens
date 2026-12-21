"use client";

import { useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Star,
  PanelLeft,
  ChevronDown,
  Calculator,
  Activity,
  BarChart3,
  Bell,
  Building2,
  DollarSign,
  FileText,
  LayoutDashboard,
  LineChart,
  LogOut,
  Percent,
  PieChart,
  Search,
  Server,
  Settings,
  Shield,
  Sparkles,
  Tags,
  TrendingUp,
  Wallet,
  type LucideIcon,
} from "lucide-react";
import { AccountSelector } from "@/components/account-selector";
import { useAccount } from "@/contexts/account-context";
import { useLocale } from "@/contexts/locale-context";
import { useAuth } from "@/contexts/auth-context";

import { Brand, ThemeSwitch } from "./identity";
import { Command } from "./command";
type Entry = [string, string, LucideIcon];

export function DashboardLayout({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const { currentAccount } = useAccount();
  const { t, locale, setLocale } = useLocale();
  const { logout, user } = useAuth();
  const zh = locale === "zh";
  const segment = pathname?.match(/^\/a\/([^/]+)/)?.[1];
  const base = segment
    ? "/a/" + segment
    : currentAccount
      ? "/a/" + encodeURIComponent(currentAccount)
      : "";
  const sections: [string, Entry[]][] = [
    [
      zh ? "管理驾驶舱" : "Overview",
      [
        ["/", t.nav.dashboard, LayoutDashboard],
        [
          "/custom-dashboards",
          zh ? "自定义看板" : "Custom dashboards",
          BarChart3,
        ],
      ],
    ],
    [
      zh ? "成本洞察" : "Cost insights",
      [
        ["/cost", t.nav.costAnalysis, DollarSign],
        ["/cost/explorer", zh ? "成本透视" : "Cost explorer", Search],
        ["/cost/attribution", zh ? "成本归因" : "Cost drivers", Activity],
        ["/cost-trend", zh ? "成本趋势" : "Cost trends", LineChart],
        ["/discounts", t.nav.discountAnalysis, Percent],
        ["/discounts-advanced", zh ? "折扣趋势" : "Discount trends", LineChart],
      ],
    ],
    [
      zh ? "资源中心" : "Resources",
      [
        ["/resources", t.nav.resources, Server],
        ["/virtual-tags", t.nav.virtualTags, Tags],
        ["/security", t.nav.security, Shield],
        ["/alerts", t.nav.alerts, Bell],
      ],
    ],
    [
      zh ? "降本中心" : "Savings",
      [["/optimization", t.nav.optimization, TrendingUp]],
    ],
    [
      zh ? "财务中心" : "Finance",
      [
        [
          "/operations",
          zh ? "经营分析与月结" : "Planning and close",
          Calculator,
        ],
        ["/reports", t.nav.reports, FileText],
        ["/budgets", t.nav.budget, Wallet],
        ["/cost-allocation", t.nav.costAllocation, PieChart],
      ],
    ],
    [
      zh ? "AI 决策中心" : "Intelligence",
      [
        ["/ai-optimizer", t.nav.aiOptimizer, Sparkles],
        ["/enterprise?view=ai", zh ? "决策分析" : "Decision center", Activity],
      ],
    ],
    [
      zh ? "系统管理" : "Administration",
      [
        ["/enterprise", zh ? "企业工作台" : "Enterprise", Building2],
        ["/settings", t.nav.settings, Settings],
      ],
    ],
  ];
  const title = zh ? "主导航" : "Main navigation";

  const groups = sections.map(([group, links]) => ({
    group,
    items: links.map(([path, name, Icon]) => {
      const url = path.startsWith("/enterprise")
        ? path +
          (path.includes("?") ? "&" : "?") +
          "account=" +
          encodeURIComponent(currentAccount || "")
        : path === "/"
          ? base || "/"
          : base + path;
      return {
        path,
        name,
        Icon,
        group,
        url,
        active:
          pathname === url ||
          (["/resources", "/settings", "/custom-dashboards"].includes(path) &&
            pathname.startsWith(url + "/")),
      };
    }),
  }));
  const all = groups.flatMap((g) => g.items);
  const current = all.find((l) => l.active);
  const key = "cl-nav:" + user?.username;
  const [pins, pin] = useState<string[]>([]),
    [folds, fold] = useState<string[]>([]),
    [mini, shrink] = useState(false);
  useEffect(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(key) || "{}");
      if (Array.isArray(saved.pins)) pin(saved.pins);
      if (Array.isArray(saved.folds)) fold(saved.folds);
      shrink(!!saved.mini);
    } catch {}
  }, [key]);
  function save(p = pins, f = folds, m = mini) {
    pin(p);
    fold(f);
    shrink(m);
    try {
      localStorage.setItem(key, JSON.stringify({ pins: p, folds: f, mini: m }));
    } catch {}
  }
  const flip = (list: string[], s: string) =>
    list.includes(s) ? list.filter((k) => k !== s) : [...list, s];
  const pinned = current && pins.includes(current.path);
  const fav = pinned
    ? zh
      ? "取消收藏"
      : "Unpin"
    : zh
      ? "收藏当前页面"
      : "Pin page";
  const collapse = mini
    ? zh
      ? "展开导航"
      : "Expand navigation"
    : zh
      ? "收起导航"
      : "Collapse navigation";
  const navLink = (
    { path, name, url, Icon, active }: (typeof all)[number],
    favorite = false,
  ) => (
    <Link
      key={path}
      prefetch={false}
      href={url}
      title={name}
      aria-label={favorite ? (zh ? "收藏 · " : "Pinned · ") + name : name}
      aria-current={active && !favorite ? "page" : undefined}
    >
      <Icon size={16} />
      {!mini && name}
    </Link>
  );
  return (
    <div className="cl-shell" data-mini={mini}>
      <aside className="cl-rail">
        <div className="cl-logo">
          <Brand />
          {!mini && (
            <button onClick={() => setLocale(zh ? "en" : "zh")}>
              {zh ? "EN" : "中文"}
            </button>
          )}
        </div>
        {!mini && (
          <div className="cl-account">
            <AccountSelector />
          </div>
        )}
        <nav aria-label={title}>
          {!!pins.length && (
            <div>
              <h2>
                <Star size={12} />
                {zh ? "我的收藏" : "Pinned"}
              </h2>
              {all
                .filter((l) => pins.includes(l.path))
                .map((l) => navLink(l, true))}
            </div>
          )}
          {groups.map(({ group, items }) => {
            const id = items[0].path;
            const closed =
              !mini && folds.includes(id) && !items.some((x) => x.active);
            return (
              <div key={group}>
                {!mini && (
                  <button
                    className="cl-group"
                    aria-expanded={!closed}
                    disabled={items.some((x) => x.active)}
                    onClick={() => save(pins, flip(folds, id))}
                  >
                    {group}
                    <ChevronDown
                      size={13}
                      className={closed ? "-rotate-90" : ""}
                    />
                  </button>
                )}
                {!closed && items.map((l) => navLink(l))}
              </div>
            );
          })}
        </nav>
        <button
          className="cl-logout"
          title={zh ? "退出登录" : "Sign Out"}
          onClick={logout}
        >
          <LogOut size={16} />
          {!mini && (
            <>
              {zh ? "退出登录" : "Sign Out"}
              <span>{user?.username}</span>
            </>
          )}
        </button>
      </aside>
      <div className="min-w-0 flex-1">
        <header className="cl-top">
          <button
            title={collapse}
            aria-label={collapse}
            className="cl-icon"
            onClick={() => save(pins, folds, !mini)}
          >
            <PanelLeft size={18} />
          </button>
          {current && (
            <>
              <span className="cl-crumb">{current.group}　/</span>
              <strong>{current.name}</strong>
              <button
                className="cl-icon"
                title={fav}
                aria-label={fav}
                aria-pressed={!!pinned}
                onClick={() => save(flip(pins, current.path))}
              >
                <Star size={16} fill={pinned ? "#f59e0b" : "none"} />
              </button>
            </>
          )}
          {mini && (
            <button
              className="max-w-32 truncate text-muted-foreground"
              title={currentAccount || ""}
              onClick={() => save(pins, folds, false)}
            >
              {currentAccount}
            </button>
          )}
          <Command
            links={all}
            base={base}
            account={currentAccount || ""}
            zh={zh}
          />
          <ThemeSwitch zh={zh} />
          <Link
            className="cl-icon"
            aria-label={zh ? "查看告警" : "View alerts"}
            href={base + "/alerts"}
          >
            <Bell size={17} />
          </Link>
          <div id="cl-assistant" />
        </header>
        <main className="cl-main">{children}</main>
      </div>
    </div>
  );
}
