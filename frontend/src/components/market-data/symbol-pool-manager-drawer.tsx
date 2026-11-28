"use client";

import {
  DeleteOutlined,
  EditOutlined,
  PlusOutlined,
  ReloadOutlined,
  SaveOutlined,
} from "@ant-design/icons";
import {
  Alert,
  Button,
  Drawer,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Select,
  Space,
  Switch,
  Table,
  Tabs,
  Tag,
  message,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import { useCallback, useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";
import type { MarketDataSyncOptionItem, SymbolPoolDeleteResult, SymbolPoolDetail, SymbolPoolMember, SymbolPoolOptions } from "@/lib/api-types/market-data";
import { CsvSymbolImportPanel } from "@/components/market-data/csv-symbol-import";
import type { CsvMemberDraft } from "@/lib/csv-yahoo-quote";

const MARKET_OPTIONS = ["US", "HK", "CN", "JP"].map((value) => ({ label: value, value }));

type PoolFormValues = {
  pool_key: string;
  name: string;
  description: string;
  market_code: string;
  index_provider: string;
  source_name: string;
  source_url: string;
  source_date: string;
  is_active: boolean;
};

type MemberFormValues = {
  symbol: string;
  source_symbol: string;
  name: string;
  market_code: string;
  exchange: string;
  rank: number;
};

type SymbolPoolManagerDrawerProps = {
  open: boolean;
  initialPoolKey: string;
  onClose: () => void;
  onChanged: (selectedPoolKey?: string) => void;
};

function poolFormValues(detail: SymbolPoolDetail): PoolFormValues {
  return {
    pool_key: detail.pool_key,
    name: detail.name,
    description: detail.description,
    market_code: detail.market_code,
    index_provider: detail.index_provider,
    source_name: detail.source_name,
    source_url: detail.source_url,
    source_date: detail.source_date ?? "",
    is_active: detail.is_active,
  };
}

function memberFormValues(member?: SymbolPoolMember): MemberFormValues {
  return {
    symbol: member?.symbol ?? "",
    source_symbol: member?.source_symbol ?? "",
    name: member?.name ?? "",
    market_code: member?.market_code ?? "",
    exchange: member?.exchange ?? "",
    rank: member?.rank ?? 0,
  };
}

export function SymbolPoolManagerDrawer({
  open,
  initialPoolKey,
  onClose,
  onChanged,
}: SymbolPoolManagerDrawerProps) {
  const [messageApi, messageHolder] = message.useMessage();
  const [modalApi, modalHolder] = Modal.useModal();
  const [poolForm] = Form.useForm<PoolFormValues>();
  const [createForm] = Form.useForm<PoolFormValues>();
  const [memberForm] = Form.useForm<MemberFormValues>();
  const [pools, setPools] = useState<MarketDataSyncOptionItem[]>([]);
  const [defaultPoolKey, setDefaultPoolKey] = useState("");
  const [selectedPoolKey, setSelectedPoolKey] = useState(initialPoolKey);
  const [selectedVersionDate, setSelectedVersionDate] = useState<string | undefined>();
  const [detail, setDetail] = useState<SymbolPoolDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [keyword, setKeyword] = useState("");
  const [createOpen, setCreateOpen] = useState(false);
  const [createActiveTab, setCreateActiveTab] = useState<"basic" | "csv">("basic");
  const [csvMembers, setCsvMembers] = useState<CsvMemberDraft[]>([]);
  const [createSession, setCreateSession] = useState(0);
  const [memberOpen, setMemberOpen] = useState(false);
  const [editingMember, setEditingMember] = useState<SymbolPoolMember | null>(null);

  const resetCreateState = useCallback(() => {
    setCreateActiveTab("basic");
    setCsvMembers([]);
  }, []);

  const openCreateModal = useCallback(() => {
    resetCreateState();
    setCreateSession((current) => current + 1);
    setCreateOpen(true);
  }, [resetCreateState]);

  useEffect(() => {
    if (createOpen) {
      createForm.resetFields();
      createForm.setFieldsValue({ is_active: true, market_code: "", source_date: "" });
    }
  }, [createOpen, createForm]);

  useEffect(() => {
    if (detail) {
      poolForm.setFieldsValue(poolFormValues(detail));
    }
  }, [detail, poolForm]);

  const loadDetail = useCallback(async (poolKey: string, versionDate?: string) => {
    if (!poolKey) {
      setDetail(null);
      return;
    }
    setLoading(true);
    setError("");
    try {
      const query = versionDate ? `?version_date=${encodeURIComponent(versionDate)}` : "";
      const nextDetail = await apiFetch<SymbolPoolDetail>(`/api/symbol-pools/${encodeURIComponent(poolKey)}${query}`);
      setDetail(nextDetail);
      setSelectedVersionDate(nextDetail.version_date);
    } catch (failure) {
      setDetail(null);
      setError(failure instanceof Error ? failure.message : "合约池详情读取失败");
    } finally {
      setLoading(false);
    }
  }, []);

  const loadPools = useCallback(async (preferredKey?: string) => {
    setLoading(true);
    setError("");
    try {
      const result = await apiFetch<SymbolPoolOptions>("/api/symbol-pools?active_only=false");
      setPools(result.items);
      setDefaultPoolKey(result.default_symbol_set);
      const availableKeys = new Set(result.items.map((item) => item.key ?? ""));
      const candidate = preferredKey && availableKeys.has(preferredKey)
        ? preferredKey
        : initialPoolKey && availableKeys.has(initialPoolKey)
          ? initialPoolKey
          : result.default_symbol_set && availableKeys.has(result.default_symbol_set)
            ? result.default_symbol_set
            : (result.items[0]?.key ?? "");
      setSelectedPoolKey(candidate);
      setSelectedVersionDate(undefined);
      if (candidate) await loadDetail(candidate);
      else setDetail(null);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "合约池列表读取失败");
    } finally {
      setLoading(false);
    }
  }, [initialPoolKey, loadDetail]);

  const filteredPools = useMemo(() => {
    const normalized = keyword.trim().toLowerCase();
    if (!normalized) return pools;
    return pools.filter((pool) => (
      String(pool.key ?? "").toLowerCase().includes(normalized)
      || pool.label.toLowerCase().includes(normalized)
    ));
  }, [keyword, pools]);

  const isHistoricalVersion = Boolean(
    detail?.versions?.length
    && detail.versions[0]?.version_date !== detail.version_date,
  );
  // 合约池版本下拉：detail 变化（打开新池 / 切换版本）才重算，
  // 输入框 tick / 表单重置时不再重映射。
  const versionOptions = useMemo(
    () => (detail?.versions ?? []).map((version) => ({
      value: version.version_date,
      label: `${version.version_date}${version.is_latest ? "（最新）" : ""} · ${version.symbol_count.toLocaleString()} 个成员`,
    })),
    [detail?.versions],
  );

  async function savePool(values: PoolFormValues) {
    if (!detail) return;
    setSaving(true);
    try {
      const updated = await apiFetch<SymbolPoolDetail>(
        `/api/symbol-pools/${encodeURIComponent(detail.pool_key)}`,
        {
          method: "PUT",
          body: JSON.stringify({
            name: values.name,
            description: values.description,
            market_code: values.market_code,
            index_provider: values.index_provider,
            source_name: values.source_name,
            source_url: values.source_url,
            source_date: values.source_date || null,
            is_active: values.is_active,
          }),
        },
      );
      setDetail(updated);
      messageApi.success("合约池信息已保存");
      await loadPools(updated.pool_key);
      onChanged(updated.pool_key);
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "合约池保存失败");
    } finally {
      setSaving(false);
    }
  }

  async function createPool(values: PoolFormValues) {
    setSaving(true);
    try {
      const created = await apiFetch<SymbolPoolDetail>("/api/symbol-pools", {
        method: "POST",
        body: JSON.stringify({
          ...values,
          source_date: values.source_date || null,
          members: csvMembers,
        }),
      });
      setCreateOpen(false);
      resetCreateState();
      messageApi.success(
        csvMembers.length > 0
          ? `已创建合约池 ${created.name}，附带 ${csvMembers.length} 个成员`
          : `已创建合约池 ${created.name}`,
      );
      await loadPools(created.pool_key);
      onChanged(created.pool_key);
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "合约池创建失败");
    } finally {
      setSaving(false);
    }
  }

  function confirmDeletePool() {
    if (!detail) return;
    modalApi.confirm({
      title: `删除合约池 ${detail.name}？`,
      content: `将移除 ${detail.symbol_count.toLocaleString()} 条成员关系，但不会删除已经下载的行情数据。`,
      okText: "删除合约池",
      okButtonProps: { danger: true },
      cancelText: "取消",
      onOk: async () => {
        try {
          const result = await apiFetch<SymbolPoolDeleteResult>(
            `/api/symbol-pools/${encodeURIComponent(detail.pool_key)}`,
            { method: "DELETE" },
          );
          messageApi.success(`已删除 ${result.pool_key}，移除 ${result.deleted_member_count} 条成员关系`);
          setSelectedPoolKey("");
          await loadPools();
          onChanged();
        } catch (failure) {
          messageApi.error(failure instanceof Error ? failure.message : "合约池删除失败");
        }
      },
    });
  }

  function openMemberEditor(member?: SymbolPoolMember) {
    setEditingMember(member ?? null);
    memberForm.setFieldsValue(memberFormValues(member));
    setMemberOpen(true);
  }

  async function saveMember(values: MemberFormValues) {
    if (!detail) return;
    setSaving(true);
    try {
      const path = editingMember
        ? `/api/symbol-pools/${encodeURIComponent(detail.pool_key)}/members/${encodeURIComponent(editingMember.symbol)}`
        : `/api/symbol-pools/${encodeURIComponent(detail.pool_key)}/members`;
      await apiFetch(path, {
        method: editingMember ? "PUT" : "POST",
        body: JSON.stringify(values),
      });
      setMemberOpen(false);
      memberForm.resetFields();
      messageApi.success(editingMember ? "成员信息已更新" : "成员已加入合约池");
      await loadDetail(detail.pool_key);
      await loadPools(detail.pool_key);
      onChanged(detail.pool_key);
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "成员保存失败");
    } finally {
      setSaving(false);
    }
  }

  function confirmDeleteMember(member: SymbolPoolMember) {
    if (!detail) return;
    modalApi.confirm({
      title: `从合约池移除 ${member.symbol}？`,
      content: "只移除成员关系，不删除该合约已经下载的 K 线、指标和信号。",
      okText: "移除成员",
      okButtonProps: { danger: true },
      cancelText: "取消",
      onOk: async () => {
        try {
          await apiFetch(
            `/api/symbol-pools/${encodeURIComponent(detail.pool_key)}/members/${encodeURIComponent(member.symbol)}`,
            { method: "DELETE" },
          );
          messageApi.success(`已移除 ${member.symbol}`);
          await loadDetail(detail.pool_key);
          await loadPools(detail.pool_key);
          onChanged(detail.pool_key);
        } catch (failure) {
          messageApi.error(failure instanceof Error ? failure.message : "成员移除失败");
        }
      },
    });
  }

  const memberColumns: ColumnsType<SymbolPoolMember> = [
    {
      title: "合约",
      dataIndex: "symbol",
      key: "symbol",
      render: (value: string, row) => (
        <div className="md-pool-member-main"><strong>{value}</strong><span>{row.name || "未命名"}</span></div>
      ),
    },
    { title: "市场", dataIndex: "market_code", key: "market_code", width: 74, render: (value: string) => value || "—" },
    { title: "交易所", dataIndex: "exchange", key: "exchange", width: 92, render: (value: string) => value || "—" },
    { title: "排序", dataIndex: "rank", key: "rank", width: 72, align: "right" },
    {
      title: "操作",
      key: "actions",
      width: 116,
      align: "right",
      render: (_, row) => (
        <Space size={4}>
          <Button type="text" size="small" disabled={isHistoricalVersion} icon={<EditOutlined />} aria-label={`编辑 ${row.symbol}`} onClick={() => openMemberEditor(row)} />
          <Button danger type="text" size="small" disabled={isHistoricalVersion} icon={<DeleteOutlined />} aria-label={`移除 ${row.symbol}`} onClick={() => confirmDeleteMember(row)} />
        </Space>
      ),
    },
  ];

  return (
    <>
      {messageHolder}
      {modalHolder}
      <Drawer
        open={open}
        onClose={onClose}
        afterOpenChange={(visible) => {
          if (visible) void loadPools(initialPoolKey);
        }}
        size={1080}
        title="合约池管理"
        forceRender
        extra={<Button icon={<ReloadOutlined />} loading={loading} onClick={() => void loadPools(selectedPoolKey)}>刷新</Button>}
      >
        <div className="md-pool-manager-layout">
          <aside className="md-pool-manager-list">
            <div className="md-pool-manager-list-actions">
              <Input.Search allowClear placeholder="搜索名称或 key" value={keyword} onChange={(event) => setKeyword(event.target.value)} />
              <Button
                type="primary"
                icon={<PlusOutlined />}
                onClick={() => {
                  openCreateModal();
                }}
              >
                新建
              </Button>
            </div>
            {filteredPools.length > 0 ? (
              <div className="md-pool-list" role="listbox" aria-label="合约池列表">
                {filteredPools.map((pool) => {
                  const poolKey = pool.key ?? "";
                  const isActive = selectedPoolKey === poolKey;
                  return (
                    <button
                      key={poolKey}
                      type="button"
                      role="option"
                      aria-selected={isActive}
                      className={`md-pool-list-item${isActive ? " is-active" : ""}`}
                      onClick={() => {
                        setSelectedPoolKey(poolKey);
                        setSelectedVersionDate(undefined);
                        void loadDetail(poolKey);
                      }}
                    >
                      <div><strong>{pool.label}</strong><span>{poolKey} · {pool.symbol_count.toLocaleString()} 个</span></div>
                      <Space size={4}>
                        {pool.is_default ? <Tag color="green">默认</Tag> : null}
                        {!pool.is_active ? <Tag>停用</Tag> : null}
                      </Space>
                    </button>
                  );
                })}
              </div>
            ) : (
              <div className="md-pool-list-empty">
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有匹配的合约池" />
              </div>
            )}
          </aside>

          <main className="md-pool-manager-detail">
            {error ? <Alert type="warning" showIcon message="合约池读取失败" description={error} /> : null}
            {!detail && !loading ? (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="选择一个合约池查看详情，或新建合约池。" />
            ) : detail ? (
              <>
                <div className="md-pool-detail-head">
                  <div>
                    <h3>{detail.name}</h3>
                    <span>{detail.pool_key} · {detail.symbol_count.toLocaleString()} 个成员</span>
                  </div>
                  <Space>
                    {detail.is_managed ? <Tag>系统初始池</Tag> : <Tag color="blue">自定义池</Tag>}
                    {detail.is_default ? <Tag color="green">默认池</Tag> : null}
                    <Button danger icon={<DeleteOutlined />} disabled={detail.pool_key === defaultPoolKey || isHistoricalVersion} onClick={confirmDeletePool}>删除池</Button>
                  </Space>
                </div>

                <div className="md-pool-version-bar">
                  <div>
                    <strong>成员版本</strong>
                    <span>默认展示最新快照；可切换查看历史成分。</span>
                  </div>
                  <Select
                    aria-label="合约池成员版本"
                    value={selectedVersionDate}
                    style={{ minWidth: 250 }}
                    options={versionOptions}
                    onChange={(versionDate) => void loadDetail(detail.pool_key, versionDate)}
                  />
                  {isHistoricalVersion ? <Tag color="gold">历史版本（只读）</Tag> : <Tag color="green">最新版本</Tag>}
                </div>

                <Form form={poolForm} layout="vertical" disabled={isHistoricalVersion} onFinish={(values) => void savePool(values)}>
                  <div className="md-pool-form-grid">
                    <Form.Item name="pool_key" label="池 key"><Input disabled /></Form.Item>
                    <Form.Item name="name" label="名称" rules={[{ required: true, whitespace: true, message: "请输入名称" }]}><Input /></Form.Item>
                    <Form.Item name="market_code" label="主要市场"><Select allowClear options={MARKET_OPTIONS} /></Form.Item>
                    <Form.Item name="source_date" label="来源日期"><Input placeholder="YYYY-MM-DD" /></Form.Item>
                    <Form.Item name="index_provider" label="指数提供方"><Input /></Form.Item>
                    <Form.Item name="source_name" label="来源名称"><Input /></Form.Item>
                    <Form.Item name="source_url" label="来源链接" className="is-wide"><Input /></Form.Item>
                    <Form.Item name="description" label="说明" className="is-wide"><Input.TextArea autoSize={{ minRows: 2, maxRows: 4 }} /></Form.Item>
                    <Form.Item name="is_active" label="启用状态" valuePropName="checked"><Switch checkedChildren="启用" unCheckedChildren="停用" /></Form.Item>
                  </div>
                  <div className="md-pool-form-actions"><Button type="primary" htmlType="submit" icon={<SaveOutlined />} loading={saving}>保存合约池</Button></div>
                </Form>

                <section className="md-pool-members-section">
                  <header>
                    <div><h4>池成员</h4><span>{isHistoricalVersion ? "历史快照仅供查看，不可修改。" : "修改成员关系不会删除行情数据。"}</span></div>
                    <Button type="primary" icon={<PlusOutlined />} disabled={isHistoricalVersion} onClick={() => openMemberEditor()}>新增成员</Button>
                  </header>
                  <Table<SymbolPoolMember>
                    rowKey="symbol"
                    size="small"
                    columns={memberColumns}
                    dataSource={detail.members}
                    loading={loading}
                    pagination={{ pageSize: 8, showSizeChanger: false, showTotal: (total) => `共 ${total} 个成员` }}
                    locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前池没有成员，可点击右上角新增。" /> }}
                    scroll={{ x: 620 }}
                  />
                </section>
              </>
            ) : null}
          </main>
        </div>
      </Drawer>

      <Modal
        open={createOpen}
        title="新建合约池"
        okText="创建"
        cancelText="取消"
        confirmLoading={saving}
        onCancel={() => {
          setCreateOpen(false);
          resetCreateState();
        }}
        onOk={() => createForm.submit()}
        forceRender
        width={760}
      >
        <Form form={createForm} layout="vertical" component={false} onFinish={(values) => void createPool(values)}>
          <Tabs
            activeKey={createActiveTab}
            onChange={(key) => setCreateActiveTab(key as "basic" | "csv")}
            destroyOnHidden={false}
            items={[
              {
                key: "basic",
                label: "基本信息",
                children: (
                  <>
                    {csvMembers.length > 0 ? (
                      <Alert
                        type="info"
                        showIcon
                        className="md-pool-csv-basic-alert"
                        title={`已从 CSV 选择 ${csvMembers.length} 个成员，提交后将一并创建。`}
                      />
                    ) : null}
                    <Form.Item name="pool_key" label="池 key" extra="创建后不可修改；使用小写字母、数字、下划线或连字符。" rules={[{ required: true, whitespace: true, message: "请输入池 key" }]}><Input aria-label="合约池 key" placeholder="例如 ai_focus" /></Form.Item>
                    <Form.Item name="name" label="名称" rules={[{ required: true, whitespace: true, message: "请输入名称" }]}><Input aria-label="合约池名称" /></Form.Item>
                    <div className="md-pool-form-grid">
                      <Form.Item name="market_code" label="主要市场"><Select allowClear options={MARKET_OPTIONS} /></Form.Item>
                      <Form.Item name="source_date" label="来源日期"><Input placeholder="YYYY-MM-DD" /></Form.Item>
                    </div>
                    <Form.Item name="description" label="说明"><Input.TextArea aria-label="合约池说明" autoSize={{ minRows: 2, maxRows: 4 }} /></Form.Item>
                    <Form.Item name="is_active" label="启用状态" valuePropName="checked"><Switch checkedChildren="启用" unCheckedChildren="停用" /></Form.Item>
                  </>
                ),
              },
              {
                key: "csv",
                label: (
                  <span>
                    导入 CSV
                    {csvMembers.length > 0 ? <span className="md-pool-csv-tab-count"> · {csvMembers.length}</span> : null}
                  </span>
                ),
                children: (
                  <CsvSymbolImportPanel
                    key={createSession}
                    onChange={(members) => setCsvMembers(members)}
                  />
                ),
              },
            ]}
          />
        </Form>
      </Modal>

      <Modal
        open={memberOpen}
        title={editingMember ? `编辑成员 ${editingMember.symbol}` : "新增合约池成员"}
        okText={editingMember ? "保存" : "添加"}
        cancelText="取消"
        confirmLoading={saving}
        onCancel={() => setMemberOpen(false)}
        onOk={() => memberForm.submit()}
        forceRender
      >
        <Form form={memberForm} layout="vertical" onFinish={(values) => void saveMember(values)}>
          <div className="md-pool-form-grid">
            <Form.Item name="symbol" label="Yahoo 合约代码" rules={[{ required: true, whitespace: true, message: "请输入合约代码" }]}><Input disabled={Boolean(editingMember)} placeholder="例如 SPY / 0700.HK" /></Form.Item>
            <Form.Item name="name" label="名称"><Input /></Form.Item>
            <Form.Item name="market_code" label="市场"><Select allowClear options={MARKET_OPTIONS} /></Form.Item>
            <Form.Item name="exchange" label="交易所"><Input placeholder="例如 NMS / HKG" /></Form.Item>
            <Form.Item name="source_symbol" label="来源代码"><Input /></Form.Item>
            <Form.Item name="rank" label="排序"><InputNumber min={0} precision={0} style={{ width: "100%" }} /></Form.Item>
          </div>
        </Form>
      </Modal>
    </>
  );
}
