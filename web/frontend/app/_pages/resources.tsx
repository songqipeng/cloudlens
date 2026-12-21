"use client";

import { useEffect, useState, useRef } from "react";
import { Table, TableColumn } from "@/components/ui/table";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { StatusBadge } from "@/components/ui/badge";
import Link from "next/link";
import { useAuth } from "@/contexts/auth-context";
import { DashboardLayout } from "@/components/layout/dashboard-layout";
import { useAccount } from "@/contexts/account-context";
import { useLocale } from "@/contexts/locale-context";
import { apiGet, apiDownload } from "@/lib/api";
import { RabbitLoading } from "@/components/loading";
import { SmartLoadingProgress } from "@/components/loading-progress";
import { Download, Filter, X } from "lucide-react";

interface Resource {
  id: string;
  name: string;
  type: string;
  status: string;
  region: string;
  spec: string;
  cost: number;
  tags: Record<string, string>;
  created_time: string | null;
  vpc_id?: string | null;
}

export default function ResourcesPage() {
  const { currentAccount } = useAccount();
  const { user } = useAuth();
  const key =
    "cl-resources:" + JSON.stringify([user?.username, currentAccount]);
  return <Inventory key={key} storage={key} />;
}
function Inventory({ storage }: { storage: string }) {
  const [saved] = useState(() => {
    try {
      return JSON.parse(sessionStorage.getItem(storage) || "{}") || {};
    } catch {
      return {};
    }
  });
  const [selected, choose] = useState<Resource>();
  const [failure, fail] = useState(false);
  const [facets, setFacets] = useState<{ region: string[]; status: string[] }>({
    region: [],
    status: [],
  });
  const [sort, order] = useState<{ key: string; direction: "asc" | "desc" }|undefined>(saved.sort);

  const { currentAccount } = useAccount();
  const { t, locale } = useLocale();
  const zh = locale === "zh";
  const [resources, setResources] = useState<Resource[]>([]);
  const [loading, setLoading] = useState(true);
  const [resourceType, setResourceType] = useState<string>(
    saved.resourceType || "ecs",
  );
  const [page, setPage] = useState<number>(saved.page || 1);
  const pageSize = 20;
  const [total, setTotal] = useState(0);
  const [totalPages, setTotalPages] = useState(0);
  const [search, setSearch] = useState<string>(saved.search || "");
  const [statusFilter, setStatusFilter] = useState<string>(
    saved.statusFilter || "all",
  );
  const [regionFilter, setRegionFilter] = useState<string>(
    saved.regionFilter || "all",
  );
  const [showFilters, setShowFilters] = useState(
    statusFilter !== "all" || regionFilter !== "all",
  );
  const [exporting, setExporting] = useState(false);
  const loadingStartTime = useRef<number | null>(null);

  useEffect(() => {
    if (!currentAccount) {
      setLoading(false);
      return;
    }
    try {
      sessionStorage.setItem(
        storage,
        JSON.stringify({
          resourceType,
          sort,
          search,
          page,
          statusFilter,
          regionFilter,
        }),
      );
    } catch {}
    let active = true;
    setLoading(true);
    fail(false);
    loadingStartTime.current = Date.now();
    const timer = setTimeout(
      async () => {
        try {
          const params: Record<string, string> = {
            type: resourceType,
            account: currentAccount,
            page: String(page),
            pageSize: String(pageSize),
          };
          if (search.trim()) params.filter = search.trim();
          if (statusFilter !== "all") params.status = statusFilter;
          if (regionFilter !== "all") params.region = regionFilter;
          if (sort) {
            params.sortBy = sort.key;
            params.sortOrder = sort.direction;
          }
          const data = await apiGet("/resources", params);
          if (!active) return;
          if (!data.success) throw Error();
          setResources(data.data || []);
          setFacets(data.facets || { region: [], status: [] });
          setTotal(data.pagination?.total ?? data.data?.length ?? 0);
          const count = data.pagination?.totalPages ?? 1;
          setTotalPages(Math.max(1, count));
          if (page > Math.max(1, count)) setPage(1);
        } catch {
          if (active) {
            fail(true);
            setResources([]);
            setTotal(0);
            setTotalPages(1);
          }
        } finally {
          if (active) {
            setLoading(false);
            loadingStartTime.current = null;
          }
        }
      },
      search ? 280 : 0,
    );
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [
    currentAccount,
    page,
    resourceType,
    regionFilter,
    statusFilter,
    search,
    sort,
    storage,
  ]);

  const columns: TableColumn<Resource>[] = [
    {
      key: "name",
      label: t.resources.nameId,
      sortable: true,
      render: (value, row) => {
        const displayName =
          row.name && row.name !== "-" ? row.name : row.id || "-";
        const displayId = row.id || "-";
        return (
          <div>
            <div className="font-medium" title={displayName}>{displayName}</div>
            {displayId !== displayName && (
              <div className="text-xs text-muted-foreground font-mono">
                {displayId}
              </div>
            )}
          </div>
        );
      },
    },
    {
      key: "type",
      label: t.resources.type,
      render: (value) => {
        const m: Record<string, string> = {
          ecs: "ECS",
          rds: "RDS",
          redis: "Redis",
          vpc: "VPC",
          slb: "SLB",
          nat: "NAT",
          eip: "EIP",
          oss: "OSS",
          disk: "Disk",
          snapshot: "Snapshot",
        };
        return m[String(value)] || String(value).toUpperCase();
      },
    },
    {
      key: "status",
      label: t.resources.status,
      sortable: true,
      render: (value) => <StatusBadge status={value} />,
    },
    {
      key: "region",
      label: t.resources.region,
      sortable: true,
    },
    {
      key: "spec",
      label: t.resources.spec,
    },
    {
      key: "cost",
      label: t.resources.monthlyCost,
      sortable: true,
      render: (value) => {
        const numValue = typeof value === "number" ? value : Number(value) || 0;
        return value == null
          ? "—"
          : numValue.toLocaleString("zh-CN", {
              style: "currency",
              currency: "CNY",
            });
      },
    },
  ];
  const uniqueRegions = facets.region;
  const uniqueStatuses = facets.status;
  const filteredResources = resources;

  const handleExport = async (format: "csv" | "excel") => {
    if (!currentAccount) return;

    setExporting(true);
    try {
      const params = new URLSearchParams({
        type: resourceType,
        format: format,
        account: currentAccount,
      });

      if (search) params.append("filter", search);
      if (statusFilter !== "all") params.append("status", statusFilter);
      if (regionFilter !== "all") params.append("region", regionFilter);

      await apiDownload(
        "/resources/export",
        "resources-" + resourceType + (format === "csv" ? ".csv" : ".xlsx"),
        Object.fromEntries(params),
      );
    } catch (e) {
      console.error("导出失败:", e);
      alert("导出失败，请稍后重试");
    } finally {
      setExporting(false);
    }
  };

  return (
    <DashboardLayout>
      {selected && (
        <ResourceDrawer
          account={currentAccount || ""}
          row={selected}
          kind={resourceType}
          close={() => choose(undefined)}
          zh={zh}
        />
      )}
      <div className="cl-resource p-3 sm:p-6 md:p-8 max-w-[1600px] mx-auto space-y-6">
        <div className="flex flex-wrap gap-3 items-center justify-between">
          <div>
            <h2 className="text-3xl font-bold tracking-tight">
              {t.resources.title}
            </h2>
            <p className="text-muted-foreground mt-1">
              {t.resources.description}
            </p>
          </div>
        </div>

        {loading && loadingStartTime.current && (
          <SmartLoadingProgress
            message={t.common.loading || "正在加载资源列表..."}
            loading={loading}
            startTime={loadingStartTime.current}
          />
        )}

        <Card>
          <CardHeader>
            <div className="flex flex-wrap gap-3 items-center justify-between">
              <CardTitle>{t.resources.resourceList}</CardTitle>
              <div className="flex gap-2 flex-wrap">
                {[
                  { key: "ecs", label: "ECS" },
                  { key: "rds", label: "RDS" },
                  { key: "redis", label: "Redis" },
                  { key: "slb", label: "SLB" },
                  { key: "nat", label: "NAT" },
                  { key: "eip", label: "EIP" },
                  { key: "oss", label: "OSS" },
                  { key: "disk", label: "Disk" },
                  { key: "snapshot", label: "Snapshot" },
                  { key: "vpc", label: "VPC" },
                  { key: "mongodb", label: "MongoDB" },
                  { key: "ack", label: "ACK" },
                ].map((t) => (
                  <button
                    key={t.key}
                    aria-pressed={resourceType === t.key}
                    onClick={() => {
                      setResourceType(t.key);
                      setRegionFilter("all");
                      setStatusFilter("all");
                      setSearch("");
                      order(undefined);
                      setPage(1);
                    }}
                    className={`px-3 py-2 rounded-lg text-sm font-medium transition-all ${
                      resourceType === t.key
                        ? "bg-primary text-primary-foreground shadow-md shadow-primary/20"
                        : "bg-muted/50 text-muted-foreground hover:bg-muted hover:text-foreground"
                    }`}
                  >
                    {t.label}
                  </button>
                ))}
              </div>
            </div>
          </CardHeader>
          <CardContent>
            <div className="mb-4 space-y-3">
              <div className="flex gap-2 flex-wrap">
                <div className="flex-1 basis-full sm:basis-48 min-w-0 relative">
                  <input
                    type="text"
                    placeholder={
                      t.resources.searchPlaceholder ||
                      "搜索资源名称、ID 或区域..."
                    }
                    value={search}
                    onChange={(e) => {
                      setSearch(e.target.value);
                      setPage(1);
                    }}
                    className="w-full px-4 py-2.5 rounded-xl border border-input/50 bg-background/60 backdrop-blur-sm text-sm focus:ring-2 focus:ring-primary/50 focus:border-primary transition-all shadow-sm"
                  />
                  {search && (
                    <button
                      aria-label={zh ? "清除搜索" : "Clear"}
                      onClick={() => {
                        setSearch("");
                        setPage(1);
                      }}
                      className="absolute right-2 top-1/2 -translate-y-1/2 p-1 hover:bg-muted rounded"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  )}
                </div>
                <button
                  onClick={() => setShowFilters(!showFilters)}
                  className={`px-4 py-2.5 rounded-xl border transition-all ${
                    showFilters ||
                    statusFilter !== "all" ||
                    regionFilter !== "all"
                      ? "bg-primary text-primary-foreground border-primary"
                      : "bg-background border-input/50 hover:bg-muted"
                  }`}
                >
                  <Filter className="h-4 w-4 inline mr-2" />
                  {zh ? "筛选" : "Filter"}
                </button>
                <div className="flex gap-2 flex-wrap">
                  <button
                    onClick={() => handleExport("csv")}
                    disabled={exporting || filteredResources.length === 0}
                    className="px-4 py-2.5 rounded-xl border border-input/50 bg-background hover:bg-muted disabled:opacity-50 disabled:cursor-not-allowed transition-all"
                    title="导出为 CSV"
                  >
                    <Download className="h-4 w-4 inline mr-2" />
                    CSV
                  </button>
                  <button
                    onClick={() => handleExport("excel")}
                    disabled={exporting || filteredResources.length === 0}
                    className="px-4 py-2.5 rounded-xl border border-input/50 bg-background hover:bg-muted disabled:opacity-50 disabled:cursor-not-allowed transition-all"
                    title="导出为 Excel"
                  >
                    <Download className="h-4 w-4 inline mr-2" />
                    Excel
                  </button>
                </div>
              </div>

              {showFilters && (
                <div className="flex flex-col sm:flex-row gap-4 p-4 bg-muted/30 rounded-xl border border-input/50">
                  <div className="flex-1">
                    <label className="text-sm font-medium mb-2 block">
                      {zh ? "状态" : "Status"}
                    </label>
                    <select
                      value={statusFilter}
                      onChange={(e) => {
                        setStatusFilter(e.target.value);
                        setPage(1);
                      }}
                      className="w-full px-3 py-2 rounded-lg border border-input/50 bg-background text-sm"
                    >
                      <option value="all">
                        {zh ? "全部状态" : "All statuses"}
                      </option>
                      {uniqueStatuses.map((status) => (
                        <option key={status} value={status}>
                          {status}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="flex-1">
                    <label className="text-sm font-medium mb-2 block">
                      {zh ? "区域" : "Region"}
                    </label>
                    <select
                      value={regionFilter}
                      onChange={(e) => {
                        setRegionFilter(e.target.value);
                        setPage(1);
                      }}
                      className="w-full px-3 py-2 rounded-lg border border-input/50 bg-background text-sm"
                    >
                      <option value="all">
                        {zh ? "全部区域" : "All regions"}
                      </option>
                      {uniqueRegions.map((region) => (
                        <option key={region} value={region}>
                          {region}
                        </option>
                      ))}
                    </select>
                  </div>
                  {(statusFilter !== "all" || regionFilter !== "all") && (
                    <div className="flex items-end">
                      <button
                        onClick={() => {
                          setPage(1);
                          setStatusFilter("all");
                          setRegionFilter("all");
                        }}
                        className="px-4 py-2 rounded-lg border border-input/50 bg-background hover:bg-muted text-sm"
                      >
                        {zh ? "清除筛选" : "Reset filters"}
                      </button>
                    </div>
                  )}
                </div>
              )}
            </div>

            {loading ? (
              <div className="flex items-center justify-center h-64">
                <RabbitLoading delay={3000} />
              </div>
            ) : (
              <>
                {failure ? (
                  <p role="alert" className="p-6">
                    {zh ? "资源读取失败" : "Inventory unavailable"}　
                    <button
                      className="text-primary"
                      onClick={() => location.reload()}
                    >
                      {zh ? "重试" : "Retry"}
                    </button>
                  </p>
                ) : !resources.length ? (
                  <p
                    role="status"
                    className="text-center p-10 text-muted-foreground"
                  >
                    {zh ? "暂无匹配的资源" : "No matching resources"}
                  </p>
                ) : (
                  <Table
                    key={resourceType}
                    data={filteredResources}
                    columns={columns}
                    onRowClick={choose}
                    sort={sort}
                    onSort={(key, direction) => {
                      order({ key, direction });
                      setPage(1);
                    }}
                  />
                )}

                <div className="flex flex-wrap gap-3 items-center justify-between mt-4">
                  <div className="text-sm text-muted-foreground">
                    {filteredResources.length !== total && (
                      <span className="mr-2">
                        显示 {filteredResources.length} / {total} 条
                      </span>
                    )}
                    {t.resources.totalResources
                      ?.replace("{total}", String(total))
                      ?.replace("{page}", String(page))
                      ?.replace("{totalPages}", String(totalPages)) ||
                      `共 ${total} 条，第 ${page}/${totalPages} 页`}
                  </div>
                  <div className="flex gap-2 flex-wrap">
                    <button
                      onClick={() => setPage((p) => Math.max(1, p - 1))}
                      disabled={page === 1 || totalPages === 0}
                      className="px-4 py-2 rounded-lg border border-border hover:bg-muted disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                    >
                      {t.resources.previousPage || "上一页"}
                    </button>
                    <button
                      onClick={() =>
                        setPage((p) => Math.min(totalPages || 1, p + 1))
                      }
                      disabled={page >= (totalPages || 1) || totalPages === 0}
                      className="px-4 py-2 rounded-lg border border-border hover:bg-muted disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                    >
                      {t.resources.nextPage || "下一页"}
                    </button>
                  </div>
                </div>
              </>
            )}
          </CardContent>
        </Card>
      </div>
    </DashboardLayout>
  );
}

function ResourceDrawer({
  row,
  kind,
  account,
  close,
  zh,
}: {
  row: Resource;
  kind: string;
  account: string;
  close: () => void;
  zh: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [detail, set] = useState<Resource>();
  const [error, fail] = useState(false);
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    let active = true;
    apiGet("/resources/" + encodeURIComponent(row.id), { type: kind, account })
      .then((r) => {
        if (active) {
          if (r.success && r.data) set(r.data);
          else fail(true);
        }
      })
      .catch(() => {
        if (active) fail(true);
      });
    return () => {
      active = false;
      dialog.close();
    };
  }, [row.id, kind, account]);
  const item = { ...row, ...detail };
  const info = [
    [zh ? "地域" : "Region", item.region],
    [zh ? "规格" : "Spec", item.spec],
    ["VPC", item.vpc_id],
    [zh ? "创建时间" : "Created", item.created_time],
    [
      zh ? "月成本参考" : "Monthly estimate",
      row.cost == null
        ? "—"
        : Number(row.cost).toLocaleString("zh-CN", {
            style: "currency",
            currency: "CNY",
          }),
    ],
  ];
  return (
    <dialog
      ref={ref}
      onClose={(e) => {
        if (!e.currentTarget.open) close();
      }}
      onClick={(e) => {
        if (e.target === ref.current) ref.current.close();
      }}
      className="cl-drawer"
      aria-labelledby="resource-name"
    >
      <div className="p-7 min-h-full space-y-6">
        <div className="flex gap-3 items-center">
          <b>{kind.toUpperCase()}</b>
          <StatusBadge status={item.status} />
          <button
            aria-label={zh ? "关闭详情" : "Close details"}
            onClick={() => ref.current?.close()}
            className="cl-icon ml-auto"
          >
            <X size={18} />
          </button>
        </div>
        <div>
          <h2 id="resource-name" className="font-semibold text-xl break-all">
            {item.name || item.id}
          </h2>
          <code className="text-muted-foreground">{item.id}</code>
        </div>
        <dl className="divide-y">
          {info.map(([label, value]) => (
            <div key={label} className="flex justify-between py-4 gap-4">
              <dt className="text-muted-foreground shrink-0">{label}</dt>
              <dd className="break-all">{value || "—"}</dd>
            </div>
          ))}
        </dl>
        {error ? (
          <p role="alert">
            {zh ? "实时详情不可用，显示列表快照" : "Showing inventory snapshot"}
          </p>
        ) : !detail ? (
          <p role="status">{zh ? "正在核对详情…" : "Loading details…"}</p>
        ) : null}
        <Link
          className="block rounded-lg bg-primary text-primary-foreground text-center p-3"
          href={
            "/a/" +
            encodeURIComponent(account) +
            "/resources/" +
            encodeURIComponent(row.id) +
            "?type=" +
            encodeURIComponent(kind)
          }
        >
          {zh ? "查看完整详情与监控" : "Full details and metrics"} →
        </Link>
      </div>
    </dialog>
  );
}
