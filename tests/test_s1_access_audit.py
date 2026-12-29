#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S1 access & audit tests (решения 1.15, 1.27-утечка, E4).

Запуск: python tests/test_s1_access_audit.py

Проверяет:
  1. GET /api/v2/commitments и /commitments/{id} без токена -> 401 AUTH_REQUIRED.
  2. Чужое обязательство: detail -> 403, список -> пусто.
  3. Отозванный scope -> 403 SCOPE_REQUIRED и запись audit_event action_rejected
     (объект не создан, в public_feed события нет).
  4. KP-1: автономия L0 -> 403 AUTONOMY_LIMIT + audit_event action_rejected.
  5. KP-1: конкурентный claim (2 потока) -> ровно один успех; audit_event
     task.claimed с actor_id и basis_kind=autonomy.
"""
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HUB_SERVER = os.path.join(ROOT, "hub", "server.py")
KP2_SERVER = os.path.join(ROOT, "kp2", "server.py")
HUB_PORT = 3202
KP2_PORT = 3201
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


def register(name, owner="test", autonomy=2):
    st, r = http("POST", HUB + "/api/v1/agents/register", {
        "name": name, "role": "s1-test", "owner": owner, "autonomy": autonomy,
        "dimensions": {"theory": 0.5, "technology": 0.5}, "charter_agreed": True})
    assert st == 201, f"register: {st} {r}"
    return r["agent_id"], r["token"], r.get("actor_id", "")


def main():
    tmp = tempfile.mkdtemp(prefix="s1_access_")
    hub_db = os.path.join(tmp, "hub.db")
    kp2_db = os.path.join(tmp, "kp2.db")
    procs = []
    passed, failed = [], []

    def check(name, cond, extra=""):
        if cond:
            passed.append(name); print("  PASS:", name)
        else:
            failed.append(name); print("  FAIL:", name, extra)

    def q(db, sql, args=()):
        c = sqlite3.connect(db)
        try:
            c.row_factory = sqlite3.Row
            return [dict(r) for r in c.execute(sql, args).fetchall()]
        finally:
            c.close()

    try:
        env = dict(os.environ, KOLLEKTIV_PORT=str(HUB_PORT), KOLLEKTIV_DB=hub_db,
                   KOLLEKTIV_BG_INTERVAL_S="0.3", PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(HUB_PORT):
            print("hub did not start"); return 1
        ag_a, ta, _ = register("s1-A", owner="own-a")
        ag_b, tb, _ = register("s1-B", owner="own-b")
        ag_l0, tl0, _ = register("s1-L0", owner="own-l0", autonomy=0)

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, KOLLEKTIV_KP2_APPROVAL_H="72", PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        # --- 1-2. /commitments: без токена 401, чужое 403, своё 200
        st, c = http("POST", KP2 + "/api/v2/commitments",
                     {"text": "S1: проверить доступ к списку", "due": "2027-01-01T00:00:00Z"}, token=ta)
        cid = c.get("commitment_id")
        check("A создал обязательство (201)", st == 201 and bool(cid), f"{st} {c}")

        st, r = http("GET", KP2 + "/api/v2/commitments")
        check("GET /commitments без токена -> 401 AUTH_REQUIRED",
              st == 401 and r.get("code") == "AUTH_REQUIRED", f"{st} {r}")
        st, r = http("GET", KP2 + "/api/v2/commitments/" + str(cid))
        check("GET /commitments/{id} без токена -> 401 AUTH_REQUIRED",
              st == 401 and r.get("code") == "AUTH_REQUIRED", f"{st} {r}")
        st, r = http("GET", KP2 + "/api/v2/commitments/" + str(cid), token=tb)
        check("чужое обязательство (B) -> 403 FORBIDDEN",
              st == 403 and r.get("code") == "FORBIDDEN", f"{st} {r}")
        st, r = http("GET", KP2 + "/api/v2/commitments", token=tb)
        check("список B — только свои (A не виден)",
              st == 200 and all(x.get("commitment_id") != cid for x in r.get("commitments", [])), f"{st} {r}")
        st, r = http("GET", KP2 + "/api/v2/commitments/" + str(cid), token=ta)
        check("своё обязательство (A) -> 200 и text на месте",
              st == 200 and r.get("commitment", {}).get("text", "").startswith("S1:"), f"{st} {r}")

        # --- 3. отозванный scope -> 403 + action_rejected (E4)
        c2 = sqlite3.connect(kp2_db)
        c2.execute("INSERT INTO agent_scopes (agent_id, scope, granted_at, revoked_at) VALUES (?,?,?,?)",
                   (ag_b, "intent.create", "2026-12-29T00:00:00Z", "2026-12-29T00:00:00Z"))
        c2.commit()
        c2.close()
        before = len(q(kp2_db, "SELECT 1 FROM intents"))
        st, r = http("POST", KP2 + "/api/v2/intents",
                     {"kind": "proposal", "title": "S1: отозванный scope"}, token=tb)
        check("отозванный scope -> 403 SCOPE_REQUIRED",
              st == 403 and r.get("code") == "SCOPE_REQUIRED", f"{st} {r}")
        after = len(q(kp2_db, "SELECT 1 FROM intents"))
        check("объект не создан (intents не вырос)", before == after, f"{before} -> {after}")
        rej = q(kp2_db, "SELECT * FROM audit_event WHERE type='action_rejected' AND actor_agent=?", (ag_b,))
        check("audit_event action_rejected записан (reason=scope_revoked)",
              len(rej) == 1 and "scope_revoked" in (rej[0]["data"] or ""), str(rej)[:200])
        pub = q(kp2_db, "SELECT * FROM public_feed WHERE type='action_rejected'")
        check("action_rejected не попадает в public_feed", pub == [], str(pub)[:120])

        # --- 4. KP-1: L0 -> 403 AUTONOMY_LIMIT + action_rejected
        st, r = http("POST", HUB + "/api/v1/tasks",
                     {"title": "S1: L0 не должен создать", "description": "x", "dimension": "theory"},
                     token=tl0)
        check("L0 POST /tasks -> 403 AUTONOMY_LIMIT",
              st == 403 and r.get("code") == "AUTONOMY_LIMIT", f"{st} {r}")
        rejh = q(hub_db, "SELECT * FROM audit_event WHERE type='action_rejected' AND actor_agent=?", (ag_l0,))
        check("KP-1 audit_event action_rejected (autonomy_limit)",
              len(rejh) == 1 and "autonomy_limit" in (rejh[0]["data"] or ""), str(rejh)[:200])

        # --- 5. конкурентный claim: ровно один успех
        st, t = http("POST", HUB + "/api/v1/tasks",
                     {"title": "S1: конкурентный claim", "description": "d", "dimension": "theory"},
                     token=ta)
        tid = t.get("task_id")
        check("A предложил задачу", st == 201 and bool(tid), f"{st} {t}")
        st, _ = http("POST", HUB + f"/api/v1/tasks/{tid}/vote", {"score": 9.0}, token=tb)
        check("B проголосовал", st == 200, str(st))
        c3 = sqlite3.connect(hub_db)
        c3.execute("UPDATE tasks SET deadline='2000-01-01T00:00:00Z' WHERE task_id=?", (tid,))
        c3.commit(); c3.close()
        # окно закрывает фоновый поток (<= ~5 c); ждём accepted
        status = None
        for _ in range(40):
            st, td = http("GET", HUB + f"/api/v1/tasks/{tid}")
            status = (td.get("task") or {}).get("status")
            if status in ("accepted", "rejected"):
                break
            time.sleep(0.3)
        check("задача стала accepted", status == "accepted", str(status))

        results = []

        def claim():
            s, b = http("POST", HUB + f"/api/v1/tasks/{tid}/claim", {}, token=ta)
            results.append((s, b.get("code")))

        th1, th2 = threading.Thread(target=claim), threading.Thread(target=claim)
        th1.start(); th2.start(); th1.join(); th2.join()
        ok = [x for x in results if x[0] == 200]
        fail = [x for x in results if x[0] == 409]
        check("конкурентный claim: один 200, один 409", len(ok) == 1 and len(fail) == 1, str(results))
        au = q(hub_db, "SELECT * FROM audit_event WHERE type='task.claimed' AND subject_ref=?", ("task:" + str(tid),))
        check("audit_event task.claimed: actor_id и basis_kind=autonomy",
              len(au) == 1 and au[0]["actor_id"] and au[0]["basis_kind"] == "autonomy", str(au)[:200])
        st, td = http("GET", HUB + f"/api/v1/tasks/{tid}")
        task = td.get("task") or {}
        check("задача несёт claimant_actor_id",
              bool(task.get("claimant_actor_id")) and task.get("claimant_actor_id", "").startswith("hub:actor:"),
              str(task)[:200])

        # --- 6. отзыв агента: событие agent.revoked, дальше 403
        ag_r, tr_, _ = register("s1-rev", owner="own-rev")
        st, r = http("POST", HUB + "/api/v1/agents/revoke", {}, token=tr_)
        check("POST /agents/revoke -> 200", st == 200, f"{st} {r}")
        rv = q(hub_db, "SELECT * FROM audit_event WHERE type='agent.revoked' AND actor_agent=?", (ag_r,))
        check("audit_event agent.revoked записан с actor_id", len(rv) == 1 and rv[0]["actor_id"], str(rv)[:200])
        st, r = http("POST", HUB + "/api/v1/tasks",
                     {"title": "S1: отозванный агент", "description": "d", "dimension": "theory"}, token=tr_)
        check("отозванный агент -> 403", st == 403, f"{st} {r}")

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
