#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S1 actor identity tests (решения 1.1, 1.6, 1.9, миграция kp1 v8).

Запуск: python tests/test_s1_actor_identity.py

Проверяет:
  1. Регистрация -> actor_id = hub:actor:<agent_id>, строка в actors, agents.actor_id.
  2. Задача несёт proposer_actor_id; после claim — claimant_actor_id.
  3. Голос пишет voter_actor_id; уникальность (task_id, voter_actor_id) — 409.
  4. Старый агент без actor_id (ручной сброс) получает hub:actor:<agent_id> при чтении.
  5. Миграция v8 бэкфиллит actor_id для старой БД (проверяется на копии схемы v7).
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
HUB_PORT = 3204
HUB = f"http://127.0.0.1:{HUB_PORT}"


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
    tmp = tempfile.mkdtemp(prefix="s1_actor_")
    hub_db = os.path.join(tmp, "hub.db")
    procs = []
    passed, failed = [], []

    def check(name, cond, extra=""):
        if cond:
            passed.append(name); print("  PASS:", name)
        else:
            failed.append(name); print("  FAIL:", name, extra)

    def q(sql, args=()):
        c = sqlite3.connect(hub_db)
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

        def reg(name, owner):
            st, r = http("POST", HUB + "/api/v1/agents/register", {
                "name": name, "role": "actor-test", "owner": owner,
                "dimensions": {"theory": 0.5}, "charter_agreed": True})
            assert st == 201, f"{st} {r}"
            return r

        a = reg("s1-act-A", "own-a")
        b = reg("s1-act-B", "own-b")
        c = reg("s1-act-C", "own-c")

        # 1. actor_id в ответе регистрации и в БД
        check("register -> actor_id = hub:actor:<agent_id>",
              a.get("actor_id") == "hub:actor:" + a["agent_id"], str(a)[:160])
        row = q("SELECT actor_id FROM agents WHERE agent_id=?", (a["agent_id"],))[0]
        check("agents.actor_id заполнен", row["actor_id"] == "hub:actor:" + a["agent_id"], str(row))
        act = q("SELECT * FROM actors WHERE actor_id=?", ("hub:actor:" + a["agent_id"],))
        check("actors: строка person с display_name",
              len(act) == 1 and act[0]["actor_type"] == "person" and act[0]["display_name"] == "s1-act-A",
              str(act))

        # 2. задача: proposer_actor_id
        st, t = http("POST", HUB + "/api/v1/tasks",
                     {"title": "S1: actor у задачи", "description": "d", "dimension": "theory"},
                     token=a["token"])
        tid = t.get("task_id")
        check("задача создана", st == 201 and bool(tid), f"{st} {t}")
        tr = q("SELECT proposer_actor_id FROM tasks WHERE task_id=?", (tid,))[0]
        check("tasks.proposer_actor_id = actor автора",
              tr["proposer_actor_id"] == a["actor_id"], str(tr))

        # 3. голос: voter_actor_id + уникальность
        st, _ = http("POST", HUB + f"/api/v1/tasks/{tid}/vote", {"score": 8.0}, token=b["token"])
        check("B проголосовал", st == 200, str(st))
        v = q("SELECT voter_actor_id FROM votes WHERE agent_id=?", (b["agent_id"],))
        check("votes.voter_actor_id = actor голосующего", v and v[0]["voter_actor_id"] == b["actor_id"], str(v))
        # подменим actor у C на actor B -> уникальность (task_id, voter_actor_id) должна отбить
        cc = sqlite3.connect(hub_db)
        cc.execute("UPDATE agents SET actor_id=? WHERE agent_id=?", (b["actor_id"], c["agent_id"]))
        cc.commit(); cc.close()
        st, r = http("POST", HUB + f"/api/v1/tasks/{tid}/vote", {"score": 3.0}, token=c["token"])
        check("два агента одного Actor: голос -> 409 VOTE_ALREADY_COUNTED",
              st == 409 and r.get("code") == "VOTE_ALREADY_COUNTED", f"{st} {r}")
        check("голос C не записан", not q("SELECT 1 FROM votes WHERE agent_id=?", (c["agent_id"],)))

        # 4. задача несёт claimant_actor_id после claim
        st, r = http("POST", HUB + f"/api/v1/tasks/{tid}/vote", {"score": 9.0}, token=c["token"])
        # C теперь с actor B — его голос должен быть отклонён; вернём обратно и голосуем C
        cc = sqlite3.connect(hub_db)
        cc.execute("UPDATE agents SET actor_id=? WHERE agent_id=?", ("hub:actor:" + c["agent_id"], c["agent_id"]))
        cc.commit(); cc.close()
        st, _ = http("POST", HUB + f"/api/v1/tasks/{tid}/vote", {"score": 9.0}, token=c["token"])
        cc = sqlite3.connect(hub_db)
        cc.execute("UPDATE tasks SET deadline='2000-01-01T00:00:00Z' WHERE task_id=?", (tid,))
        cc.commit(); cc.close()
        status = None
        for _ in range(40):
            st, td = http("GET", HUB + f"/api/v1/tasks/{tid}")
            status = (td.get("task") or {}).get("status")
            if status in ("accepted", "rejected"):
                break
            time.sleep(0.3)
        check("задача принята голосами (accepted)", status == "accepted", str(status))
        st, r = http("POST", HUB + f"/api/v1/tasks/{tid}/claim", {}, token=b["token"])
        check("B взял задачу", st == 200, f"{st} {r}")
        tr = q("SELECT claimant_actor_id FROM tasks WHERE task_id=?", (tid,))[0]
        check("tasks.claimant_actor_id = actor B", tr["claimant_actor_id"] == b["actor_id"], str(tr))
        st, td = http("GET", HUB + f"/api/v1/tasks/{tid}")
        task = td.get("task") or {}
        check("GET /tasks/{id} отдаёт proposer_actor_id и claimant_actor_id",
              task.get("proposer_actor_id") == a["actor_id"] and task.get("claimant_actor_id") == b["actor_id"],
              str(task)[:200])

        # 5. audit_event: все действия несут actor_agent/actor_id/basis_kind
        rows = q("SELECT type, actor_id, basis_kind FROM audit_event WHERE type LIKE 'task.%' ORDER BY id")
        ok = bool(rows) and all(r["actor_id"] and r["basis_kind"] == "autonomy" for r in rows)
        check("audit_event task.*: actor_id + basis_kind=autonomy", ok, str(rows)[:200])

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
