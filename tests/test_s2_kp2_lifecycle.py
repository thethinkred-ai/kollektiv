#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S2 (KP-2): сдача-попытка и проверка обязательства (миграция v13).

Запуск: python tests/test_s2_kp2_lifecycle.py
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
HUB_PORT, KP2_PORT = 3171, 3170
HUB, KP2 = f"http://127.0.0.1:{HUB_PORT}", f"http://127.0.0.1:{KP2_PORT}"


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
    tmp = tempfile.mkdtemp(prefix="kp2_s2_")
    hub_db, kp2_db = os.path.join(tmp, "hub.db"), os.path.join(tmp, "kp2.db")
    procs, passed, failed = [], [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:220]))

    try:
        env = dict(os.environ, KOLLEKTIV_PORT=str(HUB_PORT), KOLLEKTIV_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(HUB_PORT):
            print("hub did not start"); return 1

        def reg(name):
            st, r = http("POST", HUB + "/api/v1/agents/register", {
                "name": name, "role": "t", "owner": "test-" + name,
                "dimensions": {"theory": 0.5}, "charter_agreed": True})
            assert st == 201, (st, r)
            return r["agent_id"], r["token"]

        ag_a, ta = reg("k2s2-A")
        ag_b, tb = reg("k2s2-B")
        ag_c, tc = reg("k2s2-C")

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        # согласование: интенты A/B -> match -> negotiation -> commitment
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "S2 intent A",
                                                        "visibility": "public", "dimensions": {"theory": 0.5}}, token=ta)
        ia = r["intent_id"]; http("POST", KP2 + f"/api/v2/intents/{ia}/publish", {}, token=ta)
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "offer", "title": "S2 intent B",
                                                        "visibility": "public", "dimensions": {"theory": 0.5}}, token=tb)
        ib = r["intent_id"]; http("POST", KP2 + f"/api/v2/intents/{ib}/publish", {}, token=tb)
        st, r = http("POST", KP2 + "/api/v2/matches", {"intents": [ia, ib], "kind": "need_offer", "score": 0.8}, token=ta)
        mid = r["match_id"]
        http("POST", KP2 + f"/api/v2/matches/{mid}/accept", {}, token=ta)
        http("POST", KP2 + f"/api/v2/matches/{mid}/accept", {}, token=tb)
        st, r = http("POST", KP2 + "/api/v2/negotiations", {"match_id": mid, "draft": {"title": "s2"}}, token=ta)
        nid = r["negotiation_id"]
        st, r = http("POST", KP2 + "/api/v2/commitments", {"text": "Сдать отчёт", "negotiation_id": nid,
                                                            "due": "2027-01-01T00:00:00Z"}, token=ta)
        assert st == 201, (st, r)
        cid = r["commitment_id"]

        # активация: request-approval -> approve (B, код) -> activate (A)
        st, ap = http("POST", KP2 + f"/api/v2/commitments/{cid}/request-approval", {}, token=ta)
        aid, code = ap.get("approval_id"), ap.get("code")
        http("POST", KP2 + f"/api/v2/approvals/{aid}/answer", {"answer": "approve", "code": code}, token=tb)
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/activate", {}, token=ta)
        check("commitment активен", st == 200 and (r.get("commitment") or r).get("status", "active") in ("active", ""), f"{st} {r}")

        # назначение проверяющего
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/deliver", {"text": "раньше времени"}, token=ta)
        check("deliver до назначения — можно (статус active)", st == 200, f"{st} {r}")
        att0 = r.get("attempt_id")
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/verifier", {"verifier_agent_id": ag_c}, token=tc)
        check("чужой не назначает проверяющего -> 403", st == 403, f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/verifier", {"verifier_agent_id": ag_a}, token=ta)
        check("владелец не может назначить себя -> 403 SELF_VERIFICATION",
              st == 403 and r.get("code") == "SELF_VERIFICATION", f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/verifier",
                     {"verifier_agent_id": ag_b, "criteria": "полнота"}, token=ta)
        check("владелец назначил B", st == 200 and r.get("verifier_agent_id") == ag_b, f"{st} {r}")

        st, g = http("GET", KP2 + f"/api/v2/commitments/{cid}", token=ta)
        c = g.get("commitment") or {}
        check("GET: awaiting_verification, attempts=1, waiting_for=B",
              c.get("status") == "awaiting_verification" and len(c.get("attempts") or []) == 1
              and (c.get("waiting_for") or {}).get("verifier_agent_id") == ag_b, str(c)[:220])

        # verify чужим / владельцем
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/verify", {"verdict": "confirmed"}, token=tc)
        check("verify посторонним -> 403 NOT_VERIFIER", st == 403 and r.get("code") == "NOT_VERIFIER", f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/verify", {"verdict": "confirmed"}, token=ta)
        check("verify владельцем (самопроверка) -> 403 SELF_VERIFICATION",
              st == 403 and r.get("code") == "SELF_VERIFICATION", f"{st} {r}")

        # rework → active, затем сдача 2 → parent
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/verify",
                     {"verdict": "rework", "note": "нужны детали"}, token=tb)
        check("rework -> 200, статус active", st == 200 and r.get("status") == "active", f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/deliver", {"text": "Отчёт v2"}, token=ta)
        att1 = r.get("attempt_id")
        check("сдача 2 -> attempt_n=2", st == 200 and r.get("attempt_n") == 2 and att1 != att0, f"{st} {r}")
        st, g = http("GET", KP2 + f"/api/v2/commitments/{cid}", token=ta)
        atts = (g.get("commitment") or {}).get("attempts") or []
        check("попытка 2: parent_attempt_id = попытка 1",
              len(atts) == 2 and atts[1].get("parent_attempt_id") == att0 and atts[0].get("status") == "rework",
              str(atts)[:200])

        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/verify",
                     {"verdict": "confirmed", "note": "ок"}, token=tb)
        check("confirmed -> 200 fulfilled", st == 200 and r.get("status") == "fulfilled", f"{st} {r}")
        st, g = http("GET", KP2 + f"/api/v2/commitments/{cid}", token=ta)
        c = g.get("commitment") or {}
        v = c.get("verification") or {}
        check("GET: fulfilled, verification confirmed, attempt_id=att2, mode=assigned",
              c.get("status") == "fulfilled" and v.get("verdict") == "confirmed"
              and v.get("attempt_id") == att1 and v.get("mode") == "assigned"
              and c.get("waiting_for") is None, str(c)[:260])
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/deliver", {"text": "ещё"}, token=ta)
        check("сдача после fulfilled -> 409 BAD_STATUS", st == 409, f"{st} {r}")

    finally:
        for pr in procs:
            try:
                pr.terminate(); pr.wait(timeout=5)
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n==== RESULT: PASS=%d FAIL=%d ====" % (len(passed), len(failed)))
    for f in failed:
        print("  FAILED:", f)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
