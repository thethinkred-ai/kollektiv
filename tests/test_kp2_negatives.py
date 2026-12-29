#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 negative scenarios tests (AHE P1-6).

Запуск: python tests/test_kp2_negatives.py

Критерий P1-6: негативные сценарии — чужое обязательство, без Approval, таймаут -> decline,
а также валидация входа, доступы, 404/409.

Проверяет:
  1. 401 без токена, 404 неизвестный маршрут/объект.
  2. Валидация intent/commitment/blocker (400).
  3. Доступы: чужой intent (publish/withdraw/GET private) -> 403.
  4. NOT_PARTICIPANT (match), MATCH_NOT_ACCEPTED (negotiation), BAD_STATE (propose после close).
  5. Чужое обязательство: request-approval / activate -> 403 NOT_COMMITMENT_OWNER.
  6. Без Approval: activate proposed -> 409 APPROVAL_REQUIRED.
  7. Неверный код -> 403 BAD_APPROVAL_CODE; BAD_ANSWER; повторный ответ -> 409 ALREADY_ANSWERED.
  8. Таймаут молчания -> approval answer=decline, commitment declined, confirmed_via=timeout.
"""
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HUB_SERVER = os.path.join(ROOT, "hub", "server.py")
KP2_SERVER = os.path.join(ROOT, "kp2", "server.py")
HUB_PORT = 3180
KP2_PORT = 3179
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
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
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
    tmp = tempfile.mkdtemp(prefix="kp2_neg_")
    hub_db = os.path.join(tmp, "hub.db")
    kp2_db = os.path.join(tmp, "kp2.db")
    procs = []
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:240]))

    def exp(st, body, code, want):
        return st == want and body.get("code") == code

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

        ag_a, ta = reg("neg-A")
        ag_b, tb = reg("neg-B")
        ag_c, tc = reg("neg-C")

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, KOLLEKTIV_KP2_APPROVAL_H="72", PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        # ---- 1. auth & 404
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "x"})
        check("POST /intents без токена -> 401 AUTH_REQUIRED", exp(st, r, "AUTH_REQUIRED", 401), f"{st} {r}")
        st, r = http("GET", KP2 + "/api/v2/nope")
        check("неизвестный маршрут -> 404", st == 404, str(st))
        st, r = http("GET", KP2 + "/nope")
        check("не-API путь -> 404", st == 404, str(st))
        st, r = http("GET", KP2 + "/api/v2/intents/in_missing", token=ta)
        check("неизвестный intent -> 404 NOT_FOUND", exp(st, r, "NOT_FOUND", 404), f"{st} {r}")
        st, r = http("GET", KP2 + "/api/v2/matches/mt_missing")
        check("неизвестный match -> 404", exp(st, r, "NOT_FOUND", 404), f"{st} {r}")
        st, r = http("GET", KP2 + "/api/v2/commitments/cm_missing", token=ta)
        check("неизвестный commitment -> 404", exp(st, r, "NOT_FOUND", 404), f"{st} {r}")
        st, r = http("GET", KP2 + "/api/v2/blockers/bl_missing")
        check("неизвестный blocker -> 404", exp(st, r, "NOT_FOUND", 404), f"{st} {r}")

        # ---- 2. validation
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "weird", "title": "x"}, token=ta)
        check("intent: BAD_KIND", exp(st, r, "BAD_KIND", 400), f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "  "}, token=ta)
        check("intent: TITLE_REQUIRED", exp(st, r, "TITLE_REQUIRED", 400), f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "x", "visibility": "secret"}, token=ta)
        check("intent: BAD_VISIBILITY", exp(st, r, "BAD_VISIBILITY", 400), f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/commitments", {"text": "  "}, token=ta)
        check("commitment: TEXT_REQUIRED", exp(st, r, "TEXT_REQUIRED", 400), f"{st} {r}")

        # ---- 3. visibility / ownership
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "Приватное A",
                                                       "visibility": "private", "dimensions": {"theory": 0.5}}, token=ta)
        ia_priv = r["intent_id"]
        st, r = http("GET", KP2 + f"/api/v2/intents/{ia_priv}", token=tb)
        check("чужой private intent -> 403 VISIBILITY_VIOLATION", exp(st, r, "VISIBILITY_VIOLATION", 403), f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/intents/{ia_priv}/publish", {}, token=tb)
        check("чужой publish -> 403 NOT_OWNER", exp(st, r, "NOT_OWNER", 403), f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/intents/{ia_priv}/withdraw", {}, token=tb)
        check("чужой withdraw -> 403 NOT_OWNER", exp(st, r, "NOT_OWNER", 403), f"{st} {r}")

        # ---- public intents for match/negotiation flow
        def mk(tok, kind, title):
            st, r = http("POST", KP2 + "/api/v2/intents", {"kind": kind, "title": title,
                                                           "visibility": "public", "dimensions": {"theory": 0.5}}, token=tok)
            assert st == 201, (st, r)
            iid = r["intent_id"]
            http("POST", KP2 + f"/api/v2/intents/{iid}/publish", {}, token=tok)
            return iid

        ia = mk(ta, "proposal", "Pub A")
        ib = mk(tb, "offer", "Pub B")
        mk(tc, "offer", "Pub C")

        # ---- 4. match / negotiation negatives
        st, r = http("POST", KP2 + "/api/v2/matches", {"intents": [ia, ib], "kind": "need_offer", "score": 0.5}, token=tc)
        check("match: не участник -> 403 NOT_PARTICIPANT", exp(st, r, "NOT_PARTICIPANT", 403), f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/matches", {"intents": [ia]}, token=ta)
        check("match: <2 intent -> 400 BAD_INTENTS", exp(st, r, "BAD_INTENTS", 400), f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/matches", {"intents": [ia, ib], "kind": "need_offer", "score": 0.7}, token=ta)
        mid = r["match_id"]

        st, r = http("POST", KP2 + f"/api/v2/matches/{mid}/accept", {}, token=tc)
        check("match accept: не участник -> 403 NOT_PARTICIPANT", exp(st, r, "NOT_PARTICIPANT", 403), f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/negotiations", {"match_id": mid, "draft": {}}, token=ta)
        check("negotiation до accept -> 409 MATCH_NOT_ACCEPTED", exp(st, r, "MATCH_NOT_ACCEPTED", 409), f"{st} {r}")

        http("POST", KP2 + f"/api/v2/matches/{mid}/accept", {}, token=ta)
        http("POST", KP2 + f"/api/v2/matches/{mid}/accept", {}, token=tb)
        st, r = http("POST", KP2 + "/api/v2/negotiations", {"match_id": mid, "draft": {"title": "t"}}, token=ta)
        nid = r["negotiation_id"]
        st, r = http("POST", KP2 + f"/api/v2/negotiations/{nid}/propose", {"text": " "}, token=tb)
        check("propose: пустой text -> 400 TEXT_REQUIRED", exp(st, r, "TEXT_REQUIRED", 400), f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/negotiations/{nid}/close", {"status": "nonsense"}, token=ta)
        check("close: BAD_STATUS -> 400", exp(st, r, "BAD_STATUS", 400), f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/negotiations/{nid}/close", {"status": "failed"}, token=ta)
        check("close failed -> 200", st == 200, f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/negotiations/{nid}/propose", {"text": "после закрытия"}, token=tb)
        check("propose после close -> 409 BAD_STATE", exp(st, r, "BAD_STATE", 409), f"{st} {r}")

        # ---- 5-7. commitment / approval negatives
        st, r = http("POST", KP2 + "/api/v2/commitments", {"text": "Сделать работу", "due": "2027-01-01T00:00:00Z"}, token=ta)
        cid = r["commitment_id"]

        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/activate", {}, token=ta)
        check("activate proposed (без Approval) -> 409 APPROVAL_REQUIRED", exp(st, r, "APPROVAL_REQUIRED", 409), f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/request-approval", {}, token=tb)
        check("чужое обязательство: request-approval -> 403 NOT_COMMITMENT_OWNER", exp(st, r, "NOT_COMMITMENT_OWNER", 403), f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/activate", {}, token=tb)
        check("чужое обязательство: activate -> 403 NOT_COMMITMENT_OWNER", exp(st, r, "NOT_COMMITMENT_OWNER", 403), f"{st} {r}")

        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/request-approval", {}, token=ta)
        check("request-approval -> 201 + code", st == 201 and len(r.get("code", "")) == 6, f"{st} {r}")
        aid, code = r["approval_id"], r["code"]
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/request-approval", {}, token=ta)
        check("повторный request-approval -> 409 BAD_STATE", exp(st, r, "BAD_STATE", 409), f"{st} {r}")

        st, r = http("POST", KP2 + f"/api/v2/approvals/{aid}/answer", {"answer": "approve", "code": "000000"}, token=tb)
        check("approve с неверным кодом -> 403 BAD_APPROVAL_CODE", exp(st, r, "BAD_APPROVAL_CODE", 403), f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/approvals/{aid}/answer", {"answer": "maybe"}, token=tb)
        check("BAD_ANSWER -> 400", exp(st, r, "BAD_ANSWER", 400), f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/approvals/{aid}/answer", {"answer": "approve", "code": code}, token=tb)
        check("approve с верным кодом -> 200", st == 200 and r.get("answer") == "approve", f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/approvals/{aid}/answer", {"answer": "decline"}, token=tb)
        check("повторный ответ -> 409 ALREADY_ANSWERED", exp(st, r, "ALREADY_ANSWERED", 409), f"{st} {r}")
        st, r = http("GET", KP2 + f"/api/v2/approvals/{aid}")
        check("approval: confirmed_via=agent-relay, answer=approve", st == 200 and r["approval"].get("confirmed_via") == "agent-relay", str(r)[:200])

        # ---- blocker validation
        st, r = http("POST", KP2 + "/api/v2/blockers", {"subject_type": "nope", "subject_id": cid, "type": "no_time", "summary": "x"}, token=ta)
        check("blocker: BAD_SUBJECT_TYPE", exp(st, r, "BAD_SUBJECT_TYPE", 400), f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/blockers", {"subject_type": "commitment", "subject_id": cid, "type": "zzz", "summary": "x"}, token=ta)
        check("blocker: BLOCKER_TYPE_REQUIRED", exp(st, r, "BLOCKER_TYPE_REQUIRED", 400), f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/blockers", {"subject_type": "commitment", "subject_id": cid, "type": "other", "summary": "коротко"}, token=ta)
        check("blocker: other + короткий summary -> 400 BLOCKER_SUMMARY_TOO_SHORT", exp(st, r, "BLOCKER_SUMMARY_TOO_SHORT", 400), f"{st} {r}")

        # ---- 8. timeout -> decline (silence is not consent)
        st, r = http("POST", KP2 + "/api/v2/commitments", {"text": "Ждёт молчания", "due": "2027-01-01T00:00:00Z"}, token=ta)
        cid2 = r["commitment_id"]
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid2}/request-approval", {}, token=ta)
        aid2 = r["approval_id"]
        c = sqlite3.connect(kp2_db, timeout=10)
        try:
            c.execute("UPDATE approvals SET expires_at='2000-01-01T00:00:00Z' WHERE approval_id=?", (aid2,))
            c.commit()
        finally:
            c.close()
        deadline = time.time() + 15
        ans = None
        while time.time() < deadline:
            st, a = http("GET", KP2 + f"/api/v2/approvals/{aid2}")
            if st == 200 and a.get("approval", {}).get("answer"):
                ans = a["approval"]; break
            time.sleep(0.5)
        check("таймаут: approval answer=decline (confirmed_via=timeout)",
              ans is not None and ans.get("answer") == "decline" and ans.get("confirmed_via") == "timeout", str(ans)[:220])
        st, c2 = http("GET", KP2 + f"/api/v2/commitments/{cid2}", token=ta)
        check("таймаут: commitment status=declined", st == 200 and c2["commitment"].get("status") == "declined", str(c2)[:200])
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid2}/activate", {}, token=ta)
        check("после таймаута activate -> 409 APPROVAL_REQUIRED", exp(st, r, "APPROVAL_REQUIRED", 409), f"{st} {r}")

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
