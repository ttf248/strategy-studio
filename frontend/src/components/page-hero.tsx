"use client";

import { type ReactNode } from "react";

// 页面共享的页头骨架；metaPills 展示结构化元信息，compactActions 使用紧凑按钮。
// side 提供侧卡内容；工作台通过自身容器内的样式差异控制展示。
type PageHeroProps = {
  ariaLabel: string;
  kicker?: string;
  title: string;
  subtitle?: ReactNode;
  meta?: ReactNode;
  metaPills?: ReactNode;
  actions?: ReactNode;
  mainSupplement?: ReactNode;
  side?: ReactNode;
  compactActions?: boolean;
  className?: string;
};

export function PageHero({
  ariaLabel,
  kicker,
  title,
  subtitle,
  meta,
  metaPills,
  actions,
  mainSupplement,
  side,
  compactActions,
  className,
}: PageHeroProps) {
  // 优先渲染 metaPills（结构化胶囊），回退到 meta（单行文本），二者择一即可。
  const metaRow = metaPills ?? meta;
  const actionsClass = compactActions ? "wb-command-actions page-hero-actions page-hero-actions--compact" : "wb-command-actions page-hero-actions";
  return (
    <section className={`page-hero${side ? "" : " page-hero--no-side"}${className ? ` ${className}` : ""}`} aria-label={ariaLabel}>
      <div className="page-hero-main">
        <div className="wb-hero-copy">
          {kicker ? <span className="wb-kicker">{kicker}</span> : null}
          <h1 className="wb-page-title wb-hero-statement">{title}</h1>
          {subtitle ? <p className="wb-hero-subtitle">{subtitle}</p> : null}
          {metaRow ? (
            compactActions || metaPills ? (
              <div className="page-hero-pills">{metaRow}</div>
            ) : (
              <p className="wb-hero-meta">{metaRow}</p>
            )
          ) : null}
        </div>
        {mainSupplement ? <div className="page-hero-main-supplement">{mainSupplement}</div> : null}
        {actions ? <div className={actionsClass}>{actions}</div> : null}
      </div>

      {side ? (
        <aside className="page-hero-side">
          {side}
        </aside>
      ) : null}
    </section>
  );
}
