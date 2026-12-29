#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 state axes tests (AHE P2-3).

Запуск: python tests/test_kp2_state_axes.py

Проверяет:
  1. У intent/negotiation/commitment есть state с 6 осями:
     authority, scope, mutability, provenance, recoverability, actionability.
  2. provenance указывает на источник (actor, via, request_id, created_at).
  3. Динамика по статусам: intent (draft -> published -> withdrawn),
     negotiation (open -> closed), commitment (proposed -> awaiting -> approved -> active).
  4. scope отражает область: public / circle:<id> / match:<id> / negotiation:<id>.
  5. Критерий: нельзя активировать обязательство без области -> 409 SCOPE_REQUIRED.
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
HUB_PORT = 3164
KP2_PORT = 3163
HUB = f"http://127.0.0.1:{HUB_PORT}"
KP2 = f"http://127.0.0.1:{KP2_PORT}"
AXES = {"authority", "scope", "mutability", "provenance", "recoverability", "actionability"}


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
    tmp = tempfile.mkdtemp(prefix="kp2_axes_")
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

        ag_a, ta = reg("axes-A")
        ag_b, tb = reg("axes-B")

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        # ---- 1/2. intent axes
        st, r = http("POST", KP2 + "/api/v2/intents",
                     {"kind": "proposal", "title": "Axes intent", "visibility": "public",
                      "basis": "основание: разбор практики", "dimensions": {"theory": 0.5}},
                     token=ta, headers={"X-Request-Id": "rid-axes-1"})
        ia = r["intent_id"]
        st, one = http("GET", KP2 + f"/api/v2/intents/{ia}", token=ta)
        stt = (one.get("intent") or {}).get("state") or {}
        check("intent: state содержит 6 осей", st == 200 and AXES.issubset(set(stt.keys())), str(sorted(stt.keys()))[:200])
        check("intent draft: authority=agent:A, scope=public, basis",
              stt.get("authority") == "agent:" + ag_a and stt.get("scope") == "public"
              and stt.get("basis", "").startswith("основание"), str(stt)[:220])
        check("intent draft: mutability=mutable, recoverability=reversible, actionability=[publish, withdraw]",
              stt.get("mutability") == "mutable" and stt.get("recoverability") == "reversible"
              and stt.get("actionability") == ["publish", "withdraw"], str(stt.get("actionability")))
        prov = stt.get("provenance") or {}
        check("provenance указывает на источник (actor/via/request_id)",
              prov.get("actor") == "agent:" + ag_a and prov.get("via") == "POST /api/v2/intents"
              and prov.get("request_id") == "rid-axes-1" and bool(prov.get("created_at")), str(prov)[:220])

        http("POST", KP2 + f"/api/v2/intents/{ia}/publish", {}, token=ta)
        st, one = http("GET", KP2 + f"/api/v2/intents/{ia}", token=ta)
        stt = one["intent"]["state"]
        check("intent published: actionability=[withdraw], mutability=mutable",
              stt.get("actionability") == ["withdraw"] and stt.get("mutability") == "mutable", str(stt)[:200])
        http("POST", KP2 + f"/api/v2/intents/{ia}/withdraw", {}, token=ta)
        st, one = http("GET", KP2 + f"/api/v2/intents/{ia}", token=ta)
        stt = one["intent"]["state"]
        check("intent withdrawn: immutable, compensable, actionability=[]",
              stt.get("mutability") == "immutable" and stt.get("recoverability") == "compensable"
              and stt.get("actionability") == [], str(stt)[:200])

        # circle scope
        st, r = http("POST", KP2 + "/api/v2/intents",
                     {"kind": "proposal", "title": "Circle axes", "visibility": "circle", "circle_id": "team1",
                      "dimensions": {"theory": 0.5}}, token=ta)
        st, one = http("GET", KP2 + f"/api/v2/intents/{r['intent_id']}", token=ta)
        check("circle intent: scope=circle:team1", one["intent"]["state"].get("scope") == "circle:team1", str(one)[:200])

        # ---- flow: match + negotiation + commitments
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "N A", "visibility": "public",
                                                       "dimensions": {"theory": 0.5}}, token=ta)
        i1 = r["intent_id"]; http("POST", KP2 + f"/api/v2/intents/{i1}/publish", {}, token=ta)
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "offer", "title": "N B", "visibility": "public",
                                                       "dimensions": {"theory": 0.5}}, token=tb)
        i2 = r["intent_id"]; http("POST", KP2 + f"/api/v2/intents/{i2}/publish", {}, token=tb)
        st, r = http("POST", KP2 + "/api/v2/matches", {"intents": [i1, i2], "kind": "need_offer", "score": 0.9}, token=ta)
        mid = r["match_id"]
        http("POST", KP2 + f"/api/v2/matches/{mid}/accept", {}, token=ta)
        http("POST", KP2 + f"/api/v2/matches/{mid}/accept", {}, token=tb)
        st, r = http("POST", KP2 + "/api/v2/negotiations", {"match_id": mid, "draft": {"title": "t"}}, token=ta)
        nid = r["negotiation_id"]

        st, ng = http("GET", KP2 + f"/api/v2/negotiations/{nid}")
        nst = ng["negotiation"].get("state") or {}
        check("negotiation: authority=participants, scope=match:<id>, append-only, [propose, close]",
              nst.get("authority") == "participants" and nst.get("scope") == "match:" + mid
              and nst.get("mutability") == "append-only" and nst.get("actionability") == ["propose", "close"], str(nst)[:240])
        check("negotiation: provenance via=POST /api/v2/negotiations",
              (nst.get("provenance") or {}).get("via") == "POST /api/v2/negotiations", str(nst.get("provenance"))[:200])

        # commitment WITH negotiation (scope ok)
        st, r = http("POST", KP2 + "/api/v2/commitments",
                     {"text": "Сделать обзор", "negotiation_id": nid, "basis": "договорились в ng",
                      "due": "2027-01-01T00:00:00Z"}, token=ta)
        cid = r["commitment_id"]
        st, c = http("GET", KP2 + f"/api/v2/commitments/{cid}", token=ta)
        cst = c["commitment"].get("state") or {}
        check("commitment: scope=negotiation:<id>, basis, authority=agent:A",
              cst.get("scope") == "negotiation:" + nid and cst.get("basis") == "договорились в ng"
              and cst.get("authority") == "agent:" + ag_a, str(cst)[:240])
        check("commitment proposed: mutable, [request-approval]", cst.get("mutability") == "mutable"
              and cst.get("actionability") == ["request-approval"], str(cst)[:200])

        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/request-approval", {}, token=ta)
        aid, code = r["approval_id"], r["code"]
        st, c = http("GET", KP2 + f"/api/v2/commitments/{cid}", token=ta)
        check("commitment awaiting_approval: actionability=[answer-approval]",
              c["commitment"]["state"].get("actionability") == ["answer-approval"], str(c["commitment"]["state"])[:200])
        http("POST", KP2 + f"/api/v2/approvals/{aid}/answer", {"answer": "approve", "code": code}, token=tb)
        st, c = http("GET", KP2 + f"/api/v2/commitments/{cid}", token=ta)
        check("commitment approved: immutable, actionability=[activate]",
              c["commitment"]["state"].get("mutability") == "immutable"
              and c["commitment"]["state"].get("actionability") == ["activate"], str(c["commitment"]["state"])[:200])
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/activate", {}, token=ta)
        st, c = http("GET", KP2 + f"/api/v2/commitments/{cid}", token=ta)
        check("commitment active: scope есть -> активирован, actionability=[], compensable",
              st == 200 and c["commitment"]["status"] == "active"
              and c["commitment"]["state"].get("actionability") == []
              and c["commitment"]["state"].get("recoverability") == "compensable", str(c["commitment"])[:240])

        # ---- 5. критерий: без области активировать нельзя
        st, r = http("POST", KP2 + "/api/v2/commitments", {"text": "Без области", "due": "2027-01-01T00:00:00Z"}, token=ta)
        cid2 = r["commitment_id"]
        st, c = http("GET", KP2 + f"/api/v2/commitments/{cid2}", token=ta)
        check("commitment без negotiation_id: scope пустой", c["commitment"]["state"].get("scope") == "", str(c["commitment"]["state"])[:200])
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid2}/request-approval", {}, token=ta)
        aid2, code2 = r["approval_id"], r["code"]
        http("POST", KP2 + f"/api/v2/approvals/{aid2}/answer", {"answer": "approve", "code": code2}, token=tb)
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid2}/activate", {}, token=ta)
        check("активация без области -> 409 SCOPE_REQUIRED", st == 409 and r.get("code") == "SCOPE_REQUIRED", f"{st} {r}")

        # negotiation close -> axes
        http("POST", KP2 + f"/api/v2/negotiations/{nid}/close", {"status": "converged"}, token=ta)
        st, ng = http("GET", KP2 + f"/api/v2/negotiations/{nid}")
        check("negotiation closed: immutable, actionability=[]",
              ng["negotiation"]["state"].get("mutability") == "immutable"
              and ng["negotiation"]["state"].get("actionability") == [], str(ng["negotiation"]["state"])[:200])

        # protocol
        st, proto = http("GET", KP2 + "/api/v2/protocol")
        check("/protocol: раздел state_axes (6 полей)",
              st == 200 and set((proto.get("state_axes") or {}).get("fields", [])) == AXES, str(proto.get("state_axes"))[:200])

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
