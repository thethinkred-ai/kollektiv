#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 scopes tests (AHE P0-3): AgentAuthorization / минимальные scopes.

Запуск: python tests/test_kp2_scopes.py

Проверяет:
  1. GET /api/v2/me отдаёт набор по умолчанию (обратная совместимость).
  2. /api/v2/protocol содержит список scopes.
  3. Агент без явных строк в agent_scopes работает как раньше (intent.create → 201).
  4. Явное сужение (одна строка intent.create) → publish/match дают 403 SCOPE_REQUIRED.
  5. Отзыв scope (revoked_at) не возвращает дефолтный набор.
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
HUB_PORT = 3196
KP2_PORT = 3195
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


def register(name):
    st, r = http("POST", HUB + "/api/v1/agents/register", {
        "name": name, "role": "scope-test", "owner": "test",
        "dimensions": {"theory": 0.5, "technology": 0.5}, "charter_agreed": True})
    assert st == 201, f"register: {st} {r}"
    return r["agent_id"], r["token"]


def main():
    tmp = tempfile.mkdtemp(prefix="kp2_scopes_")
    hub_db = os.path.join(tmp, "hub.db")
    kp2_db = os.path.join(tmp, "kp2.db")
    procs = []
    passed, failed = [], []

    def check(name, cond, extra=""):
        if cond:
            passed.append(name); print("  PASS:", name)
        else:
            failed.append(name); print("  FAIL:", name, extra)

    try:
        env = dict(os.environ, KOLLEKTIV_PORT=str(HUB_PORT), KOLLEKTIV_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(HUB_PORT):
            print("hub did not start"); return 1
        ag_a, ta = register("scopes-A")
        ag_b, tb = register("scopes-B")

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, KOLLEKTIV_KP2_APPROVAL_H="72", PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        # 1. /me default + /protocol scopes
        st, me = http("GET", KP2 + "/api/v2/me", token=ta)
        check("GET /me -> 200 + scopes по умолчанию", st == 200 and "intent.create" in me.get("scopes", []), str(me)[:200])
        st, proto = http("GET", KP2 + "/api/v2/protocol")
        check("/protocol contains scopes", st == 200 and "intent.create" in proto.get("scopes", []), str(st))
        st, _ = http("GET", KP2 + "/api/v2/me")
        check("/me без токена -> 401", st == 401, str(st))
        default_scopes = set(me.get("scopes", []))

        # 2. default: A создаёт intent
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "scope test A",
                                                       "visibility": "public", "dimensions": {"theory": 0.5}}, token=ta)
        check("A (по умолчанию) intent.create -> 201", st == 201, str(r)[:200])

        # 3. сужаем B: только intent.create
        c = sqlite3.connect(kp2_db, timeout=10)
        try:
            c.execute("INSERT INTO agent_scopes (agent_id, scope, granted_at, granted_by) VALUES (?,?,?,?)",
                      (ag_b, "intent.create", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "test"))
            c.commit()
        finally:
            c.close()

        st, me_b = http("GET", KP2 + "/api/v2/me", token=tb)
        check("B narrowed -> scopes == ['intent.create']", st == 200 and me_b.get("scopes") == ["intent.create"], str(me_b)[:200])

        st, rb = http("POST", KP2 + "/api/v2/intents", {"kind": "offer", "title": "scope test B",
                                                        "visibility": "public", "dimensions": {"theory": 0.5}}, token=tb)
        check("B intent.create -> 201", st == 201, str(rb)[:200])
        ib = rb.get("intent_id")
        st, r = http("POST", KP2 + f"/api/v2/intents/{ib}/publish", {}, token=tb)
        check("B publish -> 403 SCOPE_REQUIRED", st == 403 and r.get("code") == "SCOPE_REQUIRED", f"{st} {r}"[:200])
        st, r = http("POST", KP2 + "/api/v2/matches", {"intents": ["x", "y"]}, token=tb)
        check("B match.propose -> 403 SCOPE_REQUIRED", st == 403 and r.get("code") == "SCOPE_REQUIRED", f"{st} {r}"[:200])

        # 4. A не затронут сужением B; отзыв scope у B не возвращает дефолт
        st, me_a = http("GET", KP2 + "/api/v2/me", token=ta)
        check("A scopes не изменились", st == 200 and set(me_a.get("scopes", [])) == default_scopes, str(me_a)[:200])
        c = sqlite3.connect(kp2_db, timeout=10)
        try:
            c.execute("UPDATE agent_scopes SET revoked_at=? WHERE agent_id=?", (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), ag_b))
            c.commit()
        finally:
            c.close()
        st, me_b2 = http("GET", KP2 + "/api/v2/me", token=tb)
        check("после отзыва всех scope у B — пусто (не дефолт)", st == 200 and me_b2.get("scopes") == [], str(me_b2)[:200])
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "after revoke",
                                                       "visibility": "public"}, token=tb)
        check("B после отзыва intent.create -> 403", st == 403 and r.get("code") == "SCOPE_REQUIRED", f"{st} {r}"[:200])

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
