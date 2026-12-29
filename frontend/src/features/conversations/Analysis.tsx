import { useEffect, useRef, useState } from "react";
import {
  Link,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";
import { useProject, useSession } from "../../app/context";
import { ApiError } from "../../shared/api/client";
import type { Conversation, Run } from "../../shared/api/types";
import { active, statusText } from "../../shared/api/types";
import { Badge, Heading, Notice, Table, short } from "../../shared/ui";
import { useRunEvents } from "../runs/useRunEvents";

export function Analysis() {
  const { api, disconnect } = useSession();
  const { id, workspace, rememberConversation } = useProject();
  const { conversationId } = useParams();
  useEffect(() => {
    if (conversationId) rememberConversation(conversationId);
  }, [conversationId]);
  const navigate = useNavigate();
  const [query] = useSearchParams();
  const requestedRun = query.get("run");
  const observedRun = useRef<string | null>(requestedRun);
  const [selected, setSelected] = useState<string[]>([]);
  const [agent, setAgent] = useState("");
  const [conversation, setConversation] = useState<Conversation>();
  const [run, setRun] = useState<Run | null>(null);
  const [draft, setDraft] = useState("");
  const [submitted, setSubmitted] = useState("");
  const [error, setError] = useState<unknown>();
  const [fatal, setFatal] = useState(false);
  const [busy, setBusy] = useState(false);
  const [revision, refresh] = useState(0);
  const [retry, setRetry] = useState(false);
  const created = useRef<string | undefined>(undefined);
  const request = useRef<{ message: string; key: string } | null>(null);
  const synchronous = useRef(false);
  const allowed = workspace.sources.filter((s) =>
    s.actions.includes(s.kind === "dataset" ? "query" : "read"),
  );
  function restricted(e: ApiError) {
    if (e.code === "AUTH_REQUIRED" || e.status === 401) {
      disconnect();
      return;
    }
    setFatal(true);
    setConversation(undefined);
    setRun(null);
    setSubmitted("");
    setError(e);
  }
  useEffect(() => {
    if (!conversationId) return;
    const c = new AbortController();
    let alive = true,
      serial = 0;
    async function load() {
      const sequence = ++serial;
      try {
        const value = await api.get<Conversation>(
          `/conversations/${conversationId}`,
          c.signal,
        );
        let latest = value.active_run;
        const last = value.messages.at(-1);
        const candidate = requestedRun || observedRun.current || last?.run_id;
        if (!latest && candidate)
          latest = await api.get<Run>(`/runs/${candidate}`, c.signal);
        if (latest && latest.conversation_id !== conversationId)
          throw new ApiError("NOT_FOUND", 404);
        if (latest) observedRun.current = latest.run_id;
        if (alive && sequence === serial) {
          setConversation(value);
          setRun(latest);
          setFatal(false);
          setError(undefined);
          if (!latest || !active(latest.status)) setSubmitted("");
        }
      } catch (e) {
        if (alive && sequence === serial) {
          if (e instanceof ApiError && [401, 403, 404].includes(e.status))
            restricted(e);
          else setError(e);
        }
      }
    }
    void load();
    const timer = setInterval(load, 3000);
    return () => {
      alive = false;
      c.abort();
      clearInterval(timer);
    };
  }, [api, conversationId, requestedRun, revision]);
  const { steps, connection } = useRunEvents(
    api,
    run,
    () => refresh((v) => v + 1),
    restricted,
  );
  async function submit() {
    if (synchronous.current || !draft.trim()) return;
    synchronous.current = true;
    setBusy(true);
    setError(undefined);
    try {
      let cid = conversationId || created.current;
      if (!cid) {
        if (!agent || !selected.length) throw new ApiError("INVALID_INPUT");
        await api.send("POST", `/projects/${id}/scope`, {
          source_ids: selected,
        });
        const c = await api.send<{ id: string }>(
          "POST",
          `/projects/${id}/conversations`,
          { agent_version_id: agent, source_ids: selected },
        );
        cid = c.id;
        created.current = cid;
      }
      request.current ??= { message: draft.trim(), key: crypto.randomUUID() };
      const result = await api.send<Run>(
        "POST",
        `/conversations/${cid}/runs`,
        { message: request.current.message },
        { "Idempotency-Key": request.current.key },
      );
      observedRun.current = result.run_id;
      setRun(result);
      setSubmitted(request.current.message);
      setDraft("");
      request.current = null;
      setRetry(false);
      navigate(`/projects/${id}/conversations/${cid}?run=${result.run_id}`, {
        replace: true,
      });
      refresh((v) => v + 1);
    } catch (e) {
      setError(e);
      if (e instanceof ApiError && [401, 403, 404].includes(e.status))
        restricted(e);
      if (e instanceof ApiError && e.code === "RUN_ACTIVE")
        refresh((v) => v + 1);
      if (
        e instanceof ApiError &&
        ["NETWORK_ERROR", "POLICY_UNAVAILABLE"].includes(e.code)
      )
        setRetry(true);
      else {
        request.current = null;
        setRetry(false);
      }
    } finally {
      synchronous.current = false;
      setBusy(false);
    }
  }
  async function cancel() {
    if (!run) return;
    setBusy(true);
    try {
      const result = await api.send<{ status: Run["status"] }>(
        "POST",
        `/runs/${run.run_id}/cancel`,
      );
      setRun({ ...run, status: result.status });
      refresh((v) => v + 1);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  const locked = !!run && active(run.status);
  const sources = conversation
    ? workspace.sources.filter((s) => conversation.source_ids.includes(s.id))
    : allowed.filter((s) => selected.includes(s.id));
  if (fatal)
    return (
      <>
        <Heading title="此会话当前不可访问" />
        <Notice error={error} />
        <Link className="button primary" to={`/projects/${id}/analysis/new`}>
          重新选择来源
        </Link>
      </>
    );
  return (
    <>
      <Heading
        title={conversationId ? "分析会话" : "把问题，变成有依据的结论。"}
        actions={
          conversationId ? (
            <Link className="button" to={`/projects/${id}/analysis/new`}>
              新建分析
            </Link>
          ) : undefined
        }
      >
        在当前授权范围内分析，保存每个问题的执行过程。
      </Heading>
      <div className="banner">
        当前使用 M2
        模拟执行器。结果来自服务端授权测试数据，真实查询、图表与文档证据待后续接入。
      </div>
      {error && <Notice error={error} />}{" "}
      {!conversationId ? (
        <section className="section-card formgroup">
          <label>
            Agent 版本
            <select
              aria-label="Agent 版本"
              disabled={busy || retry || !!created.current}
              value={agent}
              onChange={(e) => setAgent(e.target.value)}
            >
              <option value="">选择可用版本</option>
              {workspace.agent_versions.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} · {a.version}
                </option>
              ))}
            </select>
          </label>
          <p className="subtitle">本次使用的来源</p>
          <div className="checks">
            {allowed.map((s) => (
              <label key={s.id}>
                <input
                  type="checkbox"
                  disabled={busy || retry || !!created.current}
                  checked={selected.includes(s.id)}
                  onChange={(e) =>
                    setSelected((old) =>
                      e.target.checked
                        ? [...old, s.id]
                        : old.filter((v) => v !== s.id),
                    )
                  }
                />
                {s.kind === "dataset" ? "▦" : "▤"} {s.name}
                <Badge>{s.kind === "dataset" ? "数据集" : "知识库"}</Badge>
              </label>
            ))}
          </div>
          {!allowed.length && (
            <Notice>当前没有可读取的来源，请联系项目管理员配置授权。</Notice>
          )}
          {!workspace.agent_versions.length && (
            <Notice>项目尚未启用 Agent 版本，请联系管理员发布模拟版本。</Notice>
          )}
        </section>
      ) : (
        <div className="scopebar">
          <Badge>会话 {short(conversationId)}</Badge>
          {sources.map((s) => (
            <span className="chip" key={s.id}>
              {s.name}
            </span>
          ))}
          <span className="scope">本会话版本与范围已固定</span>
        </div>
      )}
      <div className="thread">
        {!conversationId && (
          <div className="empty">
            <div className="emblem">✳</div>
            <h2>从一个清晰的问题开始</h2>
            <p>
              选择 Agent 与来源，描述想核对的数据。
              <br />
              你的会话仅本人可见，切换来源将开启新的分析。
            </p>
            <div className="prompts">
              <button
                className="prompt"
                onClick={() => setDraft("核对当前授权数据，按地区展示汇总。")}
              >
                ↗　查看授权数据<small>在当前权限内核对测试结果</small>
              </button>
              <button
                className="prompt"
                onClick={() => setDraft("对比当前数据，并说明结果范围。")}
              >
                ▦　比较与解释<small>明确结果的来源与范围</small>
              </button>
            </div>
          </div>
        )}
        {conversation?.messages.map((m) => (
          <div
            className={
              m.role === "user" ? "user-message message" : "answer message"
            }
            key={m.id}
          >
            {m.role === "assistant" && (
              <div className="assistant-head">
                <span className="assistant-logo">✳</span>DataAgent
              </div>
            )}
            {m.content}
          </div>
        ))}
        {submitted && <div className="user-message message">{submitted}</div>}
        {run && (
          <section className="section-card formgroup run-panel">
            <div className="statusline">
              <h3>
                当前任务 <span className="mono">{short(run.run_id)}</span>
              </h3>
              <Badge>{statusText[run.status]}</Badge>
            </div>
            {active(run.status) && (
              <>
                <small>{connection || "正在连接进度流"}</small>
                <ol>
                  {steps.map((step, i) => (
                    <li key={i}>{step}</li>
                  ))}
                </ol>
                <p className="subtitle">
                  离开页面不会取消任务。
                  {run.status === "waiting_approval"
                    ? "当前版本未提供审批恢复入口。"
                    : ""}
                </p>
                <button
                  className="button danger"
                  disabled={busy || run.status === "cancelling"}
                  onClick={cancel}
                >
                  {run.status === "cancelling" ? "正在停止任务…" : "取消任务"}
                </button>
              </>
            )}
            {run.error_code && <Notice error={new ApiError(run.error_code)} />}{" "}
            {run.result && (
              <>
                <p className="message">{run.result.text}</p>
                {run.result.mock && <Badge>模拟结果</Badge>}
                {run.result.sources?.map((source) => {
                  const columns = Array.from(
                    new Set(source.rows.flatMap((row) => Object.keys(row))),
                  );
                  return (
                    <section key={source.source_id}>
                      <div className="statusline">
                        <h3>
                          {workspace.sources.find(
                            (s) => s.id === source.source_id,
                          )?.name || "授权来源"}
                        </h3>
                        <span className="muted">
                          {source.rows.length} 行
                          {source.truncated ? " · 已截断" : ""}
                        </span>
                      </div>
                      <Table
                        heads={columns}
                        rows={source.rows.map((row) =>
                          columns.map((k) =>
                            typeof row[k] === "object"
                              ? JSON.stringify(row[k])
                              : String(row[k] ?? ""),
                          ),
                        )}
                      />
                    </section>
                  );
                })}
              </>
            )}
          </section>
        )}
        <form
          className="composer"
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
        >
          <textarea
            aria-label="分析问题"
            maxLength={20000}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            readOnly={retry}
            disabled={locked || busy || workspace.status !== "active"}
            placeholder={
              locked ? "当前任务完成后可继续追问" : "描述你想完成的分析…"
            }
          />
          <div className="composer-foot">
            <small>
              {sources.length} 个来源 ·{" "}
              {conversationId ? "沿用会话范围" : "发送前可调整范围"}
            </small>
            <button
              className="button primary"
              disabled={
                busy ||
                locked ||
                !draft.trim() ||
                workspace.status !== "active" ||
                (!conversationId && (!agent || !selected.length))
              }
            >
              {busy ? "正在提交…" : retry ? "使用原请求重试" : "发送分析 ↑"}
            </button>
          </div>
        </form>
        <div className="footnote">
          权限由服务端实时校验 · 断线时保留原请求幂等键
        </div>
      </div>
    </>
  );
}
