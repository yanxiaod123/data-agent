import { useEffect, useRef, useState, type ReactNode } from "react";
import { useProject, useSession } from "../../app/context";
import { all } from "../../shared/api/client";
import type {
  Agent,
  Audit,
  Environment,
  Grant,
  Member,
  Page,
  Resource,
} from "../../shared/api/types";
import { useLoad } from "../../shared/api/useLoad";
import { Badge, Heading, Notice, Table, short } from "../../shared/ui";

function Modal({
  title,
  close,
  children,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current?.showModal();
  }, []);
  return (
    <dialog ref={ref} aria-label={title} onCancel={close}>
      <div className="row between">
        <h2>{title}</h2>
        <button className="button small" type="button" onClick={close}>
          关闭
        </button>
      </div>
      {children}
    </dialog>
  );
}
function useMutation(done: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const guard = useRef(false);
  async function act(fn: () => Promise<unknown>) {
    if (guard.current) return;
    guard.current = true;
    setBusy(true);
    setError(undefined);
    try {
      await fn();
      done();
    } catch (e) {
      setError(e);
    } finally {
      guard.current = false;
      setBusy(false);
    }
  }
  return { busy, error, act };
}
function Feedback({ error, loading }: { error?: unknown; loading?: boolean }) {
  return (
    <>
      {error && <Notice error={error} />}{" "}
      {loading && <Notice>正在加载…</Notice>}
    </>
  );
}
export function Resources() {
  const { api } = useSession();
  const { id, refresh } = useProject();
  const data = useLoad(
    (signal) => all<Resource>(api, `/projects/${id}/resources`, signal),
    [api, id],
  );
  const [form, setForm] = useState<Resource | "new" | null>(null);
  const [grants, setGrants] = useState<Resource | null>(null);
  const mutation = useMutation(() => {
    data.reload();
    refresh();
  });
  return (
    <>
      <Heading
        title="数据与知识"
        actions={
          <button className="button primary" onClick={() => setForm("new")}>
            ＋ 登记来源
          </button>
        }
      >
        登记项目来源，配置单独的发现、读取与导出权限。
      </Heading>
      <Feedback error={data.error || mutation.error} loading={data.loading} />
      <div className="section-card">
        <Table
          heads={["名称", "类型 / 版本", "目录状态", "操作"]}
          rows={(data.data || []).map((r) => [
            r.name,
            `${r.kind === "dataset" ? "数据集" : "知识库"} · ${r.source_version}`,
            <Badge>{r.status}</Badge>,
            <div className="row-actions">
              <button className="button small" onClick={() => setForm(r)}>
                编辑
              </button>
              <button className="button small" onClick={() => setGrants(r)}>
                管理授权
              </button>
              <button
                className="button small"
                disabled={mutation.busy}
                onClick={() => {
                  if (
                    r.status === "active" &&
                    !window.confirm("禁用后会阻止该来源的新访问，确认禁用？")
                  )
                    return;
                  void mutation.act(() =>
                    api.send(
                      "PUT",
                      `/projects/${id}/resources/${r.id}/status`,
                      { status: r.status === "active" ? "disabled" : "active" },
                    ),
                  );
                }}
              >
                {r.status === "active" ? "禁用" : "启用目录"}
              </button>
            </div>,
          ])}
        />
      </div>
      <Notice>
        目录启用不会自动授予数据权限，实际连接和查询能力由后续连接器接入。
      </Notice>
      {form && (
        <ResourceEditor
          key={typeof form === "string" ? form : form.id}
          resource={form}
          close={() => setForm(null)}
          done={() => {
            setForm(null);
            data.reload();
            refresh();
          }}
        />
      )}
      {grants && (
        <GrantEditor resource={grants} close={() => setGrants(null)} />
      )}
    </>
  );
}
function ResourceEditor({
  resource,
  close,
  done,
}: {
  resource: Resource | "new";
  close: () => void;
  done: () => void;
}) {
  const { api } = useSession();
  const { id } = useProject();
  const data = useLoad(
    (signal) =>
      resource === "new"
        ? Promise.resolve({
            name: "",
            kind: "dataset",
            source_version: "v1",
            connector_ref: "",
            secret_ref: "",
          } as Resource)
        : api.get<Resource>(`/projects/${id}/resources/${resource.id}`, signal),
    [api, id, resource],
  );
  const m = useMutation(done);
  return (
    <Modal title={resource === "new" ? "登记来源" : "编辑来源"} close={close}>
      <Feedback error={data.error || m.error} loading={data.loading} />
      {data.data && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const f = new FormData(e.currentTarget);
            const body = {
              name: String(f.get("name")),
              kind: String(f.get("kind")),
              source_version: String(f.get("version")),
              connector_ref: String(f.get("connector")),
              secret_ref: String(f.get("secret")).trim() || null,
              ...(resource === "new"
                ? {}
                : { expected_source_version: data.data!.source_version }),
            };
            void m.act(() =>
              api.send(
                resource === "new" ? "POST" : "PUT",
                `/projects/${id}/resources${resource === "new" ? "" : "/" + resource.id}`,
                body,
              ),
            );
          }}
        >
          <label>
            名称
            <input
              name="name"
              defaultValue={data.data.name}
              required
              maxLength={120}
            />
          </label>
          <label>
            类型
            <select
              name="kind"
              defaultValue={data.data.kind}
              disabled={resource !== "new"}
            >
              <option value="dataset">数据集</option>
              <option value="knowledge">知识库</option>
            </select>
            {resource !== "new" && (
              <input type="hidden" name="kind" value={data.data.kind} />
            )}
          </label>
          <label>
            来源版本
            <input
              name="version"
              required
              defaultValue={data.data.source_version}
            />
          </label>
          <label>
            连接器引用
            <input
              name="connector"
              required
              defaultValue={data.data.connector_ref}
              pattern="[a-zA-Z0-9_./-]+"
              placeholder="connectors/sales"
            />
          </label>
          <label>
            密钥引用（可选）
            <input
              name="secret"
              defaultValue={data.data.secret_ref || ""}
              pattern="secrets/[a-zA-Z0-9_./-]+"
              placeholder="secrets/sales"
            />
          </label>
          <p className="hint">只填写服务端引用，不在此输入数据库密码。</p>
          <button className="button primary" disabled={m.busy}>
            保存来源
          </button>
        </form>
      )}
    </Modal>
  );
}
function GrantEditor({
  resource,
  close,
}: {
  resource: Resource;
  close: () => void;
}) {
  const { api } = useSession();
  const { id } = useProject();
  const path = `/projects/${id}/resources/${resource.id}/grants`;
  const data = useLoad((signal) => all<Grant>(api, path, signal), [api, path]);
  const [editing, setEditing] = useState<Grant | null>(null);
  const [json, setJson] = useState(
    '{"rows":[],"columns":null,"masked_columns":[]}',
  );
  const [parseError, setParseError] = useState("");
  const m = useMutation(() => {
    setEditing(null);
    data.reload();
  });
  return (
    <Modal title={resource.name + " · 来源授权"} close={close}>
      <Feedback error={data.error || m.error} />
      <p className="hint">
        显式拒绝优先，多条允许授权的约束取交集。columns 为 [] 表示不允许任何列。
      </p>
      <Table
        heads={["主体 / 动作", "效果", "操作"]}
        rows={(data.data || []).map((g) => [
          `${g.subject_kind} ${short(g.subject_id)} / ${g.action}`,
          g.effect,
          <div className="row-actions">
            <button
              className="button small"
              onClick={() => {
                setEditing(g);
                setJson(JSON.stringify(g.constraints, null, 2));
              }}
            >
              编辑
            </button>
            <button
              className="button small danger"
              disabled={m.busy}
              onClick={() => {
                if (
                  window.confirm("删除此授权可能改变有效数据范围，确认继续？")
                )
                  void m.act(() => api.send("DELETE", path + "/" + g.id));
              }}
            >
              撤销
            </button>
          </div>,
        ])}
      />
      <form
        key={editing?.id || "new"}
        onSubmit={(e) => {
          e.preventDefault();
          setParseError("");
          const f = new FormData(e.currentTarget);
          let constraints: unknown;
          try {
            constraints = JSON.parse(json);
          } catch {
            setParseError("约束必须是有效 JSON");
            return;
          }
          const expiry = String(f.get("expiry"));
          void m.act(() =>
            api.send("PUT", path, {
              subject_kind: f.get("kind"),
              subject_id: f.get("subject"),
              action: f.get("action"),
              effect: f.get("effect"),
              constraints,
              expires_at: expiry
                ? Math.floor(new Date(expiry).getTime() / 1000)
                : null,
            }),
          );
        }}
      >
        <h3 style={{ marginTop: 20 }}>
          {editing ? "修改现有授权" : "设置单动作授权"}
        </h3>
        <label>
          主体类型
          <select name="kind" defaultValue={editing?.subject_kind || "user"}>
            <option value="user">用户 UUID</option>
            <option value="role">项目角色</option>
          </select>
        </label>
        <label>
          用户 UUID 或角色名
          <input
            required
            name="subject"
            defaultValue={editing?.subject_id || ""}
            placeholder="UUID 或 analyst / member / admin / auditor"
          />
        </label>
        <div className="formgrid">
          <label>
            动作
            <select name="action" defaultValue={editing?.action || "discover"}>
              {[
                "discover",
                resource.kind === "dataset" ? "query" : "read",
                "export",
                ...(resource.kind === "dataset" ? ["view_sql"] : []),
              ].map((a) => (
                <option key={a}>{a}</option>
              ))}
            </select>
          </label>
          <label>
            效果
            <select name="effect" defaultValue={editing?.effect || "allow"}>
              <option value="allow">允许</option>
              <option value="deny">显式拒绝</option>
            </select>
          </label>
        </div>
        <label>
          行列约束 JSON
          <textarea
            rows={5}
            value={json}
            onChange={(e) => setJson(e.target.value)}
            required
          />
        </label>
        <label>
          过期时间（可选）
          <input
            type="datetime-local"
            name="expiry"
            defaultValue={
              editing?.expires_at ? localDate(editing.expires_at) : ""
            }
          />
        </label>
        {parseError && <Notice>{parseError}</Notice>}
        <button className="button primary" disabled={m.busy}>
          保存授权
        </button>
      </form>
    </Modal>
  );
}
function localDate(seconds: number) {
  const d = new Date(seconds * 1000);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 16);
}
export function Members() {
  const { api } = useSession();
  const { id, refresh } = useProject();
  const data = useLoad(
    (signal) => all<Member>(api, `/projects/${id}/members`, signal),
    [api, id],
  );
  const [editing, setEditing] = useState<Member | "new" | null>(null);
  const m = useMutation(() => {
    setEditing(null);
    data.reload();
    refresh();
  });
  return (
    <>
      <Heading
        title="成员与权限"
        actions={
          <button className="button primary" onClick={() => setEditing("new")}>
            ＋ 添加已有用户
          </button>
        }
      >
        项目角色与来源访问分别授权。当前身份由受信任 CLI 创建。
      </Heading>
      <Feedback error={data.error || m.error} loading={data.loading} />
      <div className="section-card">
        <Table
          heads={["用户 ID", "角色", "状态", "操作"]}
          rows={(data.data || []).map((u) => [
            <span className="list-id">{u.user_id}</span>,
            u.role,
            <Badge>{u.status}</Badge>,
            <button className="button small" onClick={() => setEditing(u)}>
              编辑成员
            </button>,
          ])}
        />
      </div>
      {editing && (
        <Modal title="设置项目成员" close={() => setEditing(null)}>
          <Feedback error={m.error} />
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget);
              void m.act(() =>
                api.send(
                  "PUT",
                  `/projects/${id}/members/${String(f.get("user")).trim()}`,
                  { role: f.get("role"), status: f.get("status") },
                ),
              );
            }}
          >
            <label>
              已有用户 UUID
              <input
                name="user"
                required
                readOnly={editing !== "new"}
                defaultValue={editing === "new" ? "" : editing.user_id}
              />
            </label>
            <label>
              项目角色
              <select
                name="role"
                defaultValue={editing === "new" ? "member" : editing.role}
              >
                {["member", "analyst", "admin", "auditor"].map((r) => (
                  <option key={r}>{r}</option>
                ))}
              </select>
            </label>
            <label>
              成员状态
              <select
                name="status"
                defaultValue={editing === "new" ? "active" : editing.status}
              >
                <option value="active">有效</option>
                <option value="revoked">撤销</option>
              </select>
            </label>
            <button className="button primary" disabled={m.busy}>
              保存成员
            </button>
          </form>
        </Modal>
      )}
    </>
  );
}
export function EnvironmentPage() {
  const { api } = useSession();
  const { id, refresh } = useProject();
  const data = useLoad(
    (signal) => api.get<Environment>(`/projects/${id}/environment`, signal),
    [id, api],
  );
  const history = useLoad(
    (signal) =>
      all<{
        revision: number;
        reason: string;
        status: string;
        actor_id: string;
      }>(api, `/projects/${id}/environment/revisions`, signal),
    [id, api],
  );
  const [saved, setSaved] = useState("");
  const m = useMutation(() => {
    setSaved("配置已保存为新修订");
    data.reload();
    history.reload();
    refresh();
  });
  return (
    <>
      <Heading title="项目运行配置">
        配置当前项目的任务时限、存储与模型策略。保存会生成新修订并校验当前版本。
        当前任务时限与状态已生效，查询限额及存储、模型引用待对应执行器接入。
      </Heading>
      <Feedback error={data.error || m.error} loading={data.loading} />
      {saved && <Notice>{saved}</Notice>}
      {m.error && (
        <button
          className="button"
          onClick={() => {
            if (window.confirm("重新读取会放弃当前未保存草稿，继续？"))
              data.reload();
          }}
        >
          读取最新配置
        </button>
      )}
      {data.data && (
        <div className="settings">
          <form
            className="section-card"
            key={data.data.revision}
            onSubmit={(e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget),
                previous = data.data!;
              const status = String(f.get("status"));
              if (
                status !== previous.status &&
                !window.confirm("状态变更将影响任务访问，确认保存？")
              )
                return;
              void m.act(() =>
                api.send("PUT", `/projects/${id}/environment`, {
                  expected_revision: previous.revision,
                  status,
                  reason: f.get("reason"),
                  config: {
                    ...previous.config,
                    limits: {
                      ...previous.config.limits,
                      run_seconds: Number(f.get("run_seconds")),
                      query_seconds: Number(f.get("query_seconds")),
                      max_rows: Number(f.get("max_rows")),
                      max_result_bytes: Number(f.get("max_result_bytes")),
                    },
                    storage_ref: f.get("storage"),
                    model_policy_ref: f.get("model"),
                  },
                }),
              );
            }}
          >
            <div className="sectionhead">
              <h3>执行与存储配置</h3>
              <Badge>r{data.data.revision}</Badge>
            </div>
            {Object.entries(data.data.config.limits).map(([k, v]) => (
              <label className="formgroup" key={k}>
                {
                  {
                    run_seconds: "单次任务上限 / 秒",
                    query_seconds: "单次查询上限 / 秒",
                    max_rows: "最大结果行数",
                    max_result_bytes: "最大结果字节数",
                  }[k]
                }
                <input
                  type="number"
                  name={k}
                  min={k === "max_result_bytes" ? 1024 : 1}
                  required
                  defaultValue={v}
                />
              </label>
            ))}
            <div className="formgroup">
              <label>
                存储配置引用
                <input
                  name="storage"
                  required
                  defaultValue={data.data.config.storage_ref}
                />
              </label>
              <label>
                模型策略引用
                <input
                  name="model"
                  required
                  defaultValue={data.data.config.model_policy_ref}
                />
              </label>
              <label>
                环境状态
                <select name="status" defaultValue={data.data.status}>
                  <option value="active">运行中</option>
                  <option value="paused">暂停</option>
                  <option value="archived">归档（不可恢复）</option>
                </select>
              </label>
              <label>
                修改原因
                <input name="reason" required maxLength={255} />
              </label>
              <button
                className="button primary"
                disabled={m.busy || data.data.status === "archived"}
              >
                保存为新修订
              </button>
            </div>
          </form>
          <section className="section-card">
            <div className="sectionhead">
              <h3>配置历史</h3>
              <Badge>{data.data.status}</Badge>
            </div>
            <Feedback error={history.error} />
            <Table
              heads={["修订", "原因", "状态"]}
              rows={(history.data || []).map((h) => [
                `r${h.revision}`,
                h.reason,
                h.status,
              ])}
            />
          </section>
        </div>
      )}
    </>
  );
}
export function Agents() {
  const { api } = useSession();
  const { id, refresh } = useProject();
  const data = useLoad(
    (signal) => all<Agent>(api, `/projects/${id}/agents`, signal),
    [id, api],
  );
  const [open, setOpen] = useState(false);
  const m = useMutation(() => {
    setOpen(false);
    data.reload();
    refresh();
  });
  return (
    <>
      <Heading
        title="模拟 Agent 版本"
        actions={
          <button className="button primary" onClick={() => setOpen(true)}>
            发布模拟配置版本
          </button>
        }
      >
        当前所有版本均使用 mock-v1 模拟执行器。发布 v2
        只新增版本记录，不改变模型、工具或推理行为。
      </Heading>
      <Feedback error={data.error || m.error} loading={data.loading} />
      <div className="section-card">
        <Table
          heads={["名称", "版本", "执行器实现", "项目状态", "操作"]}
          rows={(data.data || []).map((a) => [
            a.name,
            a.version,
            a.build_ref,
            <Badge>{a.enabled ? "已启用" : "已停用"}</Badge>,
            <button
              className="button small"
              disabled={m.busy}
              onClick={() => {
                if (
                  a.enabled &&
                  !window.confirm("停用将阻止该版本的新执行，确认继续？")
                )
                  return;
                void m.act(() =>
                  api.send("PUT", `/projects/${id}/agents/${a.id}`, {
                    enabled: !a.enabled,
                  }),
                );
              }}
            >
              {a.enabled ? "停用" : "启用"}
            </button>,
          ])}
        />
      </div>
      {open && (
        <Modal title="发布模拟配置版本" close={() => setOpen(false)}>
          <Feedback error={m.error} />
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget);
              void m.act(() =>
                api.send("POST", `/projects/${id}/agents`, {
                  name: f.get("name"),
                  version: f.get("version"),
                }),
              );
            }}
          >
            <label>
              名称
              <input
                name="name"
                required
                defaultValue="模拟分析助手"
                maxLength={120}
              />
            </label>
            <label>
              版本
              <input name="version" required placeholder="v1" maxLength={40} />
            </label>
            <button className="button primary" disabled={m.busy}>
              发布版本
            </button>
          </form>
        </Modal>
      )}
    </>
  );
}
export function AuditPage() {
  const { api } = useSession();
  const { id } = useProject();
  const [cursor, setCursor] = useState("");
  const data = useLoad(
    (signal) =>
      api.get<Page<Audit>>(
        `/projects/${id}/audit?limit=20${cursor ? "&after=" + cursor : ""}`,
        signal,
      ),
    [id, api, cursor],
  );
  return (
    <>
      <Heading title="操作审计">
        仅展示操作元数据，不包含问题正文、查询结果或凭证。
      </Heading>
      <Feedback error={data.error} loading={data.loading} />
      <div className="section-card">
        <Table
          heads={["时间", "操作者", "操作", "对象", "结果"]}
          rows={(data.data?.items || []).map((a) => [
            new Date(a.created_at * 1000).toLocaleString(),
            short(a.actor_id),
            a.action,
            short(a.target_id),
            <Badge>{a.allowed ? "允许" : "拒绝 · " + a.reason}</Badge>,
          ])}
        />
        <div className="pagination">
          <button
            className="button small"
            disabled={!cursor}
            onClick={() => setCursor("")}
          >
            回到首页
          </button>
          <button
            className="button small"
            disabled={!data.data?.next_cursor}
            onClick={() => setCursor(String(data.data!.next_cursor))}
          >
            下一页
          </button>
        </div>
      </div>
    </>
  );
}
