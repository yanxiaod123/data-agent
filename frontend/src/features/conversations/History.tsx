import { useState } from "react";
import { Link } from "react-router-dom";
import { useProject, useSession } from "../../app/context";
import type { ConversationItem, Page } from "../../shared/api/types";
import { useLoad } from "../../shared/api/useLoad";
import { Badge, Heading, Notice, Table, short } from "../../shared/ui";
export function History() {
  const { id } = useProject();
  const { api } = useSession();
  const [cursor, setCursor] = useState("");
  const [filter, setFilter] = useState("");
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const data = useLoad(
    (signal) =>
      api.get<Page<ConversationItem>>(
        `/projects/${id}/conversations?limit=20${cursor ? "&after=" + cursor : ""}`,
        signal,
      ),
    [id, api, cursor],
  );
  async function remove(c: string) {
    if (!window.confirm("删除此会话？相关内容会立即不可访问。")) return;
    setBusy(true);
    try {
      await api.send("DELETE", `/conversations/${c}`);
      data.reload();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <Heading
        title="会话历史"
        actions={
          <Link className="button primary" to={`/projects/${id}/analysis/new`}>
            ＋ 新建分析
          </Link>
        }
      >
        仅显示当前项目内本人会话，受限内容不会展示旧摘要。
      </Heading>
      <div className="toolbar">
        <input
          className="search"
          aria-label="筛选当前页会话"
          placeholder="按当前页会话编号筛选"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
        <button className="button" onClick={data.reload}>
          刷新列表
        </button>
      </div>
      {(error || data.error) && <Notice error={error || data.error} />}{" "}
      {data.loading && <Notice>正在加载会话…</Notice>}
      <div className="section-card">
        <Table
          heads={["会话编号", "访问状态", "最近活动", "操作"]}
          rows={(data.data?.items || [])
            .filter((c) => c.id.includes(filter))
            .map((c) => [
              <span className="list-id">{short(c.id)}</span>,
              <Badge>
                {c.status === "restricted" ? "范围已变化" : "可访问"}
              </Badge>,
              c.updated_at
                ? new Date(c.updated_at * 1000).toLocaleString()
                : "—",
              <div className="row-actions">
                {c.status !== "restricted" ? (
                  <Link
                    className="button small"
                    to={`/projects/${id}/conversations/${c.id}`}
                  >
                    打开会话
                  </Link>
                ) : (
                  <Link
                    className="button small"
                    to={`/projects/${id}/analysis/new`}
                  >
                    重新选来源
                  </Link>
                )}
                <button
                  className="button small danger"
                  disabled={busy}
                  onClick={() => remove(c.id)}
                >
                  删除
                </button>
              </div>,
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
