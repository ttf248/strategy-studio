import { redirect } from "next/navigation";
import { readServerRuntimeCapabilities } from "@/lib/server-runtime-capabilities";
import { DashboardView } from "@/components/dashboard-view";
import "@/styles/page-dashboard.css";

export default function Home() {
  const capabilities = readServerRuntimeCapabilities();
  if (!capabilities.enabled_modules.includes("dashboard") && capabilities.default_route !== "/") {
    redirect(capabilities.default_route);
  }
  return <DashboardView />;
}
