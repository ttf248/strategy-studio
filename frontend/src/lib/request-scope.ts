/** 一组互相替代的读取请求；取消旧请求，并阻止不响应取消的旧结果覆盖新状态。 */
export function createRequestScope() {
  let current: AbortController | null = null;
  return {
    begin() {
      current?.abort();
      const controller = new AbortController();
      current = controller;
      return { signal: controller.signal, isCurrent: () => current === controller && !controller.signal.aborted };
    },
    cancel() {
      current?.abort();
      current = null;
    },
  };
}
