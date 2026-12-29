"""Smoke-check the running demo via the same-origin frontend proxy."""

import json
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]


def main():
    directory = ROOT / "data/demo"
    manifest = json.loads((directory / "manifest.json").read_text())
    tokens = json.loads((directory / "sessions.json").read_text())["tokens"]
    with httpx.Client(base_url="http://127.0.0.1:5173/v1", timeout=30) as client:

        def call(role, method, path, body=None, extra=None):
            response = client.request(
                method,
                path,
                headers={"Authorization": "Bearer " + tokens[role], **(extra or {})},
                json=body,
            )
            return response

        pid = manifest["project_id"]
        report = {}
        for role in ["east", "national"]:
            workspace = call(role, "GET", f"/projects/{pid}/workspace")
            assert workspace.status_code == 200
            assert len(workspace.json()["sources"]) == 1
            response = call(
                role,
                "POST",
                f"/projects/{pid}/conversations",
                {
                    "agent_version_id": manifest["agent_version_id"],
                    "source_ids": [manifest["resource_id"]],
                },
            )
            assert response.status_code == 201
            cid = response.json()["id"]
            response = call(
                role,
                "POST",
                f"/conversations/{cid}/runs",
                {"message": "展示当前授权范围内的销售月报数据（联调验证）"},
                {"Idempotency-Key": "smoke-" + cid},
            )
            assert response.status_code == 202
            rid = response.json()["run_id"]
            observed = []
            for _ in range(150):
                state = call(role, "GET", f"/runs/{rid}").json()
                if state["status"] not in observed:
                    observed.append(state["status"])
                if state["status"] == "succeeded":
                    break
                assert state["status"] in {"queued", "running"}, state
                time.sleep(0.2)
            assert state["status"] == "succeeded"
            assert "running" in observed
            rows = state["result"]["sources"][0]["rows"]
            assert len(rows) == (4 if role == "east" else 8)
            assert all("internal_note" not in row for row in rows)
            if role == "east":
                assert {row["region"] for row in rows} == {"华东"}
                assert {row["owner"] for row in rows} == {"***"}
            else:
                assert {row["region"] for row in rows} == {"华东", "华北"}
                assert all(row["owner"] != "***" for row in rows)
            history = call(role, "GET", f"/conversations/{cid}").json()
            assert len(history["messages"]) == 2
            events = call(role, "GET", f"/runs/{rid}/events?follow=false")
            assert events.status_code == 200 and "run.succeeded" in events.text
            report[role] = {
                "conversation_id": cid,
                "run_id": rid,
                "rows": len(rows),
                "observed": observed,
            }
        assert (
            call(
                "national", "GET", f"/conversations/{report['east']['conversation_id']}"
            ).status_code
            == 404
        )
        admin = call("admin", "GET", f"/projects/{pid}/workspace").json()
        assert admin["actions"] == ["project.manage"] and admin["sources"] == []
        assert call("admin", "GET", f"/projects/{pid}/resources").status_code == 200
        assert call("east", "GET", f"/projects/{pid}/resources").status_code == 403
        assert call("admin", "GET", f"/projects/{pid}/audit").status_code == 403
        assert call("auditor", "GET", f"/projects/{pid}/audit").status_code == 200
        assert call("auditor", "GET", f"/projects/{pid}/resources").status_code == 403
        national_id = report["national"]["conversation_id"]
        response = call(
            "national",
            "POST",
            f"/conversations/{national_id}/runs",
            {"message": "取消演示任务"},
            {"Idempotency-Key": "cancel-" + national_id},
        )
        rid = response.json()["run_id"]
        until = time.monotonic() + 15
        while time.monotonic() < until:
            if call("national", "GET", f"/runs/{rid}").json()["status"] == "running":
                break
            time.sleep(0.1)
        response = call("national", "POST", f"/runs/{rid}/cancel")
        assert response.json()["status"] == "cancelling"
        while time.monotonic() < until:
            final = call("national", "GET", f"/runs/{rid}").json()
            if final["status"] == "cancelled":
                break
            time.sleep(0.2)
        assert final["status"] == "cancelled" and final["result"] is None
        report["cancelled_run"] = rid
        (directory / "verification.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2)
        )
        print(
            "Live demo verified via frontend proxy: east 4 masked rows, national 8 rows, history, SSE, cancellation and role boundaries."
        )


if __name__ == "__main__":
    main()
