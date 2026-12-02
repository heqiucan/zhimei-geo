"""Temporary Cloudflare Quick Tunnel share launcher for ZhiMei GEO preview.

Uses an isolated SQLite preview database under tmp/share-runtime/ and clears
all external model keys so local PostgreSQL and credentials are never exposed.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import time
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "tmp" / "share-runtime"
STATE = RUNTIME / "session.json"
STOP = RUNTIME / "stop.request"
SERVER_LOG = RUNTIME / "server.log"
TUNNEL_LOG = RUNTIME / "tunnel.log"
CLOUDFLARED = RUNTIME / "cloudflared.exe"


def read_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_state(state: dict) -> None:
    RUNTIME.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".pending")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(STATE)


def serve() -> None:
    RUNTIME.mkdir(parents=True, exist_ok=True)
    if not CLOUDFLARED.is_file():
        raise RuntimeError(f"Missing cloudflared binary at {CLOUDFLARED}")
    if not (ROOT / "frontend" / "dist" / "index.html").is_file():
        raise RuntimeError("Frontend build missing; run npm run build in frontend/ first.")

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    STOP.unlink(missing_ok=True)
    share_db_path = (RUNTIME / "share_demo.sqlite3").resolve()
    share_db_url = f"sqlite:///{share_db_path.as_posix()}"

    env = os.environ.copy()
    env.update(
        {
            "APP_ENV": "share_preview",
            "DATABASE_URL": share_db_url,
            "JWT_SECRET_KEY": secrets.token_urlsafe(32),
            "DEEPSEEK_API_KEY": "",
            "ZHIPU_API_KEY": "",
            "DOUBAO_API_KEY": "",
            "KIMI_API_KEY": "",
            "ALERT_WEBHOOK_URL": "",
            "PYTHONIOENCODING": "utf-8",
        }
    )

    state = {
        "status": "initializing",
        "port": port,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    write_state(state)

    # Seed isolated preview database (never touches local PostgreSQL)
    init_res = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "init_db.py"), "--seed-demo"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if init_res.returncode != 0:
        state.update({"status": "failed", "error": init_res.stderr or init_res.stdout})
        write_state(state)
        raise RuntimeError(f"Failed to seed isolated share DB: {init_res.stderr}")

    children: list[subprocess.Popen] = []
    hidden = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    opener = build_opener(ProxyHandler({}))

    try:
        with SERVER_LOG.open("w", encoding="utf-8") as s_log, TUNNEL_LOG.open("w", encoding="utf-8") as t_log:
            server = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", str(port)],
                cwd=ROOT,
                env=env,
                stdout=s_log,
                stderr=subprocess.STDOUT,
                **hidden,
            )
            children.append(server)
            deadline = time.monotonic() + 25
            while True:
                if server.poll() is not None:
                    raise RuntimeError("Share backend exited early; inspect tmp/share-runtime/server.log")
                try:
                    with opener.open(f"http://127.0.0.1:{port}/api/health", timeout=1) as resp:
                        if json.load(resp).get("service") == "zhimei-geo":
                            break
                except (OSError, ValueError):
                    pass
                if time.monotonic() > deadline:
                    raise RuntimeError("Share backend startup timed out.")
                time.sleep(0.3)

            state.update({"status": "connecting", "server_pid": server.pid})
            write_state(state)

            tunnel = subprocess.Popen(
                [
                    str(CLOUDFLARED),
                    "tunnel",
                    "--url",
                    f"http://127.0.0.1:{port}",
                    "--protocol",
                    "http2",
                    "--no-autoupdate",
                ],
                cwd=RUNTIME,
                stdout=t_log,
                stderr=subprocess.STDOUT,
                **hidden,
            )
            children.append(tunnel)
            state["tunnel_pid"] = tunnel.pid
            write_state(state)

            while not STOP.exists():
                if server.poll() is not None or tunnel.poll() is not None:
                    raise RuntimeError("Share backend or tunnel process exited unexpectedly.")
                log_text = TUNNEL_LOG.read_text(encoding="utf-8", errors="replace")
                match = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", log_text)
                if match and not state.get("public_url"):
                    state["public_url"] = match.group(0)
                    write_state(state)
                if match and "Registered tunnel connection" in log_text and state["status"] != "running":
                    state["status"] = "running"
                    write_state(state)
                time.sleep(0.8)

            state["status"] = "stopped"
    except Exception as exc:
        state.update({"status": "failed", "error": str(exc)})
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)
        state["stopped_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        write_state(state)


def main() -> int:
    parser = argparse.ArgumentParser(description="智媒 GEO Cloudflare 临时分享控制脚本")
    parser.add_argument("action", choices=["serve", "status", "stop"])
    args = parser.parse_args()
    if args.action == "serve":
        serve()
        return 0
    if args.action == "stop":
        RUNTIME.mkdir(parents=True, exist_ok=True)
        STOP.write_text("stop", encoding="utf-8")
        print("已发送停止信号，临时分享服务将在 1～2 秒内退出。")
        return 0
    print(json.dumps(read_state(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
