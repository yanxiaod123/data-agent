import { useEffect, useRef, useState } from "react";
import { ApiError, type Client } from "../../shared/api/client";
import { readEvents } from "../../shared/api/sse";
import type { Run } from "../../shared/api/types";
import { active } from "../../shared/api/types";
export function useRunEvents(
  api: Client,
  run: Run | null,
  refresh: () => void,
  restricted: (e: ApiError) => void,
) {
  const handlers = useRef({ refresh, restricted });
  handlers.current = { refresh, restricted };
  const [steps, setSteps] = useState<string[]>([]);
  const [connection, setConnection] = useState("");
  useEffect(() => {
    setSteps([]);
    setConnection("");
    if (!run || !active(run.status)) return;
    const controller = new AbortController();
    let cursor = 0,
      stopped = false,
      failures = 0;
    const wait = (ms: number) =>
      new Promise<void>((resolve) => {
        const finish = () => {
          clearTimeout(t);
          controller.signal.removeEventListener("abort", finish);
          resolve();
        };
        const t = setTimeout(finish, ms);
        controller.signal.addEventListener("abort", finish, { once: true });
      });
    (async () => {
      while (!controller.signal.aborted && !stopped) {
        try {
          setConnection("已连接");
          await readEvents(
            api.token,
            run.run_id,
            cursor,
            controller.signal,
            (e) => {
              if (e.id !== undefined) {
                if (e.id <= cursor) return;
                cursor = e.id;
              }
              if (e.event === "stream.closed")
                throw new ApiError(String(e.data.code || "POLICY_UNAVAILABLE"));
              if (
                e.event === "step.started" &&
                typeof e.data.label === "string"
              )
                setSteps((old) => [...old, e.data.label as string]);
              if (e.event.startsWith("run.")) {
                handlers.current.refresh();
                if (
                  [
                    "run.succeeded",
                    "run.failed",
                    "run.cancelled",
                    "run.expired",
                  ].includes(e.event)
                )
                  stopped = true;
              }
            },
          );
          failures = 0;
          if (!stopped) await wait(500);
        } catch (e) {
          if (controller.signal.aborted) break;
          const err = e instanceof ApiError ? e : new ApiError("NETWORK_ERROR");
          if (err.code === "EVENT_CURSOR_EXPIRED") {
            cursor = 0;
            handlers.current.refresh();
            setConnection("事件已过期，使用状态轮询");
            break;
          }
          if (
            err.status === 401 ||
            [
              "AUTH_REQUIRED",
              "SCOPE_CHANGED",
              "NOT_FOUND",
              "ACTION_DENIED",
            ].includes(err.code)
          ) {
            handlers.current.restricted(err);
            break;
          }
          handlers.current.refresh();
          setConnection("连接中断，正在重连");
          if (++failures >= 5) {
            setConnection("事件流暂不可用，使用状态轮询");
            break;
          }
          await wait(Math.min(500 * 2 ** failures, 8000));
        }
      }
    })().catch(() => setConnection("事件流暂不可用，使用状态轮询"));
    return () => {
      controller.abort();
      stopped = true;
    };
  }, [api, run?.run_id, run ? active(run.status) : false]);
  return { steps, connection };
}
