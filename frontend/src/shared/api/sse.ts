import { ApiError } from "./client";
export interface ServerEvent {
  id?: number;
  event: string;
  data: Record<string, unknown>;
}
// Streaming line parser handles CRLF, split UTF-8, multi-line data and comments.
export class SSEParser {
  private buffer = "";
  private data: string[] = [];
  private event = "message";
  private id: number | undefined;
  constructor(private consume: (event: ServerEvent) => void) {}
  push(chunk: string) {
    this.buffer += chunk;
    while (true) {
      const m = /\r\n|\r|\n/.exec(this.buffer);
      if (!m) break;
      if (m[0] === "\r" && m.index === this.buffer.length - 1) break;
      const line = this.buffer.slice(0, m.index);
      this.buffer = this.buffer.slice(m.index + m[0].length);
      this.line(line);
    }
  }
  private line(line: string) {
    if (!line) {
      if (this.data.length) {
        const data = JSON.parse(this.data.join("\n"));
        this.consume({ id: this.id, event: this.event, data });
      }
      this.data = [];
      this.event = "message";
      this.id = undefined;
      return;
    }
    if (line.startsWith(":")) return;
    const n = line.indexOf(":");
    const field = n < 0 ? line : line.slice(0, n);
    const value = n < 0 ? "" : line.slice(n + 1).replace(/^ /, "");
    if (field === "data") this.data.push(value);
    if (field === "event") this.event = value;
    if (field === "id" && /^\d+$/.test(value)) this.id = Number(value);
  }
}
export async function readEvents(
  token: string,
  runId: string,
  last: number,
  signal: AbortSignal,
  consume: (e: ServerEvent) => void,
) {
  const response = await fetch(`/v1/runs/${runId}/events`, {
    headers: {
      ...(token !== "cookie" ? { Authorization: `Bearer ${token}` } : {}),
      "Last-Event-ID": String(last),
    },
    signal,
    cache: "no-store",
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(
      body?.error?.code || `HTTP_${response.status}`,
      response.status,
    );
  }
  if (!response.body) throw new ApiError("NETWORK_ERROR");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const parser = new SSEParser(consume);
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        parser.push(decoder.decode());
        break;
      }
      parser.push(decoder.decode(value, { stream: true }));
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
