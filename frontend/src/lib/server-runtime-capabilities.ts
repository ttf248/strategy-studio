import { readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { FULL_CAPABILITIES, isRuntimeCapabilities, type RuntimeCapabilities } from "./runtime-capabilities";

let cached: { path: string; mtime: number; capabilities: RuntimeCapabilities } | undefined;

export function readServerRuntimeCapabilities(): RuntimeCapabilities {
  const path = join(process.cwd(), "strategy-studio-frontend-runtime.json");
  try {
    const mtime = statSync(path).mtimeMs;
    if (cached?.path === path && cached.mtime === mtime) return cached.capabilities;
    const raw = JSON.parse(readFileSync(path, "utf8")) as { capabilities?: unknown };
    const capabilities = isRuntimeCapabilities(raw.capabilities) ? raw.capabilities : FULL_CAPABILITIES;
    cached = { path, mtime, capabilities };
    return capabilities;
  } catch {
    return FULL_CAPABILITIES;
  }
}
