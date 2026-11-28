import { proxyBackendRequest } from "@/lib/runtime-api-proxy";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

type RouteContext = {
  params: Promise<{
    path?: string[];
  }>;
};

async function handleProxy(request: Request, context: RouteContext): Promise<Response> {
  const { path = [] } = await context.params;
  const encodedPath = path.map((segment) => encodeURIComponent(segment)).join("/");
  return proxyBackendRequest(request, `/api/${encodedPath}`);
}

export const GET = handleProxy;
export const POST = handleProxy;
export const PUT = handleProxy;
export const PATCH = handleProxy;
export const DELETE = handleProxy;
export const OPTIONS = handleProxy;
export const HEAD = handleProxy;

