/**
 * 前端隐式身份解析。
 *
 * 后端目前没有真实 auth，因此收藏 / 备注 / 分享都依赖一个隐式 principal 标识。
 * 默认值与后端 ``strategy_studio/db/principal.py`` 中的 DEFAULT_PRINCIPAL_KEY
 * 保持一致（"default"），便于本地开发与单租户部署共用同一份数据。
 *
 * 扩展指引：未来若引入真实身份（cookie / JWT），只需要在这里读取会话即可，
 * 调用方无需修改。
 */

const STORAGE_KEY = "strategy-studio.principal-key";
const DEFAULT_PRINCIPAL_KEY = "default";

/**
 * 读取当前 principal 标识。
 *
 * 优先级：
 * 1. 显式传入的参数（覆盖默认值，便于测试）
 * 2. localStorage 中保存的值
 * 3. DEFAULT_PRINCIPAL_KEY
 *
 * 在浏览器外（SSR、构建期）调用时直接返回默认值，避免访问 window。
 */
export function getPrincipalKey(explicit?: string | null): string {
  if (explicit && explicit.trim().length > 0) {
    return explicit.trim();
  }
  if (typeof window === "undefined") {
    return DEFAULT_PRINCIPAL_KEY;
  }
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    if (stored && stored.trim().length > 0) {
      return stored.trim();
    }
  } catch {
    // 某些隐私模式下 localStorage 可能抛错；静默回落默认即可。
  }
  return DEFAULT_PRINCIPAL_KEY;
}

/**
 * 写入 localStorage，便于在调试 / 多窗口场景切换身份。
 *
 * 写入空字符串等价于清除，恢复默认 principal。
 */
export function setPrincipalKey(value: string): void {
  if (typeof window === "undefined") return;
  try {
    if (!value || value.trim().length === 0) {
      window.localStorage.removeItem(STORAGE_KEY);
      return;
    }
    window.localStorage.setItem(STORAGE_KEY, value.trim());
  } catch {
    // 忽略写入异常，保持调用方无需 try/catch。
  }
}