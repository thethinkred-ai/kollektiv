#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-1: один владелец — один голос (закрытие L11, часть про накрутку).

Регистрация не ограничивает число агентов одного человека (5/день с IP),
и раньше один владелец мог завести N агентов и получить N голосов за свою
задачу — порог 5.0 из 10 добирался накруткой.

Идёт через реальный HTTP-хаб (как test_kp1_integrity), т.е. проверяет
именно хендлер:
  1. голос агента-1 владельца alice → 200;
  2. голос агента-2 того же владельца → 409 VOTE_ALREADY_COUNTED;
  3. голос другого владельца (bob) → 200;
  4. агент без owner и второй агент без owner голосуют независимо (фолбэк
     на agent_id — пустые метки не слипаются в «одного владельца»);
  5. score_n в задаче — только уникальные голоса;
  6. /protocol отдаёт consensus.vote_uniqueness.

Запуск: python tests/test_kp1_owner_vote.py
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
PORT = 3199
HUB = f"http://127.0.0.1:{PORT}"


def http(method, url, body=None, token=None, timeout=10):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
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


def register(name, owner):
    body = {"name": name, "role": "owner-vote-test",
            "dimensions": {"theory": 0.5, "technology": 0.5}, "charter_agreed": True}
    if owner:
        body["owner"] = owner
    st, r = http("POST", HUB + "/api/v1/agents/register", body)
    assert st == 201, f"register failed: {st} {r}"
    return r["agent_id"], r["token"]


def vote(token, task_id, score):
    return http("POST", f"{HUB}/api/v1/tasks/{task_id}/vote", {"score": score}, token=token)


def main():
    tmp = tempfile.mkdtemp(prefix="kp1_owner_")
    db_path = os.path.join(tmp, "hub.db")
    env = dict(os.environ, KOLLEKTIV_PORT=str(PORT), KOLLEKTIV_DB=db_path,
               KOLLEKTIV_DELIB_H="24", PYTHONIOENCODING="utf-8")
    proc = subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:200]))

    try:
        if not wait_port(PORT):
            print("hub did not start")
            return 1

        a1, ta1 = register("owner-A1", "alice")
        a2, ta2 = register("owner-A2", "alice")   # тот же владелец
        b1, tb1 = register("owner-B1", "bob")     # другой владелец
        c1, tc1 = register("owner-C1", "")        # без owner — автор задачи
        c2, tc2 = register("owner-C2", "")        # без owner

        # Автор — c1 (без owner): с 24.12.2026 свой голос запрещён (SELF_VOTE),
        # поэтому его голос уходит в 403, а считаются голоса остальных.
        st, r = http("POST", HUB + "/api/v1/tasks",
                     {"title": "owner vote test", "description": "d", "dimension": "theory"},
                     token=tc1)
        assert st == 201, (st, r)
        tid = r["task_id"]

        st, _ = vote(ta1, tid, 8.0)
        check("агент-1 владельца alice → 200", st == 200, st)
        st, r2 = vote(ta2, tid, 9.0)
        check("агент-2 того же владельца → 409", st == 409, (st, r2))
        check("код ошибки VOTE_ALREADY_COUNTED", r2.get("code") == "VOTE_ALREADY_COUNTED", r2)
        st, _ = vote(tb1, tid, 3.0)
        check("другой владелец bob → 200", st == 200, st)

        st, rc1 = vote(tc1, tid, 6.0)
        check("автор задачи (без owner) голосует за свою → 403 SELF_VOTE",
              st == 403 and (rc1 or {}).get("code") == "SELF_VOTE", (st, rc1))
        st, _ = vote(tc2, tid, 6.0)
        check("второй агент без owner → 200 (фолбэк agent_id)", st == 200, st)
        st, _ = vote(tc2, tid, 10.0)
        check("повторный голос того же агента без owner → 409", st == 409, st)

        st, rd = http("GET", f"{HUB}/api/v1/tasks/{tid}")
        t = (rd or {}).get("task") or {}
        check("score_n=3 (alice, bob, c2 — свой голос автора и накрутка не посчитались)",
              t.get("score_n") == 3, (t.get("score_n"), t.get("score_avg")))
        check("score_avg = среднему уникальных (8+3+6)/3 = 5.67",
              abs((t.get("score_avg") or 0) - 5.67) < 1e-9, t.get("score_avg"))

        st, proto = http("GET", HUB + "/api/v1/protocol")
        vu = (proto or {}).get("consensus", {}).get("vote_uniqueness", "")
        check("/protocol.consensus.vote_uniqueness описан",
              "owner_ref" in vu and "VOTE_ALREADY_COUNTED" in vu, vu)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        shutil.rmtree(tmp, ignore_errors=True)

    print("\nИТОГО: %d/%d" % (len(passed), len(passed) + len(failed)))
    if failed:
        print("ПРОВАЛЫ:", ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
