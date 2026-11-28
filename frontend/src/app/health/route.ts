import { proxyBackendRequest } from "@/lib/runtime-api-proxy";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

async function handleProxy(request: Request): Promise<Response> {
  return proxyBackendRequest(request, "/health");
}

export const GET = handleProxy;
export const HEAD = handleProxy;

