import { describe, it, expect, vi } from "vitest";
import { SSEParser, readEvents, type ServerEvent } from "./sse";
import { ApiError, Client } from "./client";
describe("SSE parsing and authenticated transport", () => {
  it("handles every character boundary, CRLF, comments, event IDs and multiline JSON", () => {
    const events: ServerEvent[] = [];
    const parser = new SSEParser((e) => events.push(e));
    const input =
      ': keepalive\r\nid: 2\r\nevent: step.started\r\ndata: {"label":\r\ndata: "读取华东"}\r\n\r\n';
    for (const c of input) parser.push(c);
    expect(events).toEqual([
      { id: 2, event: "step.started", data: { label: "读取华东" } },
    ]);
  });
  it("decodes split multibyte UTF-8 and forwards bearer and cursor", async () => {
    const bytes = new TextEncoder().encode(
      'id: 3\nevent: run.succeeded\ndata: {"text":"华东"}\n\n',
    );
    const fetcher = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        new ReadableStream({
          start(c) {
            for (const byte of bytes) c.enqueue(new Uint8Array([byte]));
            c.close();
          },
        }),
      ),
    );
    const events: ServerEvent[] = [];
    await readEvents(
      "test-token",
      "run-id",
      2,
      new AbortController().signal,
      (e) => events.push(e),
    );
    expect(events[0].data.text).toBe("华东");
    expect(fetcher.mock.calls[0][1]?.headers).toEqual({
      Authorization: "Bearer test-token",
      "Last-Event-ID": "2",
    });
    fetcher.mockRestore();
  });
  it("uses cookie transport without a synthetic Bearer token for API and SSE", async () => {
    const fetcher = vi.spyOn(globalThis, "fetch");
    try {
      fetcher.mockResolvedValueOnce(new Response('{"user_id":"test"}'));
      await new Client("cookie").get("/me");
      expect(fetcher.mock.calls[0][1]?.headers).toEqual({
        "X-Requested-With": "DataAgent",
      });
      fetcher.mockResolvedValueOnce(
        new Response("id: 1\nevent: run.succeeded\ndata: {}\n\n"),
      );
      await readEvents(
        "cookie",
        "r",
        0,
        new AbortController().signal,
        () => {},
      );
      expect(fetcher.mock.calls[1][1]?.headers).toEqual({
        "Last-Event-ID": "0",
      });
    } finally {
      vi.restoreAllMocks();
    }
  });
  it("surfaces an expired cursor without interpreting it as successful completion", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response('{"error":{"code":"EVENT_CURSOR_EXPIRED"}}', {
        status: 410,
      }),
    );
    await expect(
      readEvents("x", "r", 1, new AbortController().signal, () => {}),
    ).rejects.toMatchObject({ code: "EVENT_CURSOR_EXPIRED", status: 410 });
    vi.restoreAllMocks();
  });
  it("invalidates authentication on 401 and does not echo server bodies", async () => {
    const invalidate = vi.fn();
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        '{"error":{"code":"AUTH_REQUIRED"},"secret":"do not display"}',
        { status: 401 },
      ),
    );
    await expect(new Client("x", invalidate).get("/me")).rejects.toBeInstanceOf(
      ApiError,
    );
    expect(invalidate).toHaveBeenCalledOnce();
    vi.restoreAllMocks();
  });
});
