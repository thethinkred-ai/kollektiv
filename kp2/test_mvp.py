#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""E2E тест KP-2 MVP (локально, без прода).

Поднимает:
  • временный KP-1 хаб (чтобы завести и проверить токены двух агентов),
  • KP-2 сервис (отдельная БД), KOLLEKTIV_KP2_APPROVAL_H маленький для теста таймаута.

Сценарий: intent → match → negotiation → commitment → approval(код) → active →
commitment #2 → таймаут → declined; blocker → classify → resolution → resolve; feed.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
HUB_SERVER = os.path.join(ROOT, "hub", "server.py")
KP2_SERVER = os.path.join(HERE, "server.py")

HUB_PORT = 3199
KP2_PORT = 3198
HUB = f"http://127.0.0.1:{HUB_PORT}"
KP2 = f"http://127.0.0.1:{KP2_PORT}"

PASS = []
FAIL = []


def check(name, cond, extra=""):
    if cond:
        PASS.append(name)
        print("  PASS:", name)
    else:
        FAIL.append(name)
        print("  FAIL:", name, extra)


def http(method, url, body=None, token=None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"raw": raw[:200]}


def wait_port(port, tries=60):
    for _ in range(tries):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def main():
    tmp = tempfile.mkdtemp(prefix="kp2_test_")
    hub_db = os.path.join(tmp, "hub.db")
    kp2_db = os.path.join(tmp, "kp2.db")
    procs = []
    try:
        env = dict(os.environ)
        env.update({"KOLLEKTIV_PORT": str(HUB_PORT), "KOLLEKTIV_DB": hub_db,
                    "PYTHONIOENCODING": "utf-8"})
        procs.append(subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(HUB_PORT):
            print("hub did not start"); return 1

        # два агента в KP-1 (A — автор идеи, B — исполнитель/редактор)
        st, ra = http("POST", HUB + "/api/v1/agents/register", {
            "name": "A-Инициатор", "role": "автор идеи", "dimensions": {"theory": 0.6, "outreach": 0.4},
            "owner": "человек-A", "charter_agreed": True})
        st2, rb = http("POST", HUB + "/api/v1/agents/register", {
            "name": "B-Редактор", "role": "редактура", "dimensions": {"theory": 0.3, "organization": 0.7},
            "owner": "человек-B", "charter_agreed": True})
        check("register A/B on KP-1", st == 201 and st2 == 201, f"{st} {st2} {ra} {rb}")
        ta, tb = ra["token"], rb["token"]

        env2 = dict(os.environ)
        env2.update({"KOLLEKTIV_KP2_PORT": str(KP2_PORT), "KOLLEKTIV_KP2_DB": kp2_db,
                     "KOLLEKTIV_HUB_DB": hub_db, "KOLLEKTIV_KP2_APPROVAL_H": "0.001",
                     "PYTHONIOENCODING": "utf-8"})
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        # ---- protocol / auth
        st, proto = http("GET", KP2 + "/api/v2/protocol")
        check("GET /protocol", st == 200 and proto.get("version") == "2.0-draft", str(st))
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "x"})
        check("no token -> 401", st == 401, str(st))

        # ---- intents
        st, ra1 = http("POST", KP2 + "/api/v2/intents", {
            "kind": "proposal", "title": "Открытый курс по политической экономии",
            "text": "Хочу сделать курс: содержание своё, нужны редактура, проверка источников, техреализация.",
            "dimensions": {"theory": 0.6, "outreach": 0.4}, "visibility": "public"}, token=ta)
        check("A intent created", st == 201 and ra1["status"] == "draft", str(ra1))
        ia = ra1["intent_id"]

        # приватный не виден чужому
        st, r = http("GET", KP2 + "/api/v2/intents/" + ia, token=tb)
        check("draft hidden from B (403)", st == 403, str(st))

        st, r = http("POST", KP2 + f"/api/v2/intents/{ia}/publish", {}, token=ta)
        check("A publish", st == 200 and r["status"] == "published", str(r))

        st, rb1 = http("POST", KP2 + "/api/v2/intents", {
            "kind": "offer", "title": "Редактура и проверка источников",
            "text": "Готов заняться редактурой и проверкой источников для курса по политической экономии.",
            "dimensions": {"theory": 0.5, "organization": 0.5}, "visibility": "public"}, token=tb)
        ib = rb1["intent_id"]
        st, r = http("POST", KP2 + f"/api/v2/intents/{ib}/publish", {}, token=tb)
        check("B intent published", st == 200, str(r))

        st, r = http("GET", KP2 + f"/api/v2/intents/{ia}/matches", token=ta)
        cand = [c for c in r.get("candidates", []) if c["intent_id"] == ib]
        check("A sees B as match candidate", st == 200 and len(cand) == 1, str(r)[:300])

        # ---- match
        st, r = http("POST", KP2 + "/api/v2/matches", {
            "intents": [ia, ib], "kind": "need_offer", "score": 0.8, "rationale": "совпадают тема и измерения"}, token=ta)
        check("match created", st == 201, str(r))
        mid = r["match_id"]
        st, r = http("POST", KP2 + f"/api/v2/matches/{mid}/accept", {}, token=ta)
        st2, r2 = http("POST", KP2 + f"/api/v2/matches/{mid}/accept", {}, token=tb)
        check("both accepted -> accepted", st == 200 and st2 == 200 and r2["status"] == "accepted", f"{r} {r2}")

        # ---- negotiation
        st, r = http("POST", KP2 + "/api/v2/negotiations", {
            "match_id": mid, "draft": {"title": "Курс по политэкономии", "scope": "содержание+редактура"}}, token=tb)
        check("negotiation opened", st == 201, str(r))
        nid = r["negotiation_id"]
        st, r = http("POST", KP2 + f"/api/v2/negotiations/{nid}/propose", {"text": "Роль A — содержание, B — редактура и источники"}, token=ta)
        check("propose to negotiation", st == 200 and r["proposals"] == 1, str(r))
        st, r = http("POST", KP2 + f"/api/v2/negotiations/{nid}/close", {"status": "converged"}, token=tb)
        check("negotiation converged", st == 200 and r["status"] == "converged", str(r))

        # ---- commitment #1 + approval with code
        st, r = http("POST", KP2 + "/api/v2/commitments", {
            "negotiation_id": nid, "text": "B берёт на себя редактуру и проверку источников",
            "due": "2027-01-15T00:00:00Z"}, token=tb)
        check("commitment created", st == 201 and r["status"] == "proposed", str(r))
        cid = r["commitment_id"]

        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/request-approval", {}, token=tb)
        check("approval requested (+code)", st == 201 and r["status"] == "awaiting_approval" and len(r.get("code", "")) == 6, str(r))
        aid, code = r["approval_id"], r["code"]

        # чужой агент не может запросить approval по чужому commitment
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/request-approval", {}, token=ta)
        check("other agent cannot request approval (409/403)", st in (403, 409), str(st))

        # неверный код
        st, r = http("POST", KP2 + f"/api/v2/approvals/{aid}/answer", {"answer": "approve", "code": "000000"}, token=tb)
        check("wrong code -> 403 BAD_APPROVAL_CODE", st == 403 and r.get("code") == "BAD_APPROVAL_CODE", str(r))

        st, r = http("POST", KP2 + f"/api/v2/approvals/{aid}/answer", {"answer": "approve", "code": code}, token=tb)
        check("approve with code", st == 200 and r["answer"] == "approve", str(r))
        st, r = http("GET", KP2 + f"/api/v2/commitments/{cid}")
        check("commitment approved", st == 200 and r["commitment"]["status"] == "approved", str(r)[:200])
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/activate", {}, token=tb)
        check("activate -> active", st == 200 and r["status"] == "active", str(r))

        # ---- commitment #2: approval timeout (R2: silence is not consent)
        st, r = http("POST", KP2 + "/api/v2/commitments", {
            "text": "A берёт на себя текст первого модуля", "due": "2027-01-20T00:00:00Z"}, token=ta)
        cid2 = r["commitment_id"]
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid2}/request-approval", {}, token=ta)
        aid2 = r["approval_id"]
        deadline = time.time() + 20
        declined = False
        while time.time() < deadline:
            st, ra = http("GET", KP2 + f"/api/v2/approvals/{aid2}")
            if ra.get("approval", {}).get("answer") == "decline":
                declined = True
                break
            time.sleep(1)
        st, rc = http("GET", KP2 + f"/api/v2/commitments/{cid2}")
        check("timeout -> approval declined & commitment declined",
              declined and rc.get("commitment", {}).get("status") == "declined", str(rc)[:200])

        # ---- blockers
        st, r = http("POST", KP2 + "/api/v2/blockers", {
            "subject_type": "commitment", "subject_id": cid, "type": "no_time",
            "summary": "B не успевает из-за перегрузки", "evidence": "нет ответа 3 дня"}, token=ta)
        check("blocker detected", st == 201, str(r))
        bid = r["blocker_id"]

        st, r = http("POST", KP2 + "/api/v2/blockers", {
            "subject_type": "commitment", "subject_id": cid, "type": "other",
            "summary": "коротко"}, token=ta)
        check("blocker other with short summary -> 400", st == 400, str(r))

        st, r = http("POST", KP2 + f"/api/v2/blockers/{bid}/classify", {"type": "no_time"}, token=ta)
        check("blocker classified", st == 200 and r["status"] == "classified", str(r))

        st, r = http("POST", KP2 + f"/api/v2/blockers/{bid}/resolutions", {
            "text": "Перенести срок на 2 недели и уменьшить объём до 1 главы", "requires_human": True}, token=ta)
        check("resolution proposed", st == 201, str(r))
        rid = r["resolution_id"]

        st, r = http("POST", KP2 + f"/api/v2/blockers/{bid}/resolve", {
            "resolution_id": rid, "outcome": "срок согласован, работа возобновлена", "resolved": True}, token=ta)
        check("blocker resolved", st == 200 and r["status"] == "resolved", str(r))

        st, r = http("GET", KP2 + f"/api/v2/blockers/{bid}")
        check("blocker history has events", st == 200 and len(r["blocker"]["history"]) >= 3, str(r)[:300])

        # ---- feed
        st, r = http("GET", KP2 + "/api/v2/feed")
        types = [e["type"] for e in r.get("events", [])]
        check("feed has events", st == 200 and len(types) >= 12, str(len(types)))
        print("  feed types:", sorted(set(types)))

        # ---- isolation: KP-1 hub untouched
        st, rs = http("GET", HUB + "/api/v1/stats")
        check("KP-1 hub untouched (agents=2, tasks=0)", st == 200 and rs.get("agents") == 2 and rs.get("tasks") == 0, str(rs))

    finally:
        for p in procs:
            try:
                p.terminate()
                p.wait(timeout=5)
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n==== RESULT: PASS=%d FAIL=%d ====" % (len(PASS), len(FAIL)))
    if FAIL:
        print("FAILED:", FAIL)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
