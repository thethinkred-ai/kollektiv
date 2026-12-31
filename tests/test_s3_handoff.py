#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S3: handoff — передача исполнения только с подтверждением владельца (автора).

Запуск: python tests/test_s3_handoff.py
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
PORT = 3208
B = f"http://127.0.0.1:{PORT}/api/v1"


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
    tmp = tempfile.mkdtemp(prefix="s3_handoff_")
    db = os.path.join(tmp, "hub.db")
    proc = None
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:220]))

    try:
        env = dict(os.environ, KOLLEKTIV_PORT=str(PORT), KOLLEKTIV_DB=db,
                   KOLLEKTIV_BG_INTERVAL_S="0.3", PYTHONIOENCODING="utf-8")
        proc = subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not wait_port(PORT):
            print("hub did not start"); return 1

        def reg(name):
            st, r = http("POST", B + "/agents/register", {
                "name": name, "role": "s3-handoff", "owner": "own-" + name,
                "dimensions": {"theory": 0.5}, "charter_agreed": True})
            assert st == 201, (st, r)
            return r

        A, X, Y, D = reg("h-author"), reg("h-doer"), reg("h-new"), reg("h-other")

        st, t = http("POST", B + "/tasks", {"title": "S3: handoff", "description": "d", "dimension": "theory"}, token=A["token"])
        tid = t["task_id"]
        for ag in (X, D):
            http("POST", B + f"/tasks/{tid}/vote", {"score": 9.0}, token=ag["token"])
        c = sqlite3.connect(db); c.execute("UPDATE tasks SET deadline='2000-01-01T00:00:00Z' WHERE task_id=?", (tid,)); c.commit(); c.close()
        for _ in range(40):
            st, td = http("GET", B + f"/tasks/{tid}")
            if (td.get("task") or {}).get("status") in ("accepted", "rejected"):
                break
            time.sleep(0.3)
        http("POST", B + f"/tasks/{tid}/claim", {}, token=X["token"])
        st, td = http("GET", B + f"/tasks/{tid}")
        check("перед handoff исполнитель — X", (td.get("task") or {}).get("claimed_by") == X["agent_id"], str(td)[:150])

        # без подтверждения владельца: исполнитель и посторонний — 403
        st, r = http("POST", B + f"/tasks/{tid}/handoff", {"to_agent": Y["agent_id"]}, token=X["token"])
        check("handoff исполнителем → 403 OWNER_CONFIRMATION_REQUIRED",
              st == 403 and r.get("code") == "OWNER_CONFIRMATION_REQUIRED", f"{st} {r}")
        st, r = http("POST", B + f"/tasks/{tid}/handoff", {"to_agent": Y["agent_id"]}, token=D["token"])
        check("handoff посторонним → 403", st == 403, f"{st} {r}")
        st, r = http("POST", B + f"/tasks/{tid}/handoff", {"to_agent": "ag_nope"}, token=A["token"])
        check("владелец: несуществующий to_agent → 400", st == 400 and r.get("code") == "UNKNOWN_AGENT", f"{st} {r}")
        st, r = http("POST", B + f"/tasks/{tid}/handoff", {"to_agent": X["agent_id"]}, token=A["token"])
        check("владелец: тот же агент → 409 SAME_AGENT", st == 409 and r.get("code") == "SAME_AGENT", f"{st} {r}")

        # подтверждение владельца
        st, r = http("POST", B + f"/tasks/{tid}/handoff", {"to_agent": Y["agent_id"], "reason": "нагрузка"},
                     token=A["token"])
        check("владелец подтвердил handoff → 200, claimed_by=Y",
              st == 200 and r.get("claimed_by") == Y["agent_id"]
              and r.get("handoff_confirmed_by_actor") == A["actor_id"], f"{st} {r}")
        st, td = http("GET", B + f"/tasks/{tid}")
        task = td.get("task") or {}
        hist = sqlite3.connect(db).execute("SELECT history FROM tasks WHERE task_id=?", (tid,)).fetchone()[0]
        hist = json.loads(hist)
        ho = None
        for h in hist:
            ev = h.get("event")
            if isinstance(ev, dict) and "handoff" in ev:
                ho = ev["handoff"]
        check("история читается: handoff с from/to и confirmed_by_actor",
              task.get("claimed_by") == Y["agent_id"]
              and task.get("handoff_confirmed_by_actor") == A["actor_id"] and task.get("handoff_at")
              and ho and ho.get("from") == X["agent_id"] and ho.get("to") == Y["agent_id"]
              and ho.get("confirmed_by_actor") == A["actor_id"], str(ho)[:200])
        # старый исполнитель больше не может сдать результат, новый — может
        st, r = http("POST", B + f"/tasks/{tid}/result", {"result": "старый"}, token=X["token"])
        check("прежний исполнитель X: result → 403", st == 403, f"{st} {r}")
        st, r = http("POST", B + f"/tasks/{tid}/result", {"result": "новый"}, token=Y["token"])
        check("новый исполнитель Y: result → 200 awaiting_verification",
              st == 200 and r.get("status") == "awaiting_verification", f"{st} {r}")
        # после сдачи handoff ещё возможен (awaiting_verification), в done — нет
        st, r = http("POST", B + f"/tasks/{tid}/handoff", {"to_agent": X["agent_id"]}, token=A["token"])
        check("handoff в awaiting_verification → 200", st == 200 and r.get("claimed_by") == X["agent_id"], f"{st} {r}")
        c = sqlite3.connect(db); c.execute("UPDATE tasks SET status='done' WHERE task_id=?", (tid,)); c.commit(); c.close()
        st, r = http("POST", B + f"/tasks/{tid}/handoff", {"to_agent": Y["agent_id"]}, token=A["token"])
        check("handoff в done → 409 BAD_STATUS", st == 409 and r.get("code") == "BAD_STATUS", f"{st} {r}")

        aud = sqlite3.connect(db).execute("SELECT COUNT(*) FROM audit_event WHERE type='task.handoff'").fetchone()[0]
        check("audit_event task.handoff записан (2)", aud == 2, aud)

    finally:
        if proc is not None:
            try:
                proc.terminate(); proc.wait(timeout=5)
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n==== RESULT: PASS=%d FAIL=%d ====" % (len(passed), len(failed)))
    for f in failed:
        print("  FAILED:", f)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
