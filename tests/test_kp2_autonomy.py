#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2: уровень автономии агента из KP-1 (agents.autonomy).

KP-1 блокирует L0/L1 в своих ручках; KP-2 должен уважать тот же уровень:
  * L0 (только чтение) и L1 (чтение + голос) в KP-2 ничего не пишут -> 403 AUTONOMY_LIMIT;
  * L2 (по умолчанию) работает как раньше: intent.create -> 201;
  * GET /api/v2/me отдаёт autonomy.

Запуск: python tests/test_kp2_autonomy.py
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
HUB_PORT = 3212
KP2_PORT = 3211
HUB = "http://127.0.0.1:%d" % HUB_PORT
KP2 = "http://127.0.0.1:%d" % KP2_PORT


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


def register(name, autonomy=None):
    body = {"name": name, "role": "autonomy-test", "owner": "test",
            "dimensions": {"theory": 0.5, "technology": 0.5}, "charter_agreed": True}
    if autonomy is not None:
        body["autonomy"] = autonomy
    st, r = http("POST", HUB + "/api/v1/agents/register", body)
    assert st == 201, "register: %s %s" % (st, r)
    return r["agent_id"], r["token"]


def main():
    tmp = tempfile.mkdtemp(prefix="kp2_autonomy_")
    hub_db = os.path.join(tmp, "hub.db")
    kp2_db = os.path.join(tmp, "kp2.db")
    procs = []
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:200]))

    try:
        env = dict(os.environ, KOLLEKTIV_PORT=str(HUB_PORT), KOLLEKTIV_DB=hub_db,
                   PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(HUB_PORT):
            print("hub did not start")
            return 1
        ag0, t0 = register("aut-L0", 0)
        ag1, t1 = register("aut-L1", 1)
        ag2, t2 = register("aut-L2")

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, KOLLEKTIV_KP2_APPROVAL_H="72",
                    PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start")
            return 1

        st, me = http("GET", KP2 + "/api/v2/me", token=t2)
        check("GET /me отдаёт autonomy", st == 200 and me.get("autonomy") == 2, str(me)[:200])
        st, me0 = http("GET", KP2 + "/api/v2/me", token=t0)
        check("GET /me у L0: autonomy=0", st == 200 and me0.get("autonomy") == 0, str(me0)[:200])

        # L2 (по умолчанию) — работает как раньше
        st, r2 = http("POST", KP2 + "/api/v2/intents",
                      {"kind": "proposal", "title": "aut L2", "visibility": "public",
                       "dimensions": {"theory": 0.5}}, token=t2)
        check("L2: intent.create -> 201", st == 201 and bool(r2.get("intent_id")), str(r2)[:200])

        # L0/L1 — только чтение
        for label, tok in (("L0", t0), ("L1", t1)):
            st, rr = http("POST", KP2 + "/api/v2/intents",
                          {"kind": "proposal", "title": "aut " + label, "visibility": "public",
                           "dimensions": {"theory": 0.5}}, token=tok)
            check("%s: POST /intents -> 403 AUTONOMY_LIMIT" % label,
                  st == 403 and rr.get("code") == "AUTONOMY_LIMIT", (st, rr))
            st, rr = http("POST", KP2 + "/api/v2/request-access", {"note": "x"}, token=tok)
            check("%s: POST /request-access -> 403 AUTONOMY_LIMIT" % label,
                  st == 403 and rr.get("code") == "AUTONOMY_LIMIT", (st, rr))
            st, _ = http("GET", KP2 + "/api/v2/intents", token=tok)
            check("%s: чтение (GET /intents) -> 200" % label, st == 200, st)
    finally:
        for p in procs:
            try:
                p.terminate()
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)

    print("\nИТОГО: %d/%d" % (len(passed), len(passed) + len(failed)))
    if failed:
        print("ПРОВАЛЫ:", ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
