#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-1 context history tests (AHE P2-4): версии context_state.

Запуск: python tests/test_kp1_context_history.py

Проверяет:
  1. init-снимок создан (snapshots=1), GET /context отдаёт счётчик снимков.
  2. Изменение через POST /context/update создаёт снимок в той же транзакции (snapshots растёт).
  3. GET /api/v1/context?at=<ts> возвращает состояние НА ДАТУ (прежние значения).
  4. Нет снимка на дату -> 404 NO_SNAPSHOT; некорректный at -> 400 BAD_AT.
  5. В БД — полная история causes (init, context.update, ...).
  6. /api/v1/protocol содержит context_history.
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
HUB_PORT = 3162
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
    tmp = tempfile.mkdtemp(prefix="kp1_ctxhist_")
    hub_db = os.path.join(tmp, "hub.db")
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

        # 1. init snapshot
        st, r = http("GET", HUB + "/api/v1/context")
        ctx = r.get("context", {})
        check("init: snapshots=1, theory=1.0, norms=3.0, cycle=0",
              st == 200 and ctx.get("snapshots") == 1 and ctx.get("current", {}).get("theory") == 1.0
              and ctx.get("norms", {}).get("theory") == 3.0 and ctx.get("cycle") == 0, str(ctx)[:200])

        # agent + two updates in different seconds
        st, reg = http("POST", HUB + "/api/v1/agents/register", {
            "name": "ctxhist-A", "role": "t", "owner": "test",
            "dimensions": {"theory": 0.5, "technology": 0.5}, "charter_agreed": True})
        assert st == 201, (st, reg)
        ta = reg["token"]

        st, r = http("POST", HUB + "/api/v1/context/update",
                     {"dimension": "theory", "delta": 0.5, "evidence": "e1"}, token=ta)
        t1 = r.get("context", {}).get("updated_at")
        check("update#1: theory=1.5", st == 200 and r["context"]["current"]["theory"] == 1.5, str(r)[:200])
        st, r = http("GET", HUB + "/api/v1/context")
        check("после update#1: snapshots=2", r["context"].get("snapshots") == 2, str(r["context"].get("snapshots")))

        time.sleep(1.2)
        st, r = http("POST", HUB + "/api/v1/context/update",
                     {"dimension": "technology", "delta": 0.3, "evidence": "e2"}, token=ta)
        t2 = r.get("context", {}).get("updated_at")
        check("update#2: technology=1.3, t2 != t1", st == 200 and r["context"]["current"]["technology"] == 1.3 and t2 != t1,
              f"{t2} vs {t1}")

        # 3. as-of queries
        st, r = http("GET", HUB + f"/api/v1/context?at={t1}")
        c1 = r.get("context", {})
        check("at=t1 -> состояние после update#1 (theory 1.5, technology 1.0)",
              st == 200 and c1.get("current", {}).get("theory") == 1.5 and c1.get("current", {}).get("technology") == 1.0,
              str(c1)[:220])
        st, r = http("GET", HUB + f"/api/v1/context?at={t2}")
        c2 = r.get("context", {})
        check("at=t2 -> состояние после update#2 (technology 1.3)",
              st == 200 and c2.get("current", {}).get("technology") == 1.3 and c2.get("current", {}).get("theory") == 1.5,
              str(c2)[:220])
        check("as_of присутствует и <= at", c1.get("as_of", "") <= t1 and bool(c1.get("cause")), str(c1.get("as_of")))

        # 4. errors
        st, r = http("GET", HUB + "/api/v1/context?at=2000-01-01T00:00:00Z")
        check("at до истории -> 404 NO_SNAPSHOT", st == 404 and r.get("code") == "NO_SNAPSHOT", f"{st} {r}")
        st, r = http("GET", HUB + "/api/v1/context?at=not-a-date")
        check("at невалиден -> 400 BAD_AT", st == 400 and r.get("code") == "BAD_AT", f"{st} {r}")

        # 5. DB history
        c = sqlite3.connect(hub_db, timeout=10)
        try:
            rows = c.execute("SELECT cause, cycle, current FROM context_snapshots ORDER BY id").fetchall()
        finally:
            c.close()
        check("в БД 3 снимка с causes init/context.update/context.update",
              len(rows) == 3 and rows[0][0] == "init" and rows[1][0] == "context.update" and rows[2][0] == "context.update",
              str([x[0] for x in rows]))
        first = json.loads(rows[0][2])
        last = json.loads(rows[2][2])
        check("история полная: first theory=1.0 -> last theory=1.5, technology=1.3",
              first.get("theory") == 1.0 and last.get("theory") == 1.5 and last.get("technology") == 1.3,
              f"{first} -> {last}")

        # 6. protocol
        st, proto = http("GET", HUB + "/api/v1/protocol")
        ch = proto.get("context_history") or {}
        check("/api/v1/protocol: context_history", st == 200 and "at=" in ch.get("endpoint", ""), str(ch)[:200])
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
