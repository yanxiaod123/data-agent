import { useEffect, useMemo, useState } from "react";
import {
  BrowserRouter,
  Link,
  NavLink,
  Navigate,
  Outlet,
  Route,
  Routes,
  useNavigate,
  useLocation,
  useParams,
} from "react-router-dom";
import { Client, all } from "../shared/api/client";
import type { Principal, Project, Workspace } from "../shared/api/types";
import { useLoad } from "../shared/api/useLoad";
import { Heading, Notice, short } from "../shared/ui";
import { Session, ProjectState, useSession } from "./context";
import { Login } from "../features/identity/Login";
import { PasswordDialog } from "../features/identity/PasswordDialog";
import { Dashboard } from "../features/conversations/Dashboard";
import { Analysis } from "../features/conversations/Analysis";
import { History } from "../features/conversations/History";
import {
  Resources,
  Members,
  EnvironmentPage,
  Agents,
  AuditPage,
} from "../features/environments/Pages";

export default function App() {
  const [token, setToken] = useState("");
  const [expired, setExpired] = useState(false);
  const [restoring, setRestoring] = useState(true);
  useEffect(() => {
    const c = new AbortController();
    new Client("cookie")
      .get("/me", c.signal)
      .then(() => {
        if (!c.signal.aborted) setToken("cookie");
      })
      .catch(() => {})
      .finally(() => {
        if (!c.signal.aborted) setRestoring(false);
      });
    return () => c.abort();
  }, []);
  if (restoring)
    return (
      <main className="page">
        <Notice>正在恢复登录会话…</Notice>
      </main>
    );
  return (
    <BrowserRouter>
      {token ? (
        <Connected
          key={token}
          token={token}
          disconnect={() => {
            setToken((current) => (current === token ? "" : current));
            setExpired(true);
          }}
        />
      ) : (
        <Login
          expired={expired}
          connect={() => {
            setExpired(false);
            setToken("cookie");
          }}
        />
      )}
    </BrowserRouter>
  );
}
function Connected({
  token,
  disconnect,
}: {
  token: string;
  disconnect: () => void;
}) {
  const api = useMemo(() => new Client(token, disconnect), [token]);
  const data = useLoad(
    async (signal) => {
      const [me, projects] = await Promise.all([
        api.get<Principal>("/me", signal),
        all<Project>(api, "/projects", signal),
      ]);
      return { me, projects };
    },
    [api],
  );
  if (data.error)
    return (
      <main className="page">
        <Notice error={data.error} />
        <button className="button" onClick={disconnect}>
          重新连接
        </button>
      </main>
    );
  if (!data.data)
    return (
      <main className="page">
        <Notice>正在加载项目空间…</Notice>
      </main>
    );
  const { me, projects } = data.data;
  return (
    <Session.Provider
      value={{ api, me, projects, disconnect, refresh: data.reload }}
    >
      <Routes>
        <Route path="/projects/:projectId/*" element={<ProjectBoundary />} />
        <Route
          path="*"
          element={
            projects.length ? (
              <Navigate replace to={`/projects/${projects[0].id}/analysis`} />
            ) : (
              <NoProjects />
            )
          }
        />
      </Routes>
    </Session.Provider>
  );
}
function NoProjects() {
  const { api, me, refresh, disconnect } = useSession();
  const [name, setName] = useState("");
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  return (
    <main className="page">
      <Heading title="还没有可用项目">
        有效项目成员关系建立后，你的工作空间会显示在这里。
      </Heading>
      {Boolean(error) && <Notice error={error} />}{" "}
      {me.tenant_role === "admin" && (
        <form
          className="section-card formgroup"
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            try {
              await api.send("POST", "/projects", { name });
              refresh();
            } catch (e) {
              setError(e);
            } finally {
              setBusy(false);
            }
          }}
        >
          <label>
            项目名称
            <input
              required
              maxLength={120}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <button disabled={busy} className="button primary">
            创建项目
          </button>
        </form>
      )}
      <button
        className="button"
        onClick={async () => {
          try {
            await api.send("POST", "/auth/logout");
          } catch {
            // Clear the page even if logout cannot reach the server.
          } finally {
            disconnect();
          }
        }}
      >
        退出
      </button>
    </main>
  );
}
function ProjectBoundary() {
  const { projectId } = useParams();
  const { projects } = useSession();
  if (!projects.some((p) => p.id === projectId))
    return (
      <main className="page">
        <Notice>当前项目不存在或不可访问。</Notice>
        <Link to="/">返回项目列表</Link>
      </main>
    );
  return <ProjectShell key={projectId} id={projectId!} />;
}
function ProjectShell({ id }: { id: string }) {
  const { api, projects, me, disconnect } = useSession();
  const nav = useNavigate();
  const location = useLocation();
  const [lastConversation, rememberConversation] = useState<string>();
  const [passwordOpen, setPasswordOpen] = useState(false);
  const [workspace, setWorkspace] = useState<Workspace>();
  const [error, setError] = useState<unknown>();
  const [rev, refresh] = useState(0);
  useEffect(() => {
    const c = new AbortController();
    let stopped = false;
    async function load() {
      try {
        const w = await api.get<Workspace>(
          `/projects/${id}/workspace`,
          c.signal,
        );
        if (!stopped) {
          setWorkspace(w);
          setError(undefined);
        }
      } catch (e) {
        if (!stopped) {
          setWorkspace(undefined);
          setError(e);
        }
      }
    }
    void load();
    const timer = setInterval(load, 5000);
    return () => {
      stopped = true;
      c.abort();
      clearInterval(timer);
    };
  }, [id, api, rev]);
  if (error)
    return (
      <main className="page">
        <Notice error={error} />
        <Link to="/">返回项目列表</Link>
        <button className="button" onClick={() => refresh((v) => v + 1)}>
          重试
        </button>
      </main>
    );
  if (!workspace)
    return (
      <main className="page">
        <Notice>正在核对项目权限…</Notice>
      </main>
    );
  const manage = workspace.actions.includes("project.manage"),
    audit = workspace.actions.includes("audit.read");
  const analyze =
    (!manage && !audit) ||
    workspace.sources.some((s) =>
      s.actions.some((a) => a === "query" || a === "read"),
    );
  const items = [
    ...(analyze
      ? [
          ["analysis", "◫", "分析工作台"],
          ["conversations", "◷", "会话历史"],
        ]
      : []),
    ...(manage
      ? [
          ["settings/resources", "▦", "数据与知识"],
          ["settings/members", "♧", "成员与权限"],
          ["settings/environment", "⚙", "项目运行配置"],
          ["settings/agents", "◈", "模拟 Agent 版本"],
        ]
      : []),
    ...(audit ? [["audit", "≡", "操作审计"]] : []),
  ];
  return (
    <ProjectState.Provider
      value={{
        id,
        workspace,
        lastConversation,
        rememberConversation,
        refresh: () => refresh((v) => v + 1),
      }}
    >
      <div className="shell">
        <aside className="sidebar">
          <Link className="brand" to={`/projects/${id}/analysis`}>
            <span className="brandmark">✳</span>
            <span>
              DataAgent<small>INSIGHT WITH EVIDENCE</small>
            </span>
          </Link>
          <label className="project">
            <span>项目空间</span>
            <select
              aria-label="项目"
              value={id}
              onChange={(e) =>
                nav(
                  `/projects/${e.target.value}/${manage ? "settings/resources" : "analysis"}`,
                )
              }
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
          {analyze && (
            <Link className="new" to={`/projects/${id}/analysis/new`}>
              ＋　新建分析
            </Link>
          )}
          <nav>
            {items.map(([path, icon, label]) => (
              <NavLink
                key={path}
                end={path === "conversations"}
                to={`/projects/${id}/${path}`}
                className={({ isActive }) =>
                  "navbutton " + (isActive ? "active" : "")
                }
              >
                <span className="icon">{icon}</span>
                {label}
              </NavLink>
            ))}
          </nav>
          <div className="sidebottom">
            <span className="secure">◉　项目空间已隔离</span>
            <br />
            数据按当前成员权限访问
            <br />
            个人会话仅本人可见
          </div>
        </aside>
        <main className="main">
          <header className="topbar">
            <div className="breadcrumb">
              工作空间　/　<b>{projects.find((p) => p.id === id)?.name}</b>
              <select
                className="mobile-menu"
                aria-label="页面导航"
                value=""
                onChange={(e) => nav(`/projects/${id}/${e.target.value}`)}
              >
                <option value="" disabled>
                  页面导航
                </option>
                {items.map(([path, , label]) => (
                  <option key={path} value={path}>
                    {label}
                  </option>
                ))}
              </select>
            </div>
            <div className="topright">
              <span className="prototype">M1 / M2 · 真实接口</span>
              <span className="avatar" title={me.user_id}>
                {me.display_name || short(me.user_id)}
              </span>
              {me.username && (
                <button
                  className="button small"
                  onClick={() => setPasswordOpen(true)}
                >
                  修改密码
                </button>
              )}
              <button
                className="button small"
                onClick={async () => {
                  try {
                    await api.send("POST", "/auth/logout");
                  } catch {
                    // Always clear local credentials if the service is unreachable.
                  } finally {
                    disconnect();
                  }
                }}
              >
                退出
              </button>
            </div>
          </header>
          <div className="page">
            <Routes>
              {analyze && (
                <>
                  <Route path="analysis" element={<Dashboard />} />
                  <Route
                    path="analysis/new"
                    element={<Analysis key={location.key} />}
                  />
                  <Route path="conversations" element={<History />} />
                  <Route
                    path="conversations/:conversationId"
                    element={<Analysis key={location.pathname} />}
                  />
                </>
              )}
              {!analyze && (
                <Route
                  path="analysis/*"
                  element={
                    <Navigate
                      replace
                      to={`/projects/${id}/${manage ? "settings/resources" : "audit"}`}
                    />
                  }
                />
              )}
              {manage && (
                <>
                  <Route path="settings/resources" element={<Resources />} />
                  <Route path="settings/members" element={<Members />} />
                  <Route
                    path="settings/environment"
                    element={<EnvironmentPage />}
                  />
                  <Route path="settings/agents" element={<Agents />} />
                </>
              )}
              {audit && <Route path="audit" element={<AuditPage />} />}
              <Route
                path="*"
                element={
                  <Notice>当前页面不可用，或你没有访问此操作的权限。</Notice>
                }
              />
            </Routes>
            <Outlet />
            {passwordOpen && (
              <PasswordDialog close={() => setPasswordOpen(false)} />
            )}
          </div>
        </main>
      </div>
    </ProjectState.Provider>
  );
}
