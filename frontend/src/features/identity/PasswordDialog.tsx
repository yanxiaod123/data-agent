import { useEffect, useRef, useState } from "react";
import { useSession } from "../../app/context";
import { Notice } from "../../shared/ui";
export function PasswordDialog({ close }: { close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const { api, disconnect } = useSession();
  const [error, setError] = useState<unknown>();
  const [mismatch, setMismatch] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    ref.current?.showModal();
  }, []);
  return (
    <dialog ref={ref} aria-label="修改密码" onCancel={close}>
      <h2>修改密码</h2>
      <p className="subtitle">
        保存后所有现有会话会失效，需要用新密码重新登录。
      </p>
      {Boolean(error) && <Notice error={error} />}
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          const f = new FormData(e.currentTarget);
          if (f.get("new") !== f.get("confirm")) {
            setMismatch(true);
            return;
          }
          setMismatch(false);
          setBusy(true);
          try {
            await api.send("POST", "/auth/password", {
              current_password: f.get("current"),
              new_password: f.get("new"),
            });
            disconnect();
          } catch (e) {
            setError(e);
          } finally {
            setBusy(false);
          }
        }}
      >
        <label>
          当前密码
          <input
            type="password"
            name="current"
            autoComplete="current-password"
            required
            maxLength={128}
          />
        </label>
        <label>
          新密码
          <input
            type="password"
            name="new"
            autoComplete="new-password"
            required
            minLength={12}
            maxLength={128}
          />
        </label>
        <label>
          确认新密码
          <input
            type="password"
            name="confirm"
            autoComplete="new-password"
            required
            minLength={12}
            maxLength={128}
          />
        </label>
        {mismatch && <Notice>两次新密码不一致。</Notice>}
        <footer>
          <button type="button" className="button" onClick={close}>
            取消
          </button>
          <button className="button primary" disabled={busy}>
            保存新密码
          </button>
        </footer>
      </form>
    </dialog>
  );
}
