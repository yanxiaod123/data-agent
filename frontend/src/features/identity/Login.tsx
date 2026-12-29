import { useState } from "react";
import { Client } from "../../shared/api/client";
import { Notice } from "../../shared/ui";
export function Login({
  connect,
  expired,
}: {
  connect: () => void;
  expired: boolean;
}) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  return (
    <main className="access">
      <div className="access-brand">
        <span className="brandmark">✳</span> DataAgent
      </div>
      <section className="access-card">
        <div className="eyebrow">SIGN IN TO YOUR WORKSPACE</div>
        <h1>登录工作空间</h1>
        <p className="subtitle">使用账号和密码进入已授权的项目。</p>
        {expired && <Notice>会话已结束，请重新登录。</Notice>}
        {Boolean(error) && <Notice error={error} />}
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            if (busy) return;
            setBusy(true);
            setError(undefined);
            try {
              await new Client("").send("POST", "/auth/login", {
                username,
                password,
              });
              setPassword("");
              connect();
            } catch (e) {
              setError(e);
            } finally {
              setBusy(false);
            }
          }}
        >
          <label>
            账号
            <input
              autoComplete="username"
              required
              maxLength={120}
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="输入登录账号"
            />
          </label>
          <label>
            密码
            <input
              type="password"
              autoComplete="current-password"
              required
              maxLength={128}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="输入密码"
            />
          </label>
          <button className="button primary" disabled={busy}>
            {busy ? "正在登录…" : "登录"}
          </button>
        </form>
        <p className="hint">账号由管理员开通。忘记密码请联系管理员重置。</p>
      </section>
    </main>
  );
}
