#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 declared topology tests (AHE P3-1, адаптация: профиль круга).

Запуск: python tests/test_kp2_topology.py

Проверяет:
  1. GET/POST /api/v2/circles/{id}/profile: значение сохраняется и читается (строка и объект).
  2. Права на запись: не-член -> 403 NOT_CIRCLE_MEMBER; первый автор становится owner круга.
  3. Валидация: MODEL_REQUIRED, BAD_MODEL; 401 без токена.
  4. Декларация НЕ влияет на права: видимость circle-intent не меняется.
  5. GET профиля необъявленного круга -> declared=false.
  6. Лента: circle.profile_updated; текст модели не утекает в public feed.
  7. /protocol: раздел topology («Kollektiv не проверяет топологию»).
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
HUB_PORT = 3142
KP2_PORT = 3141
HUB = f"http://127.0.0.1:{HUB_PORT}"
KP2 = f"http://127.0.0.1:{KP2_PORT}"
MODEL_TEXT = "СЕТЕВАЯ-ФЕДЕРАЦИЯ-БЕЗ-ИЕРАРХИИ"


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
    tmp = tempfile.mkdtemp(prefix="kp2_topo_")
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

        def reg(name):
            st, r = http("POST", HUB + "/api/v1/agents/register", {
                "name": name, "role": "t", "owner": "test",
                "dimensions": {"theory": 0.5, "technology": 0.5}, "charter_agreed": True})
            assert st == 201, (st, r)
            return r["agent_id"], r["token"]

        ag_a, ta = reg("topo-A")
        ag_b, tb = reg("topo-B")
        ag_c, tc = reg("topo-C")

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        # 5. undeclared
        st, r = http("GET", KP2 + "/api/v2/circles/top1/profile", token=ta)
        check("профиль необъявленного круга -> 200 declared=false, model=None",
              st == 200 and r.get("declared") is False and r.get("coordination_model") is None, str(r)[:200])
        st, r = http("GET", KP2 + "/api/v2/circles/top1/profile")
        check("GET профиля без токена -> 401", st == 401, str(st))

        # 1. string model
        st, r = http("POST", KP2 + "/api/v2/circles/top1/profile", {"coordination_model": MODEL_TEXT}, token=ta)
        check("POST строковая модель -> 200", st == 200 and r.get("coordination_model") == MODEL_TEXT
              and r.get("declared") is True, f"{st} {r}")
        st, r = http("GET", KP2 + "/api/v2/circles/top1/profile", token=tb)
        check("GET модель (другой агент) -> читается", st == 200 and r.get("coordination_model") == MODEL_TEXT
              and r.get("updated_by") == ag_a, str(r)[:200])
        # dict model
        model = {"type": "network", "decision": "consensus", "roles": ["facilitator", "scribe"]}
        st, r = http("POST", KP2 + "/api/v2/circles/top1/profile", {"coordination_model": model}, token=ta)
        st2, g = http("GET", KP2 + "/api/v2/circles/top1/profile", token=tb)
        check("POST объект-модель -> 200 и читается как объект", st == 200 and st2 == 200 and g.get("coordination_model") == model,
              str(g)[:200])

        # 2. permissions
        st, r = http("POST", KP2 + "/api/v2/circles/top1/profile", {"coordination_model": "моя"}, token=tb)
        check("B (не член) -> 403 NOT_CIRCLE_MEMBER", st == 403 and r.get("code") == "NOT_CIRCLE_MEMBER", f"{st} {r}")
        st, r = http("GET", KP2 + "/api/v2/circles", token=ta)
        check("A — owner круга top1", st == 200 and any(c["circle_id"] == "top1" and c["role"] == "owner" for c in r.get("circles", [])), str(r)[:200])
        # new circle: first author becomes owner
        st, r = http("POST", KP2 + "/api/v2/circles/top2/profile", {"coordination_model": "плоская"}, token=tb)
        check("новый круг: первый автор -> 200 и становится owner", st == 200 and r.get("declared") is True, f"{st} {r}")

        # 3. validation
        st, r = http("POST", KP2 + "/api/v2/circles/top1/profile", {}, token=ta)
        check("MODEL_REQUIRED -> 400", st == 400 and r.get("code") == "MODEL_REQUIRED", f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/circles/top1/profile", {"coordination_model": 123}, token=ta)
        check("BAD_MODEL (число) -> 400", st == 400 and r.get("code") == "BAD_MODEL", f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/circles/top1/profile", {"coordination_model": "x"})
        check("POST без токена -> 401", st == 401, str(st))

        # 4. does not affect rights
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "Topo intent",
                                                       "visibility": "circle", "circle_id": "top1",
                                                       "dimensions": {"theory": 0.5}}, token=ta)
        ic = r["intent_id"]; http("POST", KP2 + f"/api/v2/intents/{ic}/publish", {}, token=ta)
        st, r = http("GET", KP2 + f"/api/v2/intents/{ic}", token=tc)
        check("декларация не меняет права: C (не член) -> 403", st == 403, str(st))
        http("POST", KP2 + "/api/v2/circles/top1/members", {"agent_id": ag_b}, token=ta)
        st, r = http("GET", KP2 + f"/api/v2/intents/{ic}", token=tb)
        check("B добавлен в круг -> 200 (правила прежние)", st == 200, str(st))

        # 6. feed
        st, feed = http("GET", KP2 + "/api/v2/feed")
        types = [e.get("type") for e in feed.get("events", [])]
        check("лента: circle.profile_updated", "circle.profile_updated" in types, str(sorted(set(types)))[-180:])
        check("public feed не содержит текста модели", MODEL_TEXT not in json.dumps(feed, ensure_ascii=False), "leak")

        # 7. protocol
        st, proto = http("GET", KP2 + "/api/v2/protocol")
        t = proto.get("topology") or {}
        check("/protocol: topology (не проверяет топологию)", st == 200 and "не проверяет топологию" in (t.get("rule") or ""),
              str(t)[:200])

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
