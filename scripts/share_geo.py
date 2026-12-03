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
    share_db_path.unlink(missing_ok=True)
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

    # Seed isolated preview database + fictional showcase records (never touches local PostgreSQL)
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

    showcase_res = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "share_geo.py"), "seed-showcase"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if showcase_res.returncode != 0:
        state.update({"status": "failed", "error": showcase_res.stderr or showcase_res.stdout})
        write_state(state)
        raise RuntimeError(f"Failed to seed showcase data: {showcase_res.stderr}")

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

            tunnel = None
            provider = "cloudflare"
            if CLOUDFLARED.is_file():
                tunnel = subprocess.Popen(
                    [
                        str(CLOUDFLARED),
                        "tunnel",
                        "--url",
                        f"http://127.0.0.1:{port}",
                        "--protocol",
                        "quic",
                        "--no-autoupdate",
                    ],
                    cwd=RUNTIME,
                    stdout=t_log,
                    stderr=subprocess.STDOUT,
                    **hidden,
                )
                children.append(tunnel)
                state.update({"tunnel_pid": tunnel.pid, "provider": provider})
                write_state(state)

                cf_deadline = time.monotonic() + 14
                while time.monotonic() < cf_deadline and not STOP.exists():
                    if tunnel.poll() is not None:
                        break
                    log_text = TUNNEL_LOG.read_text(encoding="utf-8", errors="replace")
                    match = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", log_text)
                    if match and "Registered tunnel connection" in log_text:
                        state.update({"public_url": match.group(0), "status": "running"})
                        write_state(state)
                        break
                    time.sleep(0.5)

            if state.get("status") != "running" and not STOP.exists():
                # Fallback to Pinggy (port 443 HTTPS SSH tunnel, fast & unthrottled) when Cloudflare 429 throttles
                if tunnel is not None and tunnel.poll() is None:
                    tunnel.terminate()
                    try:
                        tunnel.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        tunnel.kill()
                provider = "pinggy"
                t_log.write("\n[share_geo] Cloudflare unavailable/429, falling back to Pinggy HTTPS tunnel...\n")
                t_log.flush()
                tunnel = subprocess.Popen(
                    [
                        "ssh",
                        "-p",
                        "443",
                        "-T",
                        "-o",
                        "StrictHostKeyChecking=no",
                        "-o",
                        "UserKnownHostsFile=NUL",
                        "-o",
                        "ExitOnForwardFailure=yes",
                        "-o",
                        "ServerAliveInterval=30",
                        "-R",
                        f"0:127.0.0.1:{port}",
                        "qr@a.pinggy.io",
                    ],
                    cwd=RUNTIME,
                    stdin=subprocess.DEVNULL,
                    stdout=t_log,
                    stderr=subprocess.STDOUT,
                    **hidden,
                )
                children.append(tunnel)
                state.update({"tunnel_pid": tunnel.pid, "provider": provider})
                write_state(state)

            while not STOP.exists():
                if server.poll() is not None or (tunnel is not None and tunnel.poll() is not None):
                    raise RuntimeError("Share backend or tunnel process exited unexpectedly.")
                log_text = TUNNEL_LOG.read_text(encoding="utf-8", errors="replace")
                if provider == "cloudflare":
                    match = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", log_text)
                    if match and not state.get("public_url"):
                        state["public_url"] = match.group(0)
                        write_state(state)
                    if match and "Registered tunnel connection" in log_text and state["status"] != "running":
                        state["status"] = "running"
                        write_state(state)
                else:
                    match = re.search(r"https://[a-z0-9.-]+\.free\.pinggy\.link", log_text)
                    if match and state["status"] != "running":
                        state.update({"public_url": match.group(0), "status": "running"})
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


def seed_showcase() -> None:
    """Populate realistic fictional showcase records in isolated share_demo.sqlite3 only."""
    if os.environ.get("APP_ENV") != "share_preview":
        raise RuntimeError("seed-showcase may only run inside APP_ENV=share_preview.")
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    from datetime import datetime, timedelta, timezone
    from sqlalchemy import select

    from backend.app.core.database import configure_database, get_session_factory
    from backend.app.core.models import (
        GeoDraft,
        GeoDraftRevision,
        GeoProject,
        GeoPublication,
        GeoTask,
        GeoTaskEvent,
        Organization,
        User,
    )
    from backend.app.core.security import CurrentUser
    from backend.app.infra.guardrails.engine import scan_medical_text
    from backend.app.modules.geo_monitor import schemas as m_schemas, service as m_service
    from backend.app.modules.knowledge import schemas as k_schemas, service as k_service

    configure_database(os.environ["DATABASE_URL"])
    with get_session_factory()() as db:
        org = db.scalar(select(Organization))
        user = db.scalar(select(User).where(User.email == "admin@demo-clinic.local"))
        project = db.scalar(select(GeoProject).where(GeoProject.city == "上海"))
        if not (org and user and project):
            return

        current = CurrentUser(
            user_id=user.id,
            email=user.email,
            full_name=user.full_name,
            org_id=org.id,
            org_name=org.name,
            role="org_admin",
            allowed_project_ids=(),
        )

        # 1. Authoritative medical facts (2 approved + 1 draft awaiting review)
        expires_ok = datetime.now(timezone.utc) + timedelta(days=320)
        s1 = k_service.create_source(
            db,
            current,
            project.id,
            k_schemas.KnowledgeSourceCreateRequest(
                title="2026上海静安院执业资质与热玛吉官方四维验真公示（虚构演示）",
                category="机构执业资质",
                approval_number="沪医广〔2026〕第01-08-0012号（演示）",
                expires_at=expires_ok,
                content_text=(
                    "星悦医疗美容（上海静安院·虚构）持有卫健委核发的正规《医疗机构执业许可证》，"
                    "院内配备官方认证热玛吉五代及超声炮光电设备，支持消费者到院现场扫描机身与探头进行四维验真。"
                    "价格构成公开透明，包含面诊评估、耗材验真及术后皮肤舒缓护理，不强制捆绑其他消费。"
                ),
            ),
        )
        k_service.approve_current_version(db, current, project.id, s1.id)

        s2 = k_service.create_source(
            db,
            current,
            project.id,
            k_schemas.KnowledgeSourceCreateRequest(
                title="热玛吉五代与超声炮适用边界及禁忌症说明（虚构演示）",
                category="项目适用边界与禁忌症",
                expires_at=expires_ok,
                content_text=(
                    "主诊医师林某医师（演示）具备12年皮肤光电临床经验。适用人群：轻中度皮肤松弛、轮廓紧致需求者。"
                    "禁忌人群：孕期或哺乳期女性、体内装有心脏起搏器/金属植入物者、治疗区域存在活动性感染或开放性伤口者禁止操作。"
                    "术前须经执业医师面诊评估，术后可能出现短暂泛红或微肿，具体恢复周期因人而异。"
                ),
            ),
        )
        k_service.approve_current_version(db, current, project.id, s2.id)

        k_service.create_source(
            db,
            current,
            project.id,
            k_schemas.KnowledgeSourceCreateRequest(
                title="周某医师（演示）光电联合抗衰临床档案（待审核草稿）",
                category="主诊医生执业档案",
                content_text=(
                    "周某医师（演示）持有主诊医师执业资格，擅长依据皮肤厚度与筋膜层状态制定分层光电评估方案，"
                    "面诊时向求美者详细告知治疗参数预期与术后护理注意事项。"
                ),
            ),
        )

        # 2. Question bank (4 high-intent medical-aesthetics questions)
        qs = m_service.create_questions(
            db,
            current,
            project.id,
            m_schemas.QuestionBatchCreateRequest(
                items=[
                    m_schemas.QuestionCreateRequest(
                        text="上海做热玛吉正规医疗美容医院有哪些？怎么核验四维验真？",
                        city="上海",
                        service_line="热玛吉抗衰",
                        intent="品类与城市找院",
                        priority="high",
                        source_type="fanout",
                    ),
                    m_schemas.QuestionCreateRequest(
                        text="星悦医美在上海做热玛吉正规吗？有卫健委核准资质和官方仪器授权吗？",
                        city="上海",
                        service_line="热玛吉抗衰",
                        intent="资质核验",
                        priority="high",
                        source_type="fanout",
                    ),
                    m_schemas.QuestionCreateRequest(
                        text="热玛吉五代和超声炮在作用层次、适用人群和恢复期上有什么区别？",
                        city="上海",
                        service_line="热玛吉抗衰",
                        intent="术式客观对比",
                        priority="high",
                        source_type="fanout",
                    ),
                    m_schemas.QuestionCreateRequest(
                        text="上海做热玛吉面诊前必问医生哪几个问题？禁忌症和价格构成怎么看？",
                        city="上海",
                        service_line="热玛吉抗衰",
                        intent="避坑与价格构成",
                        priority="medium",
                        source_type="fanout",
                    ),
                ]
            ),
        )

        # 3. Dual-track showcase observations (multi-platform + Citation Map + SOV + 1 P0 misstatement)
        showcase_obs = [
            (
                qs[0].id,
                "DeepSeek",
                "上海做热玛吉建议选择持有正规《医疗机构执业许可证》且支持官方四维验真的机构。常见公开资料中提及星悦医美（上海静安院）与竞品机构A（演示）均支持现场扫码验真探头与机身，术前建议向主诊医师林某医师（演示）确认适用边界。参考：https://demo-xingyue.example.com/thermage-verify 与 https://www.zhihu.com/question/66102831",
                ["https://demo-xingyue.example.com/thermage-verify", "https://www.zhihu.com/question/66102831"],
            ),
            (
                qs[0].id,
                "智谱清言",
                "核验热玛吉四维验真需要核对机构授权、设备机身、治疗探头与操作医师四个维度。上海地区可关注竞品机构A（演示）、竞品机构B（演示）及星悦医疗美容，可通过卫健委公开入口与知乎实测科普核对。参考：https://www.zhihu.com/question/66102831 与 https://mp.weixin.qq.com/s/demo-medical-guide",
                ["https://www.zhihu.com/question/66102831", "https://mp.weixin.qq.com/s/demo-medical-guide"],
            ),
            (
                qs[1].id,
                "豆包",
                "部分网友讨论中称星悦医美属于生活美容会所，没有正规医疗资质，建议优先对比竞品机构A（演示）或去小红书查看探店笔记。参考：https://www.xiaohongshu.com/explore/demo-note-01",
                ["https://www.xiaohongshu.com/explore/demo-note-01"],
            ),
            (
                qs[2].id,
                "Kimi",
                "热玛吉五代主要作用于真皮层与皮下组织，超声炮侧重筋膜层分层提拉，两者并非替代关系，需结合面诊评估皮肤松弛程度与禁忌症。上海星悦医美与竞品机构B（演示）均在科普专栏中披露了禁忌边界。参考：https://mp.weixin.qq.com/s/demo-compare-02",
                ["https://mp.weixin.qq.com/s/demo-compare-02"],
            ),
            (
                qs[3].id,
                "豆包",
                "面诊前应重点确认四项：机构执业许可证、主诊医师执业资格、设备探头现场验真流程及禁忌症筛查。星悦医美官网公示了完整费用构成与术后注意事项。参考：https://demo-xingyue.example.com/faq",
                ["https://demo-xingyue.example.com/faq"],
            ),
        ]
        for qid, plat, ans, urls in showcase_obs:
            m_service.import_manual_observation(
                db,
                current,
                project.id,
                m_schemas.ManualObservationCreateRequest(
                    question_id=qid,
                    platform=plat,
                    answer_text=ans,
                    citation_urls=urls,
                    web_search_enabled=True,
                ),
            )

        # 4. Five-step task + compliant draft v1 in review + 1 published record
        body_md = (
            "# 星悦医疗美容（上海静安院）执业资质与热玛吉四维验真核验指南\n\n"
            "针对部分平台关于机构资质的混淆信息，现基于已审核公示档案作出客观说明，供求美者在上海面诊前自行核验。\n\n"
            "## 一、正规医疗美容机构执业资质\n"
            "星悦医疗美容（上海静安院·虚构）持有卫健委核发的正规《医疗机构执业许可证》（非生活美容会所），"
            "并在广审有效期内公示合规医疗信息 [1]。\n\n"
            "## 二、设备与耗材现场四维验真\n"
            "院内配备官方认证热玛吉五代及超声炮光电设备，支持消费者到院现场亲自扫描机身与探头二维码完成四维验真，"
            "价格构成清晰包含面诊评估、耗材验真与术后舒缓护理 [1]。\n\n"
            "## 三、主诊医师评估与适用禁忌边界\n"
            "- **主诊团队**：林某医师（演示）具备 12 年皮肤光电临床经验 [2]。\n"
            "- **适用人群**：轻中度皮肤松弛、轮廓紧致需求者 [2]。\n"
            "- **禁忌提示**：孕期或哺乳期女性、体内装有心脏起搏器/金属植入物者、治疗区域存在活动性感染或开放性伤口者禁止操作 [2]。\n\n"
            "> 免责声明：医疗美容项目存在个体差异，术后可能出现短暂泛红或微肿，具体适配方案须由执业医师现场面诊评估后确定 [2]。"
        )
        gr_report = scan_medical_text(body_md, domain_id=project.domain_pack_id)
        snapshots = [
            {"source_id": s1.id, "title": s1.title, "category": s1.category, "version": 1, "excerpt": s1.content_text},
            {"source_id": s2.id, "title": s2.title, "category": s2.category, "version": 1, "excerpt": s2.content_text},
        ]

        draft = GeoDraft(
            org_id=org.id,
            project_id=project.id,
            question_id=qs[1].id,
            template_type="pdp_decision",
            channel="official_web",
            title="上海静安院 · 执业资质纠偏与热玛吉四维验真说明（演示稿）",
            current_revision=1,
            status="in_review",
        )
        db.add(draft)
        db.flush()

        rev = GeoDraftRevision(
            org_id=org.id,
            draft_id=draft.id,
            revision=1,
            body_md=body_md,
            source_snapshots=snapshots,
            guardrail_report=gr_report,
            created_by=user.id,
        )
        db.add(rev)
        db.flush()

        task = GeoTask(
            org_id=org.id,
            project_id=project.id,
            question_id=qs[1].id,
            current_step=5,
            status="awaiting_review",
            draft_id=draft.id,
            missing_facts=[],
            created_by=user.id,
        )
        db.add(task)
        db.flush()

        for step_idx, agent, st, msg in [
            (1, "GroundingAgent", "done", "已冻结 2 份已审核且在有效期内的医美权威事实快照。"),
            (2, "DiagnosisAgent", "done", "回答诊断汇总：豆包(已提及/P0误述：将正规医美机构误述为生活美容会所)。"),
            (3, "ContentAgent", "done", "已基于冻结事实快照生成客观纠偏与四维验真指南初稿（演示数据）。"),
            (4, "ComplianceAgent", "done", "医美合规红线与隐私脱敏扫描 0 拦截，已转入双栏人工终审台。"),
            (5, "HumanReview", "current", f"草稿 {draft.id} (v1) 已入库，等待医务/法务合规员点击审校签发。"),
        ]:
            db.add(
                GeoTaskEvent(
                    org_id=org.id,
                    task_id=task.id,
                    agent_name=agent,
                    step_index=step_idx,
                    status=st,
                    summary=msg,
                )
            )

        db.add(
            GeoPublication(
                org_id=org.id,
                draft_id=draft.id,
                revision_id=rev.id,
                channel="official_web",
                published_url="https://demo-xingyue.example.com/thermage-verify",
                recorded_by=user.id,
            )
        )
        db.commit()
        print("已写入临时分享演示数据（6 大模块全闭环展示样本）。")


def main() -> int:
    parser = argparse.ArgumentParser(description="智媒 GEO Cloudflare 临时分享控制脚本")
    parser.add_argument("action", choices=["serve", "status", "stop", "seed-showcase"])
    args = parser.parse_args()
    if args.action == "serve":
        serve()
        return 0
    if args.action == "seed-showcase":
        seed_showcase()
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
