import { Link } from "react-router-dom";
import { useProject, useSession } from "../../app/context";
import { all } from "../../shared/api/client";
import type { ConversationItem } from "../../shared/api/types";
import { useLoad } from "../../shared/api/useLoad";
import { Heading, Notice, Badge, Table, short } from "../../shared/ui";
export function Dashboard() {
  const { api } = useSession();
  const { id, workspace, lastConversation } = useProject();
  const data = useLoad(
    (signal) =>
      all<ConversationItem>(api, `/projects/${id}/conversations`, signal),
    [id, api],
  );
  const rows = (data.data || []).sort(
    (a, b) => (b.updated_at || 0) - (a.updated_at || 0),
  );
  const resume =
    rows.find((c) => c.id === lastConversation && c.status === "active")?.id ||
    rows.find((c) => c.status === "active")?.id;
  return (
    <>
      <Heading
        title="分析工作台"
        actions={
          <Link className="button primary" to={`/projects/${id}/analysis/new`}>
            ＋ 新建分析
          </Link>
        }
      >
        查看当前项目的分析入口、最近会话与可用资源。
      </Heading>
      <div className="statrow">
        <div className="stat">
          <span>可用来源</span>
          <strong>{workspace.sources.length}</strong>
        </div>
        <div className="stat">
          <span>可用 Agent 版本</span>
          <strong>{workspace.agent_versions.length}</strong>
        </div>
        <div className="stat">
          <span>本人会话</span>
          <strong>{data.data?.length ?? "—"}</strong>
        </div>
      </div>
      {Boolean(data.error) && <Notice error={data.error} />}{" "}
      {data.loading && <Notice>正在加载最近分析…</Notice>}
      {resume && (
        <div className="scopebar">
          <span>继续处理已有问题，或开启独立的新分析。</span>
          <Link
            className="button right"
            to={`/projects/${id}/conversations/${resume}`}
          >
            继续当前分析 →
          </Link>
        </div>
      )}
      <section className="section-card">
        <div className="sectionhead">
          <h3>最近分析</h3>
          <Link to={`/projects/${id}/conversations`}>全部会话 ↗</Link>
        </div>
        <Table
          heads={["会话编号", "访问状态", "最近活动", "操作"]}
          rows={rows
            .slice(0, 8)
            .map((c) => [
              short(c.id),
              <Badge>
                {c.status === "restricted" ? "来源范围已变化" : "可访问"}
              </Badge>,
              c.updated_at
                ? new Date(c.updated_at * 1000).toLocaleString()
                : "—",
              c.status === "restricted" ? (
                <Link to={`/projects/${id}/analysis/new`}>重新选择来源</Link>
              ) : (
                <Link to={`/projects/${id}/conversations/${c.id}`}>
                  打开会话
                </Link>
              ),
            ])}
        />
      </section>
      <p className="subtitle">
        “新建分析”打开空白编辑页；此工作台保留会话入口，不会重置已有分析。
      </p>
    </>
  );
}
