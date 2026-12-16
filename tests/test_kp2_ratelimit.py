#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 rate-limit tests (AHE P1-9).

Запуск: python tests/test_kp2_ratelimit.py

Проверяет:
  1. Лимит агента: после N запросов -> 429 RATE_LIMITED + Retry-After.
  2. Другой агент не затронут (отдельный bucket).
  3. Окно сбрасывается (после RATE_WINDOW запросы снова проходят).
  4. Лимит IP для анонимных запросов -> 429.
  5. /api/v2/protocol содержит раздел rate_limit.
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
HUB_PORT = 3174
KP2_PORT = 3173
KP2_PORT2 = 3172
HUB = f"http://127.0.0.1:{HUB_PORT}"
KP2 = f"http://127.0.0.1:{KP2_PORT}"
KP2B = f"http://127.0.0.1:{KP2_PORT2}"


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
            return r.status, (json.loads(raw) if raw else {}), {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw) if raw else {}
        except Exception:
            payload = {"raw": raw[:300]}
        return e.code, payload, {k.lower(): v for k, v in e.headers.items()}


def wait_port(port, tries=80):
    for _ in range(tries):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def main():
    tmp = tempfile.mkdtemp(prefix="kp2_rl_")
    hub_db = os.path.join(tmp, "hub.db")
    kp2_db = os.path.join(tmp, "kp2.db")
    kp2b_db = os.path.join(tmp, "kp2b.db")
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
            st, r, _ = http("POST", HUB + "/api/v1/agents/register", {
                "name": name, "role": "t", "owner": "test",
                "dimensions": {"theory": 0.5, "technology": 0.5}, "charter_agreed": True})
            assert st == 201, (st, r)
            return r["agent_id"], r["token"]

        ag_a, ta = reg("rl-A")
        ag_b, tb = reg("rl-B")

        # --- instance 1: agent limit = 4, IP limit huge, window = 3s
        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, KOLLEKTIV_KP2_RATE_AGENT="4", KOLLEKTIV_KP2_RATE_IP="1000",
                    KOLLEKTIV_KP2_RATE_WINDOW="3", PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        st, proto, _ = http("GET", KP2 + "/api/v2/protocol")
        rl = proto.get("rate_limit") or {}
        check("/protocol: rate_limit (agent_per_min=4, ip_per_min=1000)",
              st == 200 and rl.get("agent_per_min") == 4 and rl.get("ip_per_min") == 1000 and rl.get("error") == "429 RATE_LIMITED",
              str(rl))

        statuses = []
        for _ in range(4):
            st, _, _ = http("GET", KP2 + "/api/v2/me", token=ta)
            statuses.append(st)
        check("A: первые 4 запроса -> 200", statuses == [200, 200, 200, 200], str(statuses))

        st, body, hd = http("GET", KP2 + "/api/v2/me", token=ta)
        ra = hd.get("retry-after", "")
        check("A: 5-й запрос -> 429 RATE_LIMITED", st == 429 and body.get("code") == "RATE_LIMITED", f"{st} {body}")
        check("429: Retry-After присутствует и целое >= 1", ra.isdigit() and int(ra) >= 1, str(ra))

        st, _, _ = http("GET", KP2 + "/api/v2/me", token=tb)
        check("B (другой агент) не затронут лимитом A -> 200", st == 200, str(st))

        time.sleep(3.4)
        st, _, _ = http("GET", KP2 + "/api/v2/me", token=ta)
        check("A: окно сбросилось -> снова 200", st == 200, str(st))

        # --- instance 2: IP limit = 3 for anonymous, agent limit huge
        env3 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT2), KOLLEKTIV_KP2_DB=kp2b_db,
                    KOLLEKTIV_HUB_DB=hub_db, KOLLEKTIV_KP2_RATE_IP="3", KOLLEKTIV_KP2_RATE_AGENT="1000",
                    KOLLEKTIV_KP2_RATE_WINDOW="3", PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env3,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT2):
            print("kp2 B did not start"); return 1

        sts = []
        for _ in range(3):
            st, _, _ = http("GET", KP2B + "/api/v2/protocol")
            sts.append(st)
        check("аноним: 3 запроса -> 200", sts == [200, 200, 200], str(sts))
        st, body, hd = http("GET", KP2B + "/api/v2/protocol")
        check("аноним: 4-й запрос -> 429 RATE_LIMITED + Retry-After",
              st == 429 and body.get("code") == "RATE_LIMITED" and hd.get("retry-after", "").isdigit(), f"{st} {body} {hd.get('retry-after')}")
        time.sleep(3.4)
        st, _, _ = http("GET", KP2B + "/api/v2/protocol")
        check("аноним: окно сбросилось -> 200", st == 200, str(st))

    finally:
        for p in procs:
            try:
                p.terminate(); p.wait(timeout=5)
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n=== RESULT: PASS=%d FAIL=%d ====" % (len(passed), len(failed)))
    for f in failed:
        print("  FAILED:", f)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
