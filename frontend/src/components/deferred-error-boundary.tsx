"use client";

import { Component, type ReactNode } from "react";
import { Button } from "antd";
import { ReloadOutlined } from "@ant-design/icons";

type Props = {
  children: ReactNode;
  fallbackLabel?: string;
};

type State = {
  hasError: boolean;
  message: string;
};

export class DeferredErrorBoundary extends Component<Props, State> {
  constructor(props: Props) {
    super(props);
    this.state = { hasError: false, message: "" };
  }

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, message: error.message || "加载失败" };
  }

  componentDidCatch(error: Error) {
    if (process.env.NODE_ENV !== "production") {
      console.warn("[DeferredErrorBoundary] chunk load 失败：", error);
    }
  }

  handleRetry = () => {
    this.setState({ hasError: false, message: "" });
  };

  render() {
    if (this.state.hasError) {
      return (
        <div
          style={{
            padding: "40px 16px",
            textAlign: "center",
          }}
        >
          <p style={{ marginBottom: 12, color: "var(--color-warning)" }}>
            {this.props.fallbackLabel ?? "页面模块加载失败，请重试。"}
          </p>
          <p style={{ fontSize: 13, color: "var(--text-secondary)", marginBottom: 16 }}>
            {this.state.message}
          </p>
          <Button
            icon={<ReloadOutlined />}
            onClick={this.handleRetry}
            size="small"
          >
            重新加载
          </Button>
        </div>
      );
    }
    return this.props.children;
  }
}
