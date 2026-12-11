import { NextResponse, type NextRequest } from "next/server";
import { readServerRuntimeCapabilities } from "@/lib/server-runtime-capabilities";

// Redirect before the root loading boundary starts streaming a 200 response.
export function proxy(request: NextRequest) {
  const capabilities = readServerRuntimeCapabilities();
  if (!capabilities.enabled_modules.includes("dashboard") && capabilities.default_route !== "/") {
    return NextResponse.redirect(new URL(capabilities.default_route, request.url), 307);
  }
  return NextResponse.next();
}

export const config = { matcher: ["/", "/dashboard"] };
