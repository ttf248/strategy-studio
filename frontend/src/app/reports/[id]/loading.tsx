import { Skeleton } from "antd";

export default function Loading() {
  return (
    <div className="page-stack" aria-busy="true">
      <section className="section-card" style={{ padding: 24 }}>
        <Skeleton active paragraph={{ rows: 10 }} />
      </section>
    </div>
  );
}
