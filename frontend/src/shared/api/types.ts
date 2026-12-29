export interface Principal {
  user_id: string;
  tenant_id: string;
  tenant_role: string;
  display_name?: string;
  username?: string | null;
}
export interface Project {
  id: string;
  name: string;
}
export interface Page<T> {
  items: T[];
  next_cursor: string | number | null;
}
export interface Agent {
  id: string;
  name: string;
  version: string;
  enabled?: boolean;
  build_ref?: string;
}
export interface Source {
  id: string;
  name: string;
  kind: "dataset" | "knowledge";
  source_version: string;
  actions: string[];
  scope?: Record<string, unknown>;
  status?: string;
}
export interface Workspace {
  project_id: string;
  environment_id: string;
  status: string;
  actions: string[];
  sources: Source[];
  agent_versions: Agent[];
}
export type Status =
  | "queued"
  | "running"
  | "waiting_approval"
  | "cancelling"
  | "succeeded"
  | "failed"
  | "cancelled"
  | "expired";
export const active = (s: Status) =>
  ["queued", "running", "waiting_approval", "cancelling"].includes(s);
export const statusText: Record<Status, string> = {
  queued: "排队中",
  running: "执行中",
  waiting_approval: "等待审批",
  cancelling: "正在停止",
  succeeded: "已完成",
  failed: "执行失败",
  cancelled: "已取消",
  expired: "已超时",
};
export interface Run {
  run_id: string;
  conversation_id: string;
  status: Status;
  error_code: string | null;
  result: {
    mock?: boolean;
    text: string;
    sources?: {
      source_id: string;
      rows: Record<string, unknown>[];
      truncated: boolean;
    }[];
  } | null;
  last_event_id: number;
}
export interface Conversation {
  id: string;
  agent_version_id: string;
  source_ids: string[];
  messages: { id: string; run_id: string; role: string; content: string }[];
  active_run: Run | null;
}
export interface ConversationItem {
  id: string;
  status: string;
  agent_version_id?: string;
  source_ids?: string[];
  updated_at?: number;
}
export interface Member {
  id: string;
  user_id: string;
  role: string;
  status: string;
}
export interface Environment {
  id: string;
  revision: number;
  status: string;
  config: {
    limits: {
      run_seconds: number;
      query_seconds: number;
      max_rows: number;
      max_result_bytes: number;
    };
    storage_ref: string;
    model_policy_ref: string;
  };
}
export interface Resource extends Source {
  connector_ref?: string;
  secret_ref?: string | null;
}
export interface Grant {
  id: string;
  subject_kind: string;
  subject_id: string;
  action: string;
  effect: string;
  constraints: Record<string, unknown>;
  expires_at: number | null;
}
export interface Audit {
  id: string;
  created_at: number;
  actor_id: string;
  action: string;
  target_id: string;
  allowed: boolean;
  reason: string;
}
