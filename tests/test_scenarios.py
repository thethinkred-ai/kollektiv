#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Acceptance scenarios S1..S5 + coordination metrics (AHE P2-6, F-3/F-5).

Запуск: python tests/test_scenarios.py

Сценарии (детерминированные, один прогон — один temp-хаб и один KP-2):
  S1 «полный цикл»: intent → match → accept → negotiation → close → commitment →
      approval → activate → verification → evaluation.
  S2 «отказ»: approval decline → commitment declined; declined_rate.
  S3 «блокер»: detected → classify → resolution → resolve; blockers_by_type.
  S4 «приватность»: private / circle видимость, context.
  S5 «идемпотентность / состояние»: Idempotency-Key → один объект; повторный publish → 409.

В конце — проверка агрегированных метрик /api/v2/metrics (coordination) и отсутствия
разбивки по участникам (рейтинги запрещены).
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
HUB_PORT = 3158
KP2_PORT = 3157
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
    tmp = tempfile.mkdtemp(prefix="kp2_scen_")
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

        ag_a, ta = reg("scen-A")
        ag_b, tb = reg("scen-B")
        ag_c, tc = reg("scen-C")

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        # ============================== S1: полный цикл ==============================
        print("SCENARIO S1 (полный цикл)")
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "S1 A",
                                                       "visibility": "public", "dimensions": {"theory": 0.5}}, token=ta)
        ia = r["intent_id"]; http("POST", KP2 + f"/api/v2/intents/{ia}/publish", {}, token=ta)
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "offer", "title": "S1 B",
                                                       "visibility": "public", "dimensions": {"theory": 0.5}}, token=tb)
        ib = r["intent_id"]; http("POST", KP2 + f"/api/v2/intents/{ib}/publish", {}, token=tb)
        st, r = http("POST", KP2 + "/api/v2/matches", {"intents": [ia, ib], "kind": "need_offer", "score": 0.9}, token=ta)
        mid = r["match_id"]
        http("POST", KP2 + f"/api/v2/matches/{mid}/accept", {}, token=ta)
        http("POST", KP2 + f"/api/v2/matches/{mid}/accept", {}, token=tb)
        st, r = http("POST", KP2 + "/api/v2/negotiations", {"match_id": mid, "draft": {"title": "S1"}}, token=ta)
        nid = r["negotiation_id"]
        http("POST", KP2 + f"/api/v2/negotiations/{nid}/propose", {"text": "вариант S1"}, token=tb)
        st, r = http("POST", KP2 + f"/api/v2/negotiations/{nid}/close", {"status": "converged"}, token=ta)
        check("S1: negotiation closed", st == 200, str(r))
        st, r = http("POST", KP2 + "/api/v2/commitments", {"text": "S1 обязательство", "negotiation_id": nid,
                                                           "due": "2027-02-01T00:00:00Z"}, token=ta)
        cid = r["commitment_id"]
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/request-approval", {}, token=ta)
        aid, code = r["approval_id"], r["code"]
        st, r = http("POST", KP2 + f"/api/v2/approvals/{aid}/answer", {"answer": "approve", "code": code}, token=tb)
        check("S1: approval approve", st == 200 and r.get("answer") == "approve", str(r))
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/activate", {}, token=ta)
        check("S1: commitment active", st == 200 and r.get("status") == "active", str(r))
        st, r = http("POST", KP2 + "/api/v2/verifications", {"subject": "commitment:" + cid, "verdict": "confirmed"}, token=tb)
        check("S1: verification by B", st == 201, str(r))
        st, r = http("POST", KP2 + "/api/v2/evaluations", {"subject": "commitment:" + cid, "kind": "technical",
                                                           "verdict": "pass"}, token=tb)
        check("S1: evaluation (technical, pass)", st == 201, str(r))

        st, m = http("GET", KP2 + "/api/v2/metrics")
        co = m.get("coordination", {})
        check("S1: metrics negotiations total=1 closed=1, avg_consensus_ms задан",
              co.get("negotiations", {}).get("total") == 1 and co["negotiations"].get("closed") == 1
              and co["negotiations"].get("avg_consensus_ms") is not None, str(co.get("negotiations"))[:200])
        check("S1: metrics approvals approved=1, declined=0, declined_rate=0.0",
              m.get("approvals", {}).get("approved") == 1 and m["approvals"].get("declined") == 0
              and co.get("declined_rate") == 0.0, str(m.get("approvals"))[:200])
        check("S1: metrics commitments active=1, verifications=1, evaluations=1",
              co.get("commitments", {}).get("active") == 1 and co.get("verifications") == 1
              and co.get("evaluations") == 1, str(co)[:220])

        # ============================== S2: отказ ==============================
        print("SCENARIO S2 (отказ)")
        st, r = http("POST", KP2 + "/api/v2/commitments", {"text": "S2 отказ", "negotiation_id": nid,
                                                           "due": "2027-02-02T00:00:00Z"}, token=ta)
        cid2 = r["commitment_id"]
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid2}/request-approval", {}, token=ta)
        aid2 = r["approval_id"]
        st, r = http("POST", KP2 + f"/api/v2/approvals/{aid2}/answer", {"answer": "decline"}, token=tb)
        check("S2: decline -> 200", st == 200, str(r))
        st, c = http("GET", KP2 + f"/api/v2/commitments/{cid2}", token=ta)
        check("S2: commitment declined", c["commitment"].get("status") == "declined", str(c)[:160])
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid2}/activate", {}, token=ta)
        check("S2: activate declined -> 409 APPROVAL_REQUIRED", st == 409 and r.get("code") == "APPROVAL_REQUIRED", f"{st} {r}")
        st, m = http("GET", KP2 + "/api/v2/metrics")
        co = m["coordination"]
        check("S2: declined_rate=0.5, approvals declined=1",
              co.get("declined_rate") == 0.5 and m["approvals"].get("declined") == 1, str(m["approvals"])[:200])

        # ============================== S3: блокер ==============================
        print("SCENARIO S3 (блокер)")
        st, r = http("POST", KP2 + "/api/v2/blockers", {"subject_type": "commitment", "subject_id": cid2,
                                                        "type": "no_time", "summary": "Нет времени"}, token=ta)
        bid = r["blocker_id"]
        st, r = http("POST", KP2 + f"/api/v2/blockers/{bid}/classify", {"type": "no_time", "summary": "Сроки сорваны"}, token=ta)
        check("S3: classify", st == 200, str(r))
        st, r = http("POST", KP2 + f"/api/v2/blockers/{bid}/resolutions", {"text": "перенести срок", "requires_human": False}, token=ta)
        resid = r.get("resolution_id")
        check("S3: resolution proposed", st == 201 and resid, str(r))
        st, r = http("POST", KP2 + f"/api/v2/blockers/{bid}/resolve", {"resolved": True, "outcome": "срок перенесён",
                                                                      "resolution_id": resid}, token=ta)
        check("S3: resolve -> resolved", st == 200 and r.get("status") == "resolved", str(r))
        st, b = http("GET", KP2 + f"/api/v2/blockers/{bid}")
        check("S3: blocker resolved, resolution applied",
              b["blocker"].get("status") == "resolved" and b["blocker"]["resolutions"][0]["status"] == "applied", str(b)[:200])
        st, m = http("GET", KP2 + "/api/v2/metrics")
        co = m["coordination"]
        check("S3: blockers_by_type no_time=1, blockers_by_status resolved=1",
              co.get("blockers_by_type", {}).get("no_time") == 1 and co.get("blockers_by_status", {}).get("resolved") == 1,
              str(co.get("blockers_by_type")) + " " + str(co.get("blockers_by_status")))

        # ============================== S4: приватность ==============================
        print("SCENARIO S4 (приватность)")
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "S4 private",
                                                       "visibility": "private", "dimensions": {"theory": 0.5}}, token=ta)
        ipriv = r["intent_id"]
        st, r = http("GET", KP2 + f"/api/v2/intents/{ipriv}", token=tc)
        check("S4: private intent для C -> 403", st == 403, str(st))
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "S4 circle", "visibility": "circle",
                                                       "circle_id": "sc1", "dimensions": {"theory": 0.5}}, token=ta)
        icirc = r["intent_id"]
        http("POST", KP2 + f"/api/v2/intents/{icirc}/publish", {}, token=ta)  # draft видит только владелец
        st, r = http("GET", KP2 + f"/api/v2/intents/{icirc}", token=tc)
        check("S4: circle intent для C -> 403", st == 403, str(st))
        st, r = http("POST", KP2 + "/api/v2/circles/sc1/members", {"agent_id": ag_b}, token=ta)
        check("S4: A добавляет B в круг", st == 200, str(r))
        st, r = http("GET", KP2 + f"/api/v2/intents/{icirc}", token=tb)
        check("S4: circle intent для B (член) -> 200", st == 200, str(st))
        st, r = http("GET", KP2 + f"/api/v2/context?subject=intent:{icirc}", token=tc)
        check("S4: context circle intent для C -> 403", st == 403 and r.get("code") == "VISIBILITY_VIOLATION", f"{st} {r}")
        st, r = http("GET", KP2 + f"/api/v2/context?subject=intent:{icirc}", token=tb)
        check("S4: context circle intent для B -> 200", st == 200, str(st))

        # ============================== S5: идемпотентность ==============================
        print("SCENARIO S5 (идемпотентность/состояние)")
        body = {"kind": "proposal", "title": "S5 idem", "visibility": "public", "dimensions": {"theory": 0.5}}
        st1, r1 = http("POST", KP2 + "/api/v2/intents", body, token=ta, headers={"Idempotency-Key": "s5-key"})
        st2, r2 = http("POST", KP2 + "/api/v2/intents", body, token=ta, headers={"Idempotency-Key": "s5-key"})
        check("S5: повтор Idempotency-Key -> тот же intent_id",
              st1 == 201 and st2 == 201 and r1.get("intent_id") == r2.get("intent_id"), f"{st1} {st2}")
        st, r = http("POST", KP2 + f"/api/v2/intents/{ia}/publish", {}, token=ta)
        check("S5: повторный publish уже published -> 409 BAD_STATE", st == 409 and r.get("code") == "BAD_STATE", f"{st} {r}")

        # ============================== итоговые метрики ==============================
        print("METRICS (агрегаты)")
        st, m = http("GET", KP2 + "/api/v2/metrics")
        co = m.get("coordination", {})
        check("метрики: intents draft=2, published=3",
              co.get("intents", {}).get("draft") == 2 and co.get("intents", {}).get("published") == 3,
              str(co.get("intents")))
        check("метрики: matches accepted=1", co.get("matches", {}).get("accepted") == 1, str(co.get("matches")))
        check("метрики: commitments active=1, declined=1",
              co.get("commitments", {}).get("active") == 1 and co.get("commitments", {}).get("declined") == 1,
              str(co.get("commitments")))
        check("метрики: approvals pending=0, approved=1, declined=1, declined_rate=0.5",
              m["approvals"].get("pending") == 0 and m["approvals"].get("approved") == 1
              and m["approvals"].get("declined") == 1 and co.get("declined_rate") == 0.5, str(m["approvals"])[:200])
        check("метрики: negotiations total=1, open=0, closed=1",
              co.get("negotiations", {}).get("total") == 1 and co["negotiations"].get("open") == 0
              and co["negotiations"].get("closed") == 1, str(co.get("negotiations")))
        blob = json.dumps(m, ensure_ascii=False)
        check("рейтинги запрещены: в метриках нет agent_id участников",
              ag_a not in blob and ag_b not in blob and ag_c not in blob and co.get("per_agent") is False and m.get("per_agent") is False,
              "agent id leaked")
        check("метрики: note о запрете рейтингов", "рейтинг" in (m.get("note") or ""), str(m.get("note"))[:120])

        st, proto = http("GET", KP2 + "/api/v2/protocol")
        check("/protocol: раздел metrics", st == 200 and "metrics" in proto and "GET /api/v2/metrics" in (proto.get("metrics", {}).get("endpoint") or ""),
              str(proto.get("metrics"))[:160])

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
