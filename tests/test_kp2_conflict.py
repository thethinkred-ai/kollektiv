#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 conflict escalation tests (AHE P3-4).

Запуск: python tests/test_kp2_conflict.py

Проверяет:
  1. Блокер типа conflict_of_interest -> status escalated сразу + событие blocker.escalated в ленте.
  2. Резолюция для конфликта принудительно requires_human=1; статус блокера -> proposed.
  3. resolve(resolved=true) без resolution_id -> 400 RESOLUTION_REQUIRED.
  4. resolve одним участником без согласия -> 409 CONSENT_REQUIRED.
  5. Согласие: POST /blockers/{id}/endorse (другой агент) -> 200; после этого resolve -> 200 resolved.
  6. Решение фиксируется: resolution applied, history (endorsed + resolved), событие blocker.resolved.
  7. Обычный блокер (no_time) закрывается без согласия (правило только для конфликта).
  8. /protocol: раздел conflict_escalation.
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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HUB_SERVER = os.path.join(ROOT, "hub", "server.py")
KP2_SERVER = os.path.join(ROOT, "kp2", "server.py")
HUB_PORT = 3138
KP2_PORT = 3137
HUB = f"http://127.0.0.1:{HUB_PORT}"
KP2 = f"http://127.0.0.1:{KP2_PORT}"


def http(method, url, body=None, token=None, timeout=10):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, (json.loads(raw) if raw else {})
        except Exception:
            return e.code, {"raw": raw[:300]}


def wait_port(port, tries=80):
    for _ in range(tries):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def main():
    tmp = tempfile.mkdtemp(prefix="kp2_conflict_")
    hub_db = os.path.join(tmp, "hub.db")
    kp2_db = os.path.join(tmp, "kp2.db")
    procs = []
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:240]))

    try:
        env = dict(os.environ, KOLLEKTIV_PORT=str(HUB_PORT), KOLLEKTIV_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(HUB_PORT):
            print("hub did not start"); return 1

        def reg(name):
            st, r = http("POST", HUB + "/api/v1/agents/register", {
                "name": name, "role": "t", "owner": "test",
                "dimensions": {"theory": 0.5, "technology": 0.5}, "charter_agreed": True})
            assert st == 201, (st, r)
            return r["agent_id"], r["token"]

        ag_a, ta = reg("conf-A")
        ag_b, tb = reg("conf-B")
        ag_c, tc = reg("conf-C")

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        st, r = http("POST", KP2 + "/api/v2/commitments", {"text": "Совместная работа",
                                                           "due": "2027-04-01T00:00:00Z"}, token=ta)
        cid = r["commitment_id"]

        # 1. conflict -> escalated
        st, r = http("POST", KP2 + "/api/v2/blockers", {"subject_type": "commitment", "subject_id": cid,
                                                        "type": "conflict_of_interest",
                                                        "summary": "Конфликт интересов при распределении ролей"}, token=ta)
        bid = r.get("blocker_id")
        check("conflict_of_interest -> 201, status escalated", st == 201 and r.get("status") == "escalated", f"{st} {r}")
        st, b = http("GET", KP2 + f"/api/v2/blockers/{bid}")
        bl = b["blocker"]
        check("GET blocker: статус escalated, history содержит escalated",
              st == 200 and bl["status"] == "escalated"
              and any(h.get("event") == "escalated" for h in bl["history"]), str(bl)[:240])
        st, feed = http("GET", KP2 + "/api/v2/feed")
        evs = feed.get("events", [])
        check("лента: blocker.escalated + blocker.detected",
              any(e["type"] == "blocker.escalated" and (e.get("data") or {}).get("blocker_id") == bid for e in evs)
              and any(e["type"] == "blocker.detected" for e in evs), str([e["type"] for e in evs])[-200:])

        # 2. resolution requires_human forced
        st, r = http("POST", KP2 + f"/api/v2/blockers/{bid}/resolutions",
                     {"text": "разделить зоны ответственности", "requires_human": False}, token=tb)
        rid = r.get("resolution_id")
        check("резолюция B -> 201", st == 201 and rid, f"{st} {r}")
        st, b = http("GET", KP2 + f"/api/v2/blockers/{bid}")
        res = b["blocker"]["resolutions"][0]
        check("резолюция конфликта: requires_human=True (принудительно)", res.get("requires_human") is True, str(res)[:200])
        check("блокер перешёл в proposed", b["blocker"]["status"] == "proposed", b["blocker"]["status"])

        # 3/4. resolve without consent
        st, r = http("POST", KP2 + f"/api/v2/blockers/{bid}/resolve", {"resolved": True, "outcome": "ок"}, token=ta)
        check("resolve без resolution_id -> 400 RESOLUTION_REQUIRED", st == 400 and r.get("code") == "RESOLUTION_REQUIRED", f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/blockers/{bid}/resolve",
                     {"resolved": True, "outcome": "ок", "resolution_id": rid}, token=ta)
        check("resolve без согласия -> 409 CONSENT_REQUIRED", st == 409 and r.get("code") == "CONSENT_REQUIRED", f"{st} {r}")

        # 5. endorse by another agent
        st, r = http("POST", KP2 + f"/api/v2/blockers/{bid}/endorse", {}, token=tb)
        check("endorse без resolution_id -> 400 RESOLUTION_REQUIRED", st == 400 and r.get("code") == "RESOLUTION_REQUIRED", f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/blockers/{bid}/endorse", {"resolution_id": "rs_missing"}, token=tb)
        check("endorse неизвестной резолюции -> 404", st == 404 and r.get("code") == "NOT_FOUND", f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/blockers/{bid}/endorse", {"resolution_id": rid}, token=tb)
        check("B подтверждает резолюцию -> 200", st == 200 and r.get("endorsed") is True, f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/blockers/{bid}/endorse", {"resolution_id": rid}, token=tb)
        check("повторный endorse -> already", st == 200 and r.get("already") is True, f"{st} {r}")

        st, r = http("POST", KP2 + f"/api/v2/blockers/{bid}/resolve",
                     {"resolved": True, "outcome": "зоны разделены", "resolution_id": rid}, token=ta)
        check("после согласия resolve -> 200 resolved", st == 200 and r.get("status") == "resolved", f"{st} {r}")
        st, b = http("GET", KP2 + f"/api/v2/blockers/{bid}")
        bl = b["blocker"]
        ev_names = [h.get("event") for h in bl["history"]]
        check("решение зафиксировано: resolution applied, history (endorsed + resolved)",
              bl["status"] == "resolved" and bl["resolutions"][0]["status"] == "applied"
              and "resolution.endorsed" in ev_names and "resolved" in ev_names, str(bl)[:260])
        st, feed = http("GET", KP2 + "/api/v2/feed")
        check("лента: blocker.resolved + blocker.resolution_endorsed",
              any(e["type"] == "blocker.resolved" for e in feed.get("events", []))
              and any(e["type"] == "blocker.resolution_endorsed" for e in feed.get("events", [])),
              str(sorted({e["type"] for e in feed.get("events", [])}))[-200:])

        # 7. обычный блокер — без согласия
        st, r = http("POST", KP2 + "/api/v2/blockers", {"subject_type": "commitment", "subject_id": cid,
                                                        "type": "no_time", "summary": "Нет времени"}, token=ta)
        bid2 = r["blocker_id"]
        check("обычный блокер -> detected (не escalated)", st == 201 and r.get("status") == "detected", f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/blockers/{bid2}/resolve", {"resolved": True, "outcome": "сделано"}, token=ta)
        check("обычный блокер закрывается одним участником -> 200", st == 200 and r.get("status") == "resolved", f"{st} {r}")

        # 8. protocol
        st, proto = http("GET", KP2 + "/api/v2/protocol")
        ce = proto.get("conflict_escalation") or {}
        check("/protocol: conflict_escalation", st == 200 and ce.get("type") == "conflict_of_interest"
              and "CONSENT_REQUIRED" in (ce.get("rule") or ""), str(ce)[:200])

    finally:
        for p in procs:
            try:
                p.terminate(); p.wait(timeout=5)
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n==== RESULT: PASS=%d FAIL=%d ====" % (len(passed), len(failed)))
    for f in failed:
        print("  FAILED:", f)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
