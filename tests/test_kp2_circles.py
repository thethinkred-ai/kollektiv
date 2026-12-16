#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 circle visibility tests (AHE P2-2).

Запуск: python tests/test_kp2_circles.py

Проверяет:
  1. visibility=circle: intent видит только член круга; не-член -> 403 VISIBILITY_VIOLATION.
  2. Создание intent с visibility=circle без circle_id -> 400 CIRCLE_REQUIRED; создатель становится owner круга.
  3. Состав круга: POST /api/v2/circles/<id>/members (add/remove), права (не-член -> 403).
  4. Листинг /api/v2/intents?visibility=circle: только свои круги; аноним -> 401.
  5. GET /api/v2/circles: список кругов агента с составом.
  6. Контекст: не-член не получает intent круга (и как subject, и в пакете).
  7. private/public поведение не изменилось.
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
HUB_PORT = 3166
KP2_PORT = 3165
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
    tmp = tempfile.mkdtemp(prefix="kp2_circles_")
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

        ag_a, ta = reg("circ-A")
        ag_b, tb = reg("circ-B")
        ag_c, tc = reg("circ-C")

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        # 2. circle_id required
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "Circle no id",
                                                       "visibility": "circle", "dimensions": {"theory": 0.5}}, token=ta)
        check("circle без circle_id -> 400 CIRCLE_REQUIRED", st == 400 and r.get("code") == "CIRCLE_REQUIRED", f"{st} {r}")

        # создание circle-intent -> A становится owner круга
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "Circle A",
                                                       "text": "ТЕКСТ-КРУГА-А", "visibility": "circle",
                                                       "circle_id": "eng_team", "dimensions": {"theory": 0.5}}, token=ta)
        ia = r.get("intent_id")
        check("A: circle intent создан -> 201", st == 201 and ia, f"{st} {r}")
        st, _ = http("POST", KP2 + f"/api/v2/intents/{ia}/publish", {}, token=ta)
        check("A: publish -> 200", st == 200, str(st))

        st, c = http("GET", KP2 + "/api/v2/circles", token=ta)
        circles = c.get("circles", [])
        check("A: GET /circles -> eng_team с составом [A]", st == 200 and len(circles) == 1
              and circles[0]["circle_id"] == "eng_team" and circles[0]["members"] == [ag_a], str(circles)[:220])

        # 1. не-член не видит
        st, r = http("GET", KP2 + f"/api/v2/intents/{ia}", token=tb)
        check("B (не член): GET intent -> 403 VISIBILITY_VIOLATION", st == 403 and r.get("code") == "VISIBILITY_VIOLATION", f"{st} {r}")
        st, r = http("GET", KP2 + f"/api/v2/intents/{ia}", token=tc)
        check("C (не член): GET intent -> 403", st == 403, str(st))
        st, r = http("GET", KP2 + f"/api/v2/intents/{ia}")
        check("аноним: GET circle intent -> 403", st == 403, str(st))

        # 4. листинг visibility=circle
        st, r = http("GET", KP2 + "/api/v2/intents?visibility=circle")
        check("листинг circle без токена -> 401", st == 401, str(st))
        st, r = http("GET", KP2 + "/api/v2/intents?visibility=circle", token=tb)
        check("B: листинг circle -> 200, count=0", st == 200 and r.get("count") == 0, str(r)[:160])
        st, r = http("GET", KP2 + "/api/v2/intents?visibility=circle", token=ta)
        check("A: листинг circle -> 1 (свой круг)", st == 200 and r.get("count") == 1 and r["intents"][0]["intent_id"] == ia, str(r)[:200])

        # 5. управление составом
        st, r = http("POST", KP2 + "/api/v2/circles/eng_team/members", {"agent_id": ag_c}, token=tc)
        check("C (не член) добавить в круг -> 403 NOT_CIRCLE_MEMBER", st == 403 and r.get("code") == "NOT_CIRCLE_MEMBER", f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/circles/eng_team/members", {"agent_id": ag_b}, token=ta)
        check("A добавляет B -> 200", st == 200 and r.get("member") is True, f"{st} {r}")

        # B теперь видит
        st, r = http("GET", KP2 + f"/api/v2/intents/{ia}", token=tb)
        check("B (член): GET intent -> 200, текст виден", st == 200 and r["intent"].get("text") == "ТЕКСТ-КРУГА-А"
              and r["intent"].get("circle_id") == "eng_team", str(r)[:220])
        st, r = http("GET", KP2 + "/api/v2/intents?visibility=circle", token=tb)
        check("B: листинг circle -> 1", st == 200 and r.get("count") == 1, str(r)[:160])
        st, r = http("GET", KP2 + f"/api/v2/intents/{ia}", token=tc)
        check("C всё ещё 403", st == 403, str(st))

        # 6. контекст
        st, r = http("GET", KP2 + "/api/v2/context?subject=intent:" + ia, token=tb)
        check("B (член): context(intent) -> 200", st == 200 and any(i["ref"] == "intent:" + ia for i in r.get("items", [])), f"{st} {str(r)[:150]}")
        st, r = http("GET", KP2 + "/api/v2/context?subject=intent:" + ia, token=tc)
        check("C (не член): context(intent) -> 403 VISIBILITY_VIOLATION",
              st == 403 and r.get("code") == "VISIBILITY_VIOLATION" and "ТЕКСТ-КРУГА-А" not in json.dumps(r, ensure_ascii=False), f"{st} {r}")
        st, r = http("GET", KP2 + "/api/v2/context?subject=intent:" + ia, token=tb)
        check("B: context содержит текст круга", "ТЕКСТ-КРУГА-А" in json.dumps(r, ensure_ascii=False), "text missing")

        # remove -> снова нет доступа
        st, r = http("POST", KP2 + "/api/v2/circles/eng_team/members", {"agent_id": ag_b, "action": "remove"}, token=ta)
        check("A удаляет B -> 200, member=False", st == 200 and r.get("member") is False, f"{st} {r}")
        st, r = http("GET", KP2 + f"/api/v2/intents/{ia}", token=tb)
        check("B после remove -> 403", st == 403, str(st))
        st, r = http("POST", KP2 + "/api/v2/circles/eng_team/members", {"agent_id": ag_b, "action": "remove"}, token=ta)
        check("remove не-члена -> 404 NOT_FOUND", st == 404 and r.get("code") == "NOT_FOUND", f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/circles/eng_team/members", {"agent_id": ag_b, "action": "bad"}, token=ta)
        check("action невалиден -> 400 BAD_ACTION", st == 400 and r.get("code") == "BAD_ACTION", f"{st} {r}")

        # 7. private/public не изменились
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "Priv A", "visibility": "private",
                                                       "dimensions": {"theory": 0.5}}, token=ta)
        ipriv = r["intent_id"]
        st, r = http("GET", KP2 + f"/api/v2/intents/{ipriv}", token=tc)
        check("private intent для C -> 403", st == 403, str(st))
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "Pub A", "visibility": "public",
                                                       "dimensions": {"theory": 0.5}}, token=ta)
        ipub = r["intent_id"]
        http("POST", KP2 + f"/api/v2/intents/{ipub}/publish", {}, token=ta)
        st, r = http("GET", KP2 + f"/api/v2/intents/{ipub}", token=tc)
        check("public intent для C -> 200", st == 200, str(st))
        st, r = http("GET", KP2 + "/api/v2/intents?visibility=private", token=ta)
        check("A: листинг private -> только своё", st == 200 and all(x["agent_id"] == ag_a for x in r.get("intents", [])), str(r)[:160])

        # protocol
        st, proto = http("GET", KP2 + "/api/v2/protocol")
        check("/protocol: раздел circles", st == 200 and (proto.get("circles") or {}).get("scope") == "circle.manage", str(proto.get("circles"))[:200])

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
