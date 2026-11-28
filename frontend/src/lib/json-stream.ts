/** JSON 行跨网络分块时保留 UTF-8 和行边界；结束前的最后一行也必须消费。 */
export async function readJsonLines<T>(body: ReadableStream<Uint8Array>, onEvent: (event: T) => void, signal?: AbortSignal) {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let pending = "";
  try {
    while (true) {
      signal?.throwIfAborted();
      const { done, value } = await reader.read();
      pending += done ? decoder.decode() : decoder.decode(value, { stream: true });
      const lines = pending.split("\n");
      pending = lines.pop() ?? "";
      for (const line of lines) if (line.trim()) onEvent(JSON.parse(line) as T);
      if (done) { if (pending.trim()) onEvent(JSON.parse(pending) as T); break; }
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
