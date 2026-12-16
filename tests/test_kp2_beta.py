#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 beta-доступ («beta для своих») tests.

Запуск: python tests/test_kp2_beta.py

Проверяет allowlist KOLLEKTIV_KP2_BETA_ALLOW:
  1. Агент из списка работает: GET /api/v2/me -> 200, POST /api/v2/intents -> 201.
  2. Агент не из списка -> 403 BETA_RESTRICTED (GET и POST), без токена -> тоже 403.
  3. Публичные: /api/v2/healthz и /api/v2/protocol -> 200 без токена.
  4. Админ по X-Admin-Key проходит гейт (GET /api/v2/admin/improvements -> 200).
  5. /api/v2/protocol.beta: stage=beta, active=true, allow_count=1.
  6. Без KOLLEKTIV_KP2_BETA_ALLOW гейт выключен (обычный режим): любой агент -> 200.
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
HUB_PORT = 3130
KP2_PORT = 3129
KP2B_PORT = 3128
HUB = f"http://127.0.0.1:{HUB_PORT}"
KP2 = f"http://127.0.0.1:{KP2_PORT}"
KP2B = f"http://127.0.0.1:{KP2B_PORT}"
ADMIN_KEY = "beta-admin-key"


def http(method, url, body=None, token=None, headers=None, timeout=10):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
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
    tmp = tempfile.mkdtemp(prefix="kp2_beta_")
    hub_db = os.path.join(tmp, "hub.db")
    kp2_db = os.path.join(tmp, "kp2.db")
    kp2b_db = os.path.join(tmp, "kp2_open.db")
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

        def reg(name):
            st, r = http("POST", HUB + "/api/v1/agents/register", {
                "name": name, "role": "t", "owner": "test",
                "dimensions": {"theory": 0.5}, "charter_agreed": True})
            assert st == 201, (st, r)
            return r["agent_id"], r["token"]

        ag_a, ta = reg("beta-A")   # в allowlist
        ag_b, tb = reg("beta-B")   # вне allowlist

        env_k = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                     KOLLEKTIV_HUB_DB=hub_db, KOLLEKTIV_KP2_ADMIN_KEY=ADMIN_KEY,
                     KOLLEKTIV_KP2_BETA_ALLOW=ag_a, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env_k,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        # 1. участник allowlist
        st, r = http("GET", KP2 + "/api/v2/me", token=ta)
        check("A (в списке): GET /me -> 200", st == 200 and r.get("agent_id") == ag_a, f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "Beta intent",
                                                       "visibility": "public", "dimensions": {"theory": 0.5}}, token=ta)
        check("A (в списке): POST /intents -> 201", st == 201 and r.get("intent_id"), f"{st} {r}")

        # 2. не из списка
        st, r = http("GET", KP2 + "/api/v2/me", token=tb)
        check("B (вне списка): GET /me -> 403 BETA_RESTRICTED", st == 403 and r.get("code") == "BETA_RESTRICTED", f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "Nope",
                                                       "visibility": "public", "dimensions": {"theory": 0.5}}, token=tb)
        check("B (вне списка): POST /intents -> 403 BETA_RESTRICTED", st == 403 and r.get("code") == "BETA_RESTRICTED", f"{st} {r}")
        st, r = http("GET", KP2 + "/api/v2/me")
        check("без токена: /me -> 403 BETA_RESTRICTED", st == 403 and r.get("code") == "BETA_RESTRICTED", f"{st} {r}")

        # 3. публичные
        st, r = http("GET", KP2 + "/api/v2/healthz")
        check("публичный /healthz -> 200 без токена", st == 200 and r.get("status") == "ok", f"{st} {r}")
        st, proto = http("GET", KP2 + "/api/v2/protocol", token=tb)
        check("публичный /protocol -> 200 (даже для B)", st == 200 and isinstance(proto, dict), f"{st}")

        # 5. protocol.beta
        b = proto.get("beta") or {}
        check("/protocol.beta: stage=beta, active=true, allow_count=1",
              b.get("stage") == "beta" and b.get("active") is True and b.get("allow_count") == 1, str(b)[:200])

        # 4. админ проходит
        st, r = http("GET", KP2 + "/api/v2/admin/improvements", headers={"X-Admin-Key": ADMIN_KEY})
        check("админ (X-Admin-Key) проходит гейт: /admin/improvements -> 200", st == 200, f"{st} {str(r)[:120]}")

        # 6. без allowlist гейт выключен
        env_open = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2B_PORT), KOLLEKTIV_KP2_DB=kp2b_db,
                        KOLLEKTIV_HUB_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env_open,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2B_PORT):
            print("kp2(open) did not start"); return 1
        st, r = http("GET", KP2B + "/api/v2/me", token=tb)
        check("без allowlist: B -> 200 (гейт выключен)", st == 200 and r.get("agent_id") == ag_b, f"{st} {r}")
        st, proto2 = http("GET", KP2B + "/api/v2/protocol")
        check("без allowlist: /protocol.beta.active=false", (proto2.get("beta") or {}).get("active") is False, str(proto2.get("beta"))[:120])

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
