"use client";

import { SettingOutlined } from "@ant-design/icons";
import { Button, Empty, Table } from "antd";
import type { ColumnsType } from "antd/es/table";
import type { MarketCoverage, SymbolPoolDetail, SymbolPoolMember } from "@/lib/api-types/market-data";

type SymbolPoolMembersPreviewProps = {
  detail: SymbolPoolDetail | null;
  coverages: MarketCoverage[];
  loading: boolean;
  onManage: () => void;
};

export function SymbolPoolMembersPreview({ detail, coverages, loading, onManage }: SymbolPoolMembersPreviewProps) {
  const dailyCoverage = new Map(
    coverages.filter((item) => item.interval === "1d").map((item) => [item.symbol.toUpperCase(), item]),
  );
  const columns: ColumnsType<SymbolPoolMember> = [
    {
      title: "合约",
      dataIndex: "symbol",
      key: "symbol",
      render: (value: string, row) => (
        <div className="md-pool-member-main"><strong>{value}</strong><span>{row.name || "未命名"}</span></div>
      ),
    },
    { title: "市场", dataIndex: "market_code", key: "market_code", width: 80, render: (value: string) => value || "—" },
    {
      title: "日 K 状态",
      key: "coverage",
      width: 110,
      render: (_, row) => dailyCoverage.has(row.symbol.toUpperCase())
        ? <span className="tag-pill tone-success">已覆盖</span>
        : <span className="tag-pill tone-warning">待同步</span>,
    },
    {
      title: "K 线数量",
      key: "bars",
      width: 110,
      align: "right",
      render: (_, row) => (dailyCoverage.get(row.symbol.toUpperCase())?.bar_count ?? 0).toLocaleString(),
    },
    {
      title: "最近同步",
      key: "lastSync",
      width: 150,
      render: (_, row) => dailyCoverage.get(row.symbol.toUpperCase())?.last_ingested_at?.slice(0, 16) || "—",
    },
  ];

  return (
    <section className="mr-ticker-board md-pool-preview" aria-label="合约池成员预览">
      <header className="mr-side-card-head md-pool-preview-head">
        <div>
          <h3>合约池成员</h3>
          <span>{detail ? `${detail.name} · 共 ${detail.symbol_count.toLocaleString()} 个` : "等待选择合约池"}</span>
        </div>
        <Button size="small" icon={<SettingOutlined />} onClick={onManage}>管理成员</Button>
      </header>
      <Table<SymbolPoolMember>
        rowKey="symbol"
        size="small"
        columns={columns}
        dataSource={detail?.members ?? []}
        loading={loading}
        pagination={{ pageSize: 8, showSizeChanger: false, showTotal: (total) => `共 ${total} 个` }}
        locale={{
          emptyText: (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description="当前合约池没有成员，可进入管理面板添加。"
            />
          ),
        }}
        scroll={{ x: 720 }}
      />
    </section>
  );
}
