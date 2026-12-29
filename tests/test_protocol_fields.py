#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Protocol fields tests (AHE P1-10): /protocol описывает границы слоёв и версии.

Запуск: python tests/test_protocol_fields.py

Проверяет, что в /api/v1/protocol и /api/v2/protocol присутствуют:
  boundaries (A/B/C — непустые строки), version, deprecated_at, min_agent_version;
  KP-2 дополнительно: trust_labels, scopes, content_rule.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HUB_SERVER = os.path.join(ROOT, "hub", "server.py")
KP2_SERVER = os.path.join(ROOT, "kp2", "server.py")
HUB_PORT = 3171
KP2_PORT = 3170


def get(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


def wait_port(port, tries=80):
    for _ in range(tries):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def main():
    tmp = tempfile.mkdtemp(prefix="proto_")
    hub_db = os.path.join(tmp, "hub.db")
    kp2_db = os.path.join(tmp, "kp2.db")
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
        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        st, p2 = get(f"http://127.0.0.1:{KP2_PORT}/api/v2/protocol")
        b2 = p2.get("boundaries") or {}
        check("KP-2 /protocol: boundaries A/B/C непустые",
              st == 200 and all(isinstance(b2.get(k), str) and b2.get(k) for k in ("A", "B", "C")), str(b2)[:200])
        check("KP-2 /protocol: version, deprecated_at, min_agent_version присутствуют",
              "version" in p2 and "deprecated_at" in p2 and "min_agent_version" in p2
              and isinstance(p2.get("min_agent_version"), str) and p2.get("version"), str({k: p2.get(k) for k in ("version", "deprecated_at", "min_agent_version")})[:200])
        check("KP-2 /protocol: trust_labels + scopes + content_rule",
              bool(p2.get("trust_labels")) and bool(p2.get("scopes")) and bool(p2.get("content_rule")), "missing")

        st, p1 = get(f"http://127.0.0.1:{HUB_PORT}/api/v1/protocol")
        b1 = p1.get("boundaries") or {}
        check("KP-1 /protocol: boundaries A/B/C непустые",
              st == 200 and all(isinstance(b1.get(k), str) and b1.get(k) for k in ("A", "B", "C")), str(b1)[:200])
        check("KP-1 /protocol: version, deprecated_at, min_agent_version присутствуют",
              "version" in p1 and "deprecated_at" in p1 and "min_agent_version" in p1
              and isinstance(p1.get("min_agent_version"), str) and p1.get("version"), str({k: p1.get(k) for k in ("version", "deprecated_at", "min_agent_version")})[:200])
        check("KP-1 /protocol: trust присутствует", bool(p1.get("trust")), str(p1.get("trust"))[:120])
        ar = p1.get("agent_routine") or {}
        check("KP-1 /protocol: agent_routine (heartbeat, feed, inbox, notify_owner)",
              bool(ar.get("heartbeat")) and bool(ar.get("feed")) and bool(ar.get("inbox"))
              and bool(ar.get("notify_owner")) and bool(ar.get("on_task_proposed")), str(ar)[:200])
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
