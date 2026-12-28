import type { ReactNode } from "react";
import { explain } from "../api/client";
export function Notice({
  error,
  children,
}: {
  error?: unknown;
  children?: ReactNode;
}) {
  return (
    <div className="notice" role={error ? "alert" : "status"}>
      {error ? explain(error) : children}
    </div>
  );
}
export function Heading({
  title,
  children,
  actions,
}: {
  title: string;
  children?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="pagehead">
      <div>
        <div className="eyebrow">WORKSPACE / DATAAGENT</div>
        <h1>{title}</h1>
        <p className="subtitle">{children}</p>
      </div>
      {actions}
    </div>
  );
}
export function Badge({ children }: { children: ReactNode }) {
  return <span className="badge">{children}</span>;
}
export function short(id: string) {
  return id.slice(0, 8);
}
export function Table({
  heads,
  rows,
}: {
  heads: string[];
  rows: ReactNode[][];
}) {
  return (
    <div className="tablewrap">
      <table>
        <thead>
          <tr>
            {heads.map((h) => (
              <th key={h}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              {row.map((cell, j) => (
                <td key={j}>{cell}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && <p className="empty-small">暂无记录</p>}
    </div>
  );
}
