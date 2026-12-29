"""Start the persistent local experience services with file-backed logs."""

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

from demo import DIRECTORY, ROOT, save_json


def identity(port, token, expected):
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/me",
            headers={"Authorization": "Bearer " + token},
        )
        with urllib.request.urlopen(req, timeout=2) as response:
            return json.load(response)["tenant_id"] == expected
    except Exception:
        return False


def listening(port):
    import socket

    with socket.socket() as connection:
        connection.settimeout(0.3)
        return connection.connect_ex(("127.0.0.1", port)) == 0


def registered_worker(pid):
    if not pid:
        return False
    try:
        result = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="],
            capture_output=True,
            text=True,
            check=False,
        )
        return (
            str(ROOT / "scripts/demo.py") in result.stdout and "worker" in result.stdout
        )
    except OSError:
        return False


def spawn(name, arguments, cwd, environment):
    with (DIRECTORY / f"{name}.log").open("ab", buffering=0) as log:
        child = subprocess.Popen(
            arguments,
            cwd=cwd,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    return child


def wait_ready(name, child, ready):
    for _ in range(100):
        if child.poll() is not None:
            raise RuntimeError(f"{name} exited. See data/demo/{name}.log")
        if ready():
            return
        time.sleep(0.2)
    raise RuntimeError(f"{name} not ready. See data/demo/{name}.log")


def main():
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/demo.py"), "prepare"], cwd=ROOT, check=True
    )
    manifest = json.loads((DIRECTORY / "manifest.json").read_text())
    token = json.loads((DIRECTORY / "sessions.json").read_text())["tokens"]["admin"]
    registry = DIRECTORY / "services.json"
    state = json.loads(registry.read_text()) if registry.exists() else {}
    environment = dict(os.environ, DATA_AGENT_API_TARGET="http://127.0.0.1:8000")
    for name, port, arguments, cwd in [
        ("api", 8000, [sys.executable, str(ROOT / "scripts/demo.py"), "api"], ROOT),
        (
            "frontend",
            5173,
            [
                shutil.which("node") or "node",
                str(ROOT / "frontend/node_modules/vite/bin/vite.js"),
                "--host",
                "127.0.0.1",
                "--port",
                "5173",
                "--strictPort",
            ],
            ROOT / "frontend",
        ),
    ]:
        if listening(port):
            if not identity(port, token, manifest["tenant_id"]):
                raise RuntimeError(
                    f"Port {port} belongs to a different or unavailable environment. It was not stopped."
                )
        else:
            child = spawn(name, arguments, cwd, environment)
            state[name] = child.pid
            save_json(registry, state)
            wait_ready(
                name, child, lambda: identity(port, token, manifest["tenant_id"])
            )
        print(f"{name} ready at http://127.0.0.1:{port}", flush=True)
    if not registered_worker(state.get("worker")):
        child = spawn(
            "worker",
            [sys.executable, str(ROOT / "scripts/demo.py"), "worker"],
            ROOT,
            environment,
        )
        state["worker"] = child.pid
        save_json(registry, state)
        time.sleep(0.5)
        if child.poll() is not None:
            raise RuntimeError("Worker exited. See data/demo/worker.log")
    print("worker ready; background logs and PIDs saved in data/demo/", flush=True)
    print("Credentials: data/demo/accounts.md", flush=True)
    print(
        f"Project: http://127.0.0.1:5173/projects/{manifest['project_id']}/analysis",
        flush=True,
    )


if __name__ == "__main__":
    main()
