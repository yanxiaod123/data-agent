export class ApiError extends Error {
  constructor(
    public code: string,
    public status = 0,
  ) {
    super(code);
  }
}
export const messages: Record<string, string> = {
  INVALID_CREDENTIALS:
    "账号或密码不正确，或登录暂不可用。多次失败后请稍后重试。",
  BROWSER_REQUEST_REQUIRED: "请求来源校验未通过，请刷新页面重试。",
  AUTH_REQUIRED: "会话已过期，请重新连接。",
  NOT_FOUND: "内容不存在或当前身份不可访问。",
  SCOPE_CHANGED: "当前来源权限已变化，历史内容已隐藏。请重新选择来源。",
  ACTION_DENIED: "当前身份没有此操作权限。",
  RUN_ACTIVE: "此会话已有任务，请查看正在执行的任务。",
  KEY_REUSED: "同一幂等键对应了不同输入，请先完成原提交。",
  BUDGET_EXCEEDED: "活跃任务已达到额度，请等待完成或取消已有任务。",
  VERSION_DISABLED: "Agent 版本已停用，请选择可用版本新建会话。",
  REVISION_CONFLICT: "配置已被更新，请刷新最新修订后重新修改。",
  NETWORK_ERROR: "连接暂时中断，请检查服务后重试。",
  POLICY_UNAVAILABLE: "服务暂时不可用，请稍后重试。",
  INVALID_INPUT: "输入格式不正确，请检查所有必填字段。",
  CONFLICT: "对象已存在或发生并发冲突，请刷新后重试。",
  DEADLINE_EXCEEDED: "任务超过执行时限。",
  ACCESS_REVOKED: "任务执行权限已撤销。",
  SELF_ADMIN_CHANGE: "不能撤销或降级自己的项目管理权限。",
};
export function explain(error: unknown) {
  return error instanceof ApiError
    ? messages[error.code] || `操作未完成（${error.code}）`
    : "操作未完成，请检查服务连接后重试。";
}
export class Client {
  constructor(
    public token: string,
    private unauthorized: () => void = () => {},
  ) {}
  async request<T>(path: string, options: RequestInit = {}): Promise<T> {
    let r: Response;
    try {
      r = await fetch("/v1" + path, {
        ...options,
        headers: {
          ...(this.token && this.token !== "cookie"
            ? { Authorization: `Bearer ${this.token}` }
            : {}),
          "X-Requested-With": "DataAgent",
          ...(options.body ? { "Content-Type": "application/json" } : {}),
          ...options.headers,
        },
        cache: "no-store",
      });
    } catch (e) {
      if ((e as Error).name === "AbortError") throw e;
      throw new ApiError("NETWORK_ERROR");
    }
    if (!r.ok) {
      const body = await r.json().catch(() => null);
      if (r.status === 401 && !options.signal?.aborted) this.unauthorized();
      throw new ApiError(body?.error?.code || `HTTP_${r.status}`, r.status);
    }
    return r.status === 204 ? (undefined as T) : await r.json();
  }
  get<T>(path: string, signal?: AbortSignal) {
    return this.request<T>(path, { signal });
  }
  send<T>(
    method: string,
    path: string,
    body?: unknown,
    headers?: Record<string, string>,
  ) {
    return this.request<T>(path, {
      method,
      body: body === undefined ? undefined : JSON.stringify(body),
      headers,
    });
  }
}
export async function all<T>(
  api: Client,
  path: string,
  signal?: AbortSignal,
): Promise<T[]> {
  const items: T[] = [];
  let cursor: string | number | null = null;
  do {
    const page: { items: T[]; next_cursor: string | number | null } =
      await api.get<{ items: T[]; next_cursor: string | number | null }>(
        path +
          (path.includes("?") ? "&" : "?") +
          "limit=100" +
          (cursor ? `&after=${encodeURIComponent(cursor)}` : ""),
        signal,
      );
    items.push(...page.items);
    cursor = page.next_cursor;
  } while (cursor !== null);
  return items;
}
