#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 healthz/metrics tests (AHE P1-2).

Запуск: python tests/test_kp2_metrics.py

Проверяет:
  1. GET /api/v2/healthz -> 200 {status: ok, db: ok}.
  2. GET /api/v2/metrics -> requests_total/errors_total/by_status/by_route/errors_by_code,
     actions_total, approvals, counts, uptime_s.
  3. Счётчики растут после запросов (201 intent, 401 ошибка).
  4. GET /healthz у KP-1 -> 200.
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
HUB_PORT = 3188
KP2_PORT = 3187
HUB = f"http://127.0.0.1:{HUB_PORT}"
KP2 = f"http://127.0.0.1:{KP2_PORT}"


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
    tmp = tempfile.mkdtemp(prefix="kp2_metrics_")
    hub_db = os.path.join(tmp, "hub.db")
    kp2_db = os.path.join(tmp, "kp2.db")
    procs = []
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:260]))

    try:
        env = dict(os.environ, KOLLEKTIV_PORT=str(HUB_PORT), KOLLEKTIV_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(HUB_PORT):
            print("hub did not start"); return 1

        st, h = http("GET", HUB + "/healthz")
        check("KP-1 /healthz -> 200 ok", st == 200 and h.get("status") == "ok", f"{st} {h}")

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, KOLLEKTIV_KP2_APPROVAL_H="72", PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        st, hz = http("GET", KP2 + "/api/v2/healthz")
        check("KP-2 /healthz -> 200 ok", st == 200 and hz.get("status") == "ok" and hz.get("db") == "ok", f"{st} {hz}")

        st, m0 = http("GET", KP2 + "/api/v2/metrics")
        need = {"requests_total", "errors_total", "by_status", "by_route", "errors_by_code",
                "actions_total", "approvals", "counts", "uptime_s", "version"}
        check("KP-2 /metrics: базовые поля", st == 200 and need.issubset(set(m0.keys())), str(sorted(m0.keys()))[:260])
        r0 = m0.get("requests_total", 0)

        # register agent & create intent
        st, ra = http("POST", HUB + "/api/v1/agents/register", {
            "name": "metrics-A", "role": "test", "owner": "test",
            "dimensions": {"theory": 0.5, "technology": 0.5}, "charter_agreed": True})
        assert st == 201, (st, ra)
        ta = ra["token"]
        st, _ = http("POST", KP2 + "/api/v2/intents",
                     {"kind": "proposal", "title": "Metrics intent", "visibility": "public",
                      "dimensions": {"theory": 0.5}}, token=ta)
        check("intent создан (201)", st == 201, str(st))

        # 401 error
        st, _ = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "x"}, token="bad-token-zzz")
        check("ошибка 401 получена", st == 401, str(st))

        st, m1 = http("GET", KP2 + "/api/v2/metrics")
        check("requests_total вырос", st == 200 and m1.get("requests_total", 0) > r0, f"{r0} -> {m1.get('requests_total')}")
        check("errors_total/by_status/errors_by_code учитывают 401",
              m1.get("errors_total", 0) >= 1 and m1.get("by_status", {}).get("401", 0) >= 1
              and m1.get("errors_by_code", {}).get("AUTH_REQUIRED", 0) >= 1, str(m1.get("errors_by_code")))
        check("by_route учитывает POST /api/v2/intents", m1.get("by_route", {}).get("POST /api/v2/intents", 0) >= 1,
              str(list(m1.get("by_route", {}).items())[:5]))
        check("actions_total содержит intent.created", m1.get("actions_total", {}).get("intent.created", 0) >= 1,
              str(m1.get("actions_total")))
        check("counts.intents == 1", m1.get("counts", {}).get("intents") == 1, str(m1.get("counts")))
        check("approvals.pending == 0 и avg_wait_ms is None",
              m1.get("approvals", {}).get("pending") == 0 and m1.get("approvals", {}).get("avg_wait_ms") is None,
              str(m1.get("approvals")))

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
