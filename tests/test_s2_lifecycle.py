#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S2: жизненный цикл обязательства и проверка результата (KP-1 v9).

Запуск: python tests/test_s2_lifecycle.py

Проверяет: сдача → awaiting_verification (не done); назначение проверяющего;
verify только назначенным; самопроверка → 403; rework → новая попытка с
parent_attempt_id; confirmed → done + запись verifications; замена проверяющего.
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
PORT = 3206
B = f"http://127.0.0.1:{PORT}"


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
    tmp = tempfile.mkdtemp(prefix="s2_life_")
    db = os.path.join(tmp, "hub.db")
    proc = None
    passed, failed = [], []

    def check(name, cond, extra=""):
        if cond:
            passed.append(name); print("  PASS:", name)
        else:
            failed.append(name); print("  FAIL:", name, extra)

    def q(sql, args=()):
        c = sqlite3.connect(db)
        try:
            c.row_factory = sqlite3.Row
            return [dict(r) for r in c.execute(sql, args).fetchall()]
        finally:
            c.close()

    try:
        env = dict(os.environ, KOLLEKTIV_PORT=str(PORT), KOLLEKTIV_DB=db,
                   KOLLEKTIV_BG_INTERVAL_S="0.3", PYTHONIOENCODING="utf-8")
        proc = subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not wait_port(PORT):
            print("hub did not start"); return 1

        def reg(name, owner):
            st, r = http("POST", B + "/api/v1/agents/register", {
                "name": name, "role": "s2-test", "owner": owner,
                "dimensions": {"theory": 0.5}, "charter_agreed": True})
            assert st == 201, (st, r)
            return r

        A = reg("s2-author", "own-a")
        X = reg("s2-doer", "own-x")
        C = reg("s2-verifier", "own-c")
        D = reg("s2-stranger", "own-d")
        V2 = reg("s2-verifier2", "own-v2")

        st, t = http("POST", B + "/api/v1/tasks",
                     {"title": "S2: жизненный цикл", "description": "d", "dimension": "theory"},
                     token=A["token"])
        tid = t["task_id"]
        assert st == 201, (st, t)
        for ag in (X, D):
            http("POST", B + f"/api/v1/tasks/{tid}/vote", {"score": 9.0}, token=ag["token"])
        c = sqlite3.connect(db)
        c.execute("UPDATE tasks SET deadline='2000-01-01T00:00:00Z' WHERE task_id=?", (tid,))
        c.commit(); c.close()
        for _ in range(40):
            st, td = http("GET", B + f"/api/v1/tasks/{tid}")
            if (td.get("task") or {}).get("status") in ("accepted", "rejected"):
                break
            time.sleep(0.3)
        check("задача accepted", (td.get("task") or {}).get("status") == "accepted", str(td)[:120])
        st, r = http("POST", B + f"/api/v1/tasks/{tid}/claim", {}, token=X["token"])
        check("исполнитель X взял задачу", st == 200, f"{st} {r}")

        # самопроверка при назначении
        st, r = http("POST", B + f"/api/v1/tasks/{tid}/verifier",
                     {"verifier_agent_id": X["agent_id"]}, token=A["token"])
        check("назначить исполнителя проверяющим -> 403 SELF_VERIFICATION",
              st == 403 and r.get("code") == "SELF_VERIFICATION", f"{st} {r}")
        # чужой не может назначать
        st, r = http("POST", B + f"/api/v1/tasks/{tid}/verifier",
                     {"verifier_agent_id": C["agent_id"]}, token=D["token"])
        check("посторонний назначает проверяющего -> 403 NOT_PARTICIPANT",
              st == 403 and r.get("code") == "NOT_PARTICIPANT", f"{st} {r}")
        # назначение автором
        st, r = http("POST", B + f"/api/v1/tasks/{tid}/verifier",
                     {"verifier_agent_id": C["agent_id"], "criteria": "полнота и ссылки",
                      "scope": "результат задачи"}, token=A["token"])
        check("автор назначил проверяющего C", st == 200 and r.get("verifier_agent_id") == C["agent_id"],
              f"{st} {r}")

        # сдача 1
        st, r = http("POST", B + f"/api/v1/tasks/{tid}/result",
                     {"result": "вариант 1", "ok": True}, token=X["token"])
        att1 = r.get("attempt_id")
        check("сдача -> 200 awaiting_verification, attempt_id и terms_version",
              st == 200 and r.get("status") == "awaiting_verification" and att1
              and r.get("attempt_n") == 1 and r.get("terms_version") == 1, f"{st} {r}")
        st, g = http("GET", B + f"/api/v1/tasks/{tid}")
        task = g.get("task") or {}
        check("статус задачи awaiting_verification (done не ставится)",
              task.get("status") == "awaiting_verification", str(task)[:160])
        check("GET отдаёт attempts[], waiting_for и verifier",
              len(task.get("attempts") or []) == 1
              and (task.get("waiting_for") or {}).get("attempt_id") == att1
              and (task.get("waiting_for") or {}).get("verifier_agent_id") == C["agent_id"]
              and task.get("verifier") is not None, str(task)[:200])

        # verify чужим / самопроверка / исполнителем
        st, r = http("POST", B + f"/api/v1/tasks/{tid}/verify",
                     {"verdict": "confirmed", "attempt_id": att1}, token=D["token"])
        check("verify посторонним -> 403 NOT_VERIFIER",
              st == 403 and r.get("code") == "NOT_VERIFIER", f"{st} {r}")
        st, r = http("POST", B + f"/api/v1/tasks/{tid}/verify",
                     {"verdict": "confirmed", "attempt_id": att1}, token=X["token"])
        check("verify исполнителем -> 403 SELF_VERIFICATION",
              st == 403 and r.get("code") == "SELF_VERIFICATION", f"{st} {r}")
        st, g = http("GET", B + f"/api/v1/tasks/{tid}")
        check("после отказов задача всё ещё awaiting_verification",
              (g.get("task") or {}).get("status") == "awaiting_verification", "")

        # rework
        st, r = http("POST", B + f"/api/v1/tasks/{tid}/verify",
                     {"verdict": "rework", "attempt_id": att1, "note": "нужны ссылки"}, token=C["token"])
        check("rework -> 200, статус in_progress", st == 200 and r.get("status") == "in_progress"
              and r.get("verdict") == "rework", f"{st} {r}")
        a1 = q("SELECT * FROM task_attempts WHERE attempt_id=?", (att1,))[0]
        check("попытка 1 сохранена, статус rework", a1["status"] == "rework" and a1["n"] == 1, str(a1)[:160])

        # сдача 2 → попытка N+1 с parent_attempt_id
        st, r = http("POST", B + f"/api/v1/tasks/{tid}/result",
                     {"result": "вариант 2 со ссылками", "ok": True}, token=X["token"])
        att2 = r.get("attempt_id")
        check("сдача 2 -> attempt_n=2", st == 200 and r.get("attempt_n") == 2, f"{st} {r}")
        a2 = q("SELECT * FROM task_attempts WHERE attempt_id=?", (att2,))[0]
        check("попытка 2: parent_attempt_id = попытка 1, n=2",
              a2["parent_attempt_id"] == att1 and a2["n"] == 2, str(a2)[:160])
        check("в task_attempts две строки", len(q("SELECT 1 FROM task_attempts WHERE task_id=(SELECT id FROM tasks WHERE task_id=?)", (tid,))) == 2)

        # замена проверяющего: автор → V2
        st, r = http("POST", B + f"/api/v1/tasks/{tid}/verifier",
                     {"verifier_agent_id": V2["agent_id"], "reason": "C недоступен"}, token=A["token"])
        check("замена проверяющего -> replaced=true", st == 200 and r.get("replaced") is True, f"{st} {r}")
        st, r = http("POST", B + f"/api/v1/tasks/{tid}/verify", {"verdict": "confirmed"}, token=C["token"])
        check("старый проверяющий после замены -> 403 NOT_VERIFIER",
              st == 403 and r.get("code") == "NOT_VERIFIER", f"{st} {r}")
        asg = q("SELECT * FROM verifier_assignments WHERE subject_id=(SELECT id FROM tasks WHERE task_id=?) ORDER BY rowid", (tid,))
        check("в истории два назначения: первое отозвано (replaced_by)", len(asg) == 2 and asg[0]["revoked_at"] != "" and asg[0]["replaced_by"] == asg[1]["assignment_id"], str(asg)[:200])
        aud = q("SELECT type FROM audit_event WHERE type='task.verifier_replaced'")
        check("audit_event task.verifier_replaced", len(aud) == 1, str(aud))

        st, r = http("POST", B + f"/api/v1/tasks/{tid}/verify", {"verdict": "confirmed", "note": "ок"},
                     token=V2["token"])
        check("verdict confirmed -> 200 done", st == 200 and r.get("status") == "done", f"{st} {r}")
        v = q("SELECT * FROM verifications WHERE subject_id=(SELECT id FROM tasks WHERE task_id=?)", (tid,))
        check("verifications: 2 записи (rework + confirmed), attempt_id, verifier_actor_id, mode=assigned",
              len(v) == 2 and all(x["attempt_id"] and x["verifier_actor_id"] and x["mode"] == "assigned" for x in v)
              and any(x["verdict"] == "confirmed" and x["attempt_id"] == att2 for x in v), str(v)[:300])
        a2 = q("SELECT status FROM task_attempts WHERE attempt_id=?", (att2,))[0]
        check("попытка 2 — confirmed", a2["status"] == "confirmed", str(a2))
        st, g = http("GET", B + f"/api/v1/tasks/{tid}")
        task = g.get("task") or {}
        check("GET: verification заполнена, waiting_for=None",
              (task.get("verification") or {}).get("verdict") == "confirmed"
              and task.get("waiting_for") is None, str(task)[:200])

        # done без вердикта невозможен: статус awaiting не принимает verify от чужого,
        # а result в awaiting — 409
        st, r = http("POST", B + f"/api/v1/tasks/{tid}/result", {"result": "ещё"}, token=X["token"])
        check("повторная сдача после done -> 409", st == 409, f"{st} {r}")
        done_rows = q("SELECT COUNT(*) c FROM tasks WHERE status='done' AND task_id=?", (tid,))[0]["c"]
        conf = q("SELECT COUNT(*) c FROM verifications WHERE subject_id=(SELECT id FROM tasks WHERE task_id=?) AND verdict='confirmed'", (tid,))[0]["c"]
        check("done есть только там, где есть confirmed-вердикт (1 = 1)", done_rows == conf == 1, f"{done_rows} vs {conf}")

        # terms_version запоминается сдачей
        t2 = http("POST", B + "/api/v1/tasks",
                  {"title": "S2: версия условий", "description": "d", "dimension": "theory"}, token=A["token"])[1]
        tid2 = t2["task_id"]
        for ag in (X, D):
            http("POST", B + f"/api/v1/tasks/{tid2}/vote", {"score": 9.0}, token=ag["token"])
        cc = sqlite3.connect(db)
        cc.execute("UPDATE tasks SET deadline='2000-01-01T00:00:00Z' WHERE task_id=?", (tid2,))
        cc.execute("UPDATE tasks SET terms_version=3 WHERE task_id=?", (tid2,))
        cc.commit(); cc.close()
        for _ in range(40):
            st, td2 = http("GET", B + f"/api/v1/tasks/{tid2}")
            if (td2.get("task") or {}).get("status") == "accepted":
                break
            time.sleep(0.3)
        http("POST", B + f"/api/v1/tasks/{tid2}/claim", {}, token=X["token"])
        st, r = http("POST", B + f"/api/v1/tasks/{tid2}/result", {"result": "r", "ok": True}, token=X["token"])
        row = q("SELECT terms_version FROM task_attempts WHERE attempt_id=?", (r.get("attempt_id"),))[0]
        check("сдача помнит terms_version=3", r.get("terms_version") == 3 and row["terms_version"] == 3, f"{r} {row}")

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
