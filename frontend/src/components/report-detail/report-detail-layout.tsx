import type { ReactNode } from "react";

type ReportDetailLayoutProps = {
  main: ReactNode;
  rail: ReactNode;
};

export function ReportDetailLayout({ main, rail }: ReportDetailLayoutProps) {
  return (
    <div className="rd-layout">
      <div className="rd-layout-main">{main}</div>
      <aside className="rd-layout-rail">{rail}</aside>
    </div>
  );
}
