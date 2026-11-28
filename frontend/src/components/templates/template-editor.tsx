"use client";

import { type TemplateFormValues, executionProfiles, PARAMETER_DESCRIPTIONS, validateJsonObjectText } from "@/components/templates/template-model";


import { Button, Form, Input, Select, Switch } from "antd";


import type { StrategyTemplate } from "@/lib/api-types/research";
import { intervalOptions, parameterFieldSpecsByStrategy, strategyOptions } from "@/lib/strategy-template-config";


export type TemplateEditorStageProps = {
  form: import("antd").FormInstance<TemplateFormValues>;
  mode: "create" | "edit" | "copy";
  editingTemplate: StrategyTemplate | null;
  saving: boolean;
  watchedStrategy: string;
  watchedInterval: string;
  onCancel: () => void;
  onFinish: (values: TemplateFormValues) => void;
  onResetParameterSpace: (strategyKind: string, interval: string) => void;
};

export function TemplateEditorStage({
  form,
  mode,
  editingTemplate,
  saving,
  watchedStrategy,
  watchedInterval,
  onCancel,
  onFinish,
  onResetParameterSpace,
}: TemplateEditorStageProps) {
  const title = mode === "edit" && editingTemplate ? `编辑模板 #${editingTemplate.id}` : mode === "copy" ? "复制模板" : "新建模板";
  const specs = parameterFieldSpecsByStrategy[watchedStrategy] ?? [];
  return (
    <section className="ts-editor-stage section-card" aria-label="模板编辑舞台">
      <header className="ts-editor-head">
        <div>
          <span className="wb-kicker">{mode === "edit" ? "编辑模板" : mode === "copy" ? "复制模板" : "新建模板"}</span>
          <h2 className="bt-panel-title">{title}</h2>
        </div>
        <Button onClick={onCancel}>取消</Button>
      </header>
      <div className="ts-editor-body">
        <Form form={form} layout="vertical" onFinish={onFinish}>
          <h4 className="ts-editor-section-title">基础信息</h4>
          <div className="form-grid-3">
            <Form.Item name="template_name" label="模板名称" rules={[{ required: true, message: "请输入模板名称" }]}>
              <Input />
            </Form.Item>
            <Form.Item name="template_key" label="模板标识" rules={[{ required: true, message: "请输入模板标识" }]}>
              <Input />
            </Form.Item>
            <Form.Item name="description" label="说明">
              <Input />
            </Form.Item>
            <Form.Item name="strategy_kind" label="策略" rules={[{ required: true }]}>
              <Select
                options={strategyOptions}
                showSearch
                optionFilterProp="label"
                onChange={(nextStrategy) => onResetParameterSpace(nextStrategy, form.getFieldValue("interval") ?? "15m")}
              />
            </Form.Item>
            <Form.Item name="interval" label="周期" rules={[{ required: true }]}>
              <Select
                options={intervalOptions}
                onChange={(nextInterval) => onResetParameterSpace(form.getFieldValue("strategy_kind") ?? "grid", nextInterval)}
              />
            </Form.Item>
            <Form.Item name="execution_profile" label="成交假设">
              <Select options={executionProfiles} />
            </Form.Item>
          </div>

          <h4 className="ts-editor-section-title">验证 / 寻参</h4>
          <div className="form-grid-4">
            <Form.Item name="validation_start" label="验证起点">
              <Input placeholder="YYYY-MM-DD" />
            </Form.Item>
            <Form.Item name="validation_end" label="验证终点">
              <Input placeholder="YYYY-MM-DD" />
            </Form.Item>
            <Form.Item name="lookback_days" label="回看天数">
              <Input type="number" min={0} />
            </Form.Item>
            <Form.Item name="validation_ratio" label="验证比例">
              <Input type="number" min={0} max={1} step={0.05} />
            </Form.Item>
            <Form.Item name="jobs" label="并行任务数">
              <Input type="number" min={1} max={8} />
            </Form.Item>
          </div>

          <h4 className="ts-editor-section-title">参数空间</h4>
          <p className="ts-editor-hint">按策略预置的参数列表逐行填写搜索空间；支持用英文逗号分隔的数值数组，空值表示不参与搜索。</p>
          {specs.length > 0 ? (
            <div className="ts-parameter-edit-table" role="table" aria-label="参数空间结构化编辑">
              <div className="ts-parameter-edit-head" role="row">
                <span role="columnheader">参数</span>
                <span role="columnheader">类型</span>
                <span role="columnheader">搜索空间</span>
                <span role="columnheader">说明</span>
              </div>
              {specs.map((spec) => (
                <div key={spec.key} className="ts-parameter-edit-row" role="row">
                  <strong role="cell">{spec.label}</strong>
                  <span role="cell" className="ts-parameter-kind">{spec.kind === "string" ? "文本" : "数值"}</span>
                  <div role="cell" className="ts-parameter-input-cell">
                    <Form.Item name={["parameter_space_values", spec.key]} noStyle>
                      <Input placeholder={spec.kind === "string" ? "weekly, monthly" : "1, 2, 3"} />
                    </Form.Item>
                  </div>
                  <span role="cell" className="ts-parameter-desc">{PARAMETER_DESCRIPTIONS[spec.key] ?? "—"}</span>
                </div>
              ))}
            </div>
          ) : null}
          <Form.Item
            name="parameter_space_json_text"
            label={`参数空间 JSON · ${watchedInterval}`}
            rules={[{ validator: async (_, value) => validateJsonObjectText("参数空间 JSON", value) }]}
          >
            <Input.TextArea autoSize={{ minRows: 6, maxRows: 12 }} />
          </Form.Item>
          <Form.Item
            name="execution_overrides_json_text"
            label="执行覆盖 JSON"
            rules={[{ validator: async (_, value) => validateJsonObjectText("执行覆盖 JSON", value) }]}
          >
            <Input.TextArea autoSize={{ minRows: 4, maxRows: 10 }} />
          </Form.Item>

          <h4 className="ts-editor-section-title">状态</h4>
          <div className="form-grid-2">
            <Form.Item name="is_active" label="启用" valuePropName="checked">
              <Switch />
            </Form.Item>
            <Form.Item name="is_default" label="设为默认" valuePropName="checked">
              <Switch />
            </Form.Item>
          </div>

          <div className="ts-editor-footer">
            <Button onClick={onCancel}>取消</Button>
            <Button type="primary" htmlType="submit" loading={saving}>保存</Button>
          </div>
        </Form>
      </div>
    </section>
  );
}
