import { readServerRuntimeCapabilities } from "@/lib/server-runtime-capabilities";

export default function RuntimeStatusPage() {
  const capabilities = readServerRuntimeCapabilities();
  return (
    <section className="module-disabled-shell">
      <h1>{capabilities.profile_label}</h1>
      <p>已加载业务 API</p>
      <ul>
        {capabilities.enabled_modules.map((id) => <li key={id}>{capabilities.modules[id]?.name ?? id}</li>)}
      </ul>
    </section>
  );
}
