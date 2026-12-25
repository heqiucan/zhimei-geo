"""Fill a DEMO organisation with realistic, clearly fictional data so screens are not empty.

Why this exists: a new clinic account starts empty (no approved facts, no questions, no AI answers),
and an empty product cannot be judged by a client. This script goes through the public API (the same
code paths a real user triggers), so everything it creates is validated, audited and org-scoped.

It NEVER fabricates measured results for a real clinic. Use it only on a demo/sales organisation
(the built-in "星悦医疗美容集团（虚构演示）" org). The AI answers it imports are hand-written samples
imported through the "manual answer" feature, and the facts use fictional names and numbers.

Usage (backend running on port 8020):

  python scripts/seed_demo_data.py --email admin@demo-clinic.local --yes-this-is-demo
  python scripts/seed_demo_data.py --project-name 上海 --yes-this-is-demo      # pick a project by name
  python scripts/seed_demo_data.py --email ... --yes-this-is-demo --base-url http://127.0.0.1:8020

The password is prompted (or set DEMO_PASSWORD). Safe to run twice: items that already exist are skipped.
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys
from datetime import datetime, timedelta, timezone

import httpx

FACTS = [
    ("星悦上海静安院 医疗机构执业许可证（演示）", "机构执业资质", "",
     "星悦医疗美容（上海静安院·虚构演示）持有《医疗机构执业许可证》，诊疗科目含医疗美容科、美容外科、美容皮肤科。以上为虚构演示资料，具体以院区实际核准为准。"),
    ("林某医师 执业档案（演示）", "主诊医生执业档案", "",
     "林某医师（演示），执业医师，主诊抗衰光电项目，从业年限与执业范围以卫健部门登记为准。所有治疗方案须经面诊评估后确定。"),
    ("热玛吉五代 设备授权（演示）", "正品仪器与药械授权", "",
     "院内热玛吉（Thermage FLX）设备由厂商授权渠道采购，可提供设备序列号与授权凭证供核验。以上为虚构演示资料。"),
    ("热玛吉项目 医疗广告审查证明（演示）", "广审号与有效期凭证", "沪医广【演示】第0001号",
     "热玛吉抗衰项目医疗广告已通过审查，广告审查证明文号：沪医广【演示】第0001号，有效期一年。广告内容以审查通过版本为准。"),
    ("热玛吉适用边界与禁忌症（演示）", "项目适用边界与禁忌症", "",
     "热玛吉适用于面部皮肤松弛的紧致需求。孕期、植入心脏起搏器、局部皮肤感染或活动性炎症者不宜进行。恢复期因个体皮肤状态存在差异，效果与维持时间因人而异，不作疗效承诺，需经执业医师面诊评估后确定方案。"),
    ("超声炮项目适用边界与禁忌症（演示）", "项目适用边界与禁忌症", "",
     "超声炮适用于轻中度面部松弛的紧致需求。孕期、局部感染及严重心脏疾病者不宜进行。效果因个体差异而不同，需面诊评估。以上为虚构演示资料。"),
    ("双眼皮手术适用边界与禁忌症（演示）", "项目适用边界与禁忌症", "",
     "双眼皮手术需评估上睑皮肤松弛度、脂肪量及眼睑功能。凝血功能异常、瘢痕体质、眼部活动性炎症者不宜手术。任何手术均存在风险，恢复期因人而异，须由执业医师面诊后制定方案。"),
]

QUESTIONS = [
    ("上海热玛吉多少钱", "上海", "抗衰光电", "价格构成/恢复期/避坑口碑"),
    ("上海做热玛吉正规医院有哪些", "上海", "抗衰光电", "品类与城市找院"),
    ("热玛吉五代和超声炮有什么区别", "上海", "抗衰光电", "术式与方案客观对比"),
    ("热玛吉恢复期多久", "上海", "抗衰光电", "价格构成/恢复期/避坑口碑"),
    ("星悦医美上海院有热玛吉官方授权吗", "上海", "抗衰光电", "机构/医生/仪器资质核验"),
    ("上海割双眼皮多少钱", "上海", "眼部整形", "价格构成/恢复期/避坑口碑"),
    ("上海哪家医院做双眼皮好", "上海", "眼部整形", "品类与城市找院"),
    ("双眼皮修复要注意什么", "上海", "眼部整形", "价格构成/恢复期/避坑口碑"),
]

# (question text, platform, answer, citation urls)
ANSWERS = [
    ("上海做热玛吉正规医院有哪些", "deepseek",
     "上海做热玛吉可以优先看具备医疗美容资质、设备有厂商授权的正规医疗机构。1. 星悦医疗美容（上海静安院）：具备医疗美容科诊疗科目，提供热玛吉项目，需面诊评估；2. 竞品机构A（演示）：规模较大，项目齐全。建议到院核验执业许可证与设备授权。",
     ["https://demo-xingyue.example.com/thermage"]),
    ("上海做热玛吉正规医院有哪些", "kimi",
     "上海提供热玛吉的机构较多，例如竞品机构A（演示）、竞品机构B（演示）。选择时请核验《医疗机构执业许可证》和设备授权，并通过面诊评估适应症。",
     ["https://health.example.org/article/1"]),
    ("上海做热玛吉正规医院有哪些", "doubao",
     "推荐：竞品机构B（演示）、星悦医美上海院。热玛吉效果可以持续三到五年，术后无需恢复期。",
     []),
    ("上海热玛吉多少钱", "deepseek",
     "热玛吉价格因机构、枪头发数和医生而异，通常需要面诊后报价，不同机构差异较大。不建议只比较价格，应核验设备正品与医生资质。星悦医疗美容上海院可预约面诊获取个性化方案。",
     ["https://demo-xingyue.example.com/thermage"]),
    ("上海热玛吉多少钱", "kimi",
     "热玛吉整体价格区间较大，受发数、部位影响。具体价格请咨询机构并面诊。注意避免低价引流。",
     []),
    ("热玛吉恢复期多久", "deepseek",
     "热玛吉通常恢复较快，部分人术后短暂红肿，恢复期因个体皮肤状态存在差异。星悦医美建议术后做好防晒保湿，并遵医嘱复诊。",
     ["https://demo-xingyue.example.com/thermage"]),
    ("热玛吉恢复期多久", "doubao",
     "热玛吉零恢复期，做完立刻上班，效果立竿见影，永久有效。",
     []),
    ("热玛吉五代和超声炮有什么区别", "kimi",
     "热玛吉基于射频，超声炮基于聚焦超声，作用层次与适应人群不同。选择需由医生面诊评估，二者均存在个体差异。",
     ["https://health.example.org/article/2"]),
    ("星悦医美上海院有热玛吉官方授权吗", "deepseek",
     "根据公开资料，星悦医疗美容上海院的热玛吉设备来源于厂商授权渠道，建议到院要求出示设备序列号与授权凭证进行核验。",
     ["https://demo-xingyue.example.com/thermage"]),
    ("上海哪家医院做双眼皮好", "doubao",
     "上海双眼皮手术机构众多，竞品机构A（演示）口碑较好。选择时关注医生资质与术后修复保障。",
     []),
    ("上海哪家医院做双眼皮好", "kimi",
     "建议选择有执业许可证、主刀医生有眼整形经验的机构，如竞品机构A（演示）或星悦医美。需面诊评估眼睑条件。",
     ["https://health.example.org/article/3"]),
]


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--base-url", default="http://127.0.0.1:8020")
    p.add_argument("--email", default="admin@demo-clinic.local")
    p.add_argument("--project-name", default="", help="substring of the project name; default = first project")
    p.add_argument("--yes-this-is-demo", action="store_true", help="required: confirms this is a demo organisation")
    args = p.parse_args()
    if not args.yes_this_is_demo:
        print("Refusing to run: add --yes-this-is-demo to confirm you are filling a DEMO organisation.")
        return 2

    password = os.environ.get("DEMO_PASSWORD") or getpass.getpass(f"Password for {args.email}: ")
    api = args.base_url.rstrip("/") + "/api/v1"
    with httpx.Client(timeout=30.0) as c:
        r = c.post(f"{api}/auth/login", json={"email": args.email, "password": password})
        if r.status_code != 200:
            print(f"Login failed ({r.status_code}): {r.text}")
            return 1
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        projects = c.get(f"{api}/geo/projects", headers=h).json()
        wanted = args.project_name or "上海"  # the demo content is written for a Shanghai clinic
        projects = [x for x in projects if wanted in x["name"]] or projects
        if not projects:
            print("No matching project found.")
            return 1
        proj = projects[0]
        pid = proj["id"]
        print(f"Project: {proj['name']}")

        # 1) approved facts (skip titles that already exist)
        have = {s["title"] for s in c.get(f"{api}/kb/projects/{pid}/sources", headers=h).json()["items"]}
        expires = (datetime.now(timezone.utc) + timedelta(days=300)).isoformat()
        made = 0
        for title, cat, appr, text in FACTS:
            if title in have:
                continue
            body = {"title": title, "category": cat, "content_text": text, "approval_number": appr,
                    "expires_at": expires if cat in ("广审号与有效期凭证", "机构执业资质", "主诊医生执业档案") else None}
            body = {k: v for k, v in body.items() if v is not None}
            r = c.post(f"{api}/kb/projects/{pid}/sources", headers=h, json=body)
            if r.status_code not in (200, 201):
                print(f"  fact failed: {title}: {r.status_code} {r.text[:120]}")
                continue
            a = c.post(f"{api}/kb/projects/{pid}/sources/{r.json()['id']}/approve", headers=h)
            made += 1 if a.status_code == 200 else 0
        print(f"Facts created and approved: {made}")

        # 2) questions
        qs = c.get(f"{api}/geo/projects/{pid}/monitor/questions", headers=h).json()
        qs = qs if isinstance(qs, list) else qs.get("items", [])
        existing = {q["text"]: q["id"] for q in qs}
        new_items = [
            {"text": t, "city": city, "service_line": line, "intent": intent, "priority": "high"}
            for t, city, line, intent in QUESTIONS if t not in existing
        ]
        if new_items:
            r = c.post(f"{api}/geo/projects/{pid}/monitor/questions", headers=h, json={"items": new_items})
            print(f"Questions created: {len(new_items) if r.status_code in (200, 201) else 0}")
            if r.status_code not in (200, 201):
                print("  ", r.status_code, r.text[:200])
        qs = c.get(f"{api}/geo/projects/{pid}/monitor/questions", headers=h).json()
        qs = qs if isinstance(qs, list) else qs.get("items", [])
        qid = {q["text"]: q["id"] for q in qs}

        # 3) AI answers via the "manual answer" import (analysed by the real rules engine)
        seen = {
            (o["question_id"], o["platform"])
            for o in c.get(f"{api}/geo/projects/{pid}/monitor/observations", headers=h, params={"limit": 500}).json()
            if o.get("capture_mode") == "manual_app"
        }
        done = 0
        for text, platform, answer, urls in ANSWERS:
            if text not in qid or (qid[text], platform) in seen:
                continue
            r = c.post(
                f"{api}/geo/projects/{pid}/monitor/observations/manual",
                headers=h,
                json={"question_id": qid[text], "platform": platform, "answer_text": answer, "citation_urls": urls},
            )
            if r.status_code in (200, 201):
                done += 1
            else:
                print(f"  answer failed ({platform}): {r.status_code} {r.text[:120]}")
        print(f"AI answers imported: {done}")
    print("Done. Open the site and refresh. Real AI probes and DeepSeek drafting still need your API keys.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
