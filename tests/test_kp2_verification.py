#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 verification / evaluation tests (AHE P2-5).

Запуск: python tests/test_kp2_verification.py

Проверяет:
  1. Верификация: автор не может проверить сам себя (403 SELF_VERIFICATION).
  2. Не-участник согласования не может верифицировать commitment (403 NOT_PARTICIPANT).
  3. Другой участник — может (201); алиас POST /commitments/{id}/verify.
  4. Верификация по intent (не commitment) — другой агент может, автор — нет.
  5. Валидация: BAD_SUBJECT, BAD_VERDICT; без токена 401.
  6. Оценки: kind обязателен (400 KIND_REQUIRED), BAD_KIND, BAD_VERDICT; 201 с полями.
  7. GET /verifications?subject= и GET /evaluations?subject=.
  8. События в ленте: verification.created, evaluation.created.
  9. Уведомление автору в inbox (verification.created).
 10. /protocol: разделы verification, evaluations.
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
HUB_PORT = 3161
KP2_PORT = 3160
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
    tmp = tempfile.mkdtemp(prefix="kp2_verify_")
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

        ag_a, ta = reg("ver-A")
        ag_b, tb = reg("ver-B")
        ag_c, tc = reg("ver-C")

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        # --- flow: intents, match(A,B), negotiation, commitment by A
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "V intent A",
                                                       "visibility": "public", "dimensions": {"theory": 0.5}}, token=ta)
        ia = r["intent_id"]; http("POST", KP2 + f"/api/v2/intents/{ia}/publish", {}, token=ta)
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "offer", "title": "V intent B",
                                                       "visibility": "public", "dimensions": {"theory": 0.5}}, token=tb)
        ib = r["intent_id"]; http("POST", KP2 + f"/api/v2/intents/{ib}/publish", {}, token=tb)
        st, r = http("POST", KP2 + "/api/v2/matches", {"intents": [ia, ib], "kind": "need_offer", "score": 0.8}, token=ta)
        mid = r["match_id"]
        http("POST", KP2 + f"/api/v2/matches/{mid}/accept", {}, token=ta)
        http("POST", KP2 + f"/api/v2/matches/{mid}/accept", {}, token=tb)
        st, r = http("POST", KP2 + "/api/v2/negotiations", {"match_id": mid, "draft": {"title": "t"}}, token=ta)
        nid = r["negotiation_id"]
        st, r = http("POST", KP2 + "/api/v2/commitments", {"text": "Сделать работу", "negotiation_id": nid,
                                                           "due": "2027-01-01T00:00:00Z"}, token=ta)
        cid = r["commitment_id"]
        subj_c = "commitment:" + cid

        # 1. self verification
        st, r = http("POST", KP2 + "/api/v2/verifications", {"subject": subj_c, "verdict": "confirmed"}, token=ta)
        check("автор: самопроверка -> 403 SELF_VERIFICATION", st == 403 and r.get("code") == "SELF_VERIFICATION", f"{st} {r}")
        # 2. not participant
        st, r = http("POST", KP2 + "/api/v2/verifications", {"subject": subj_c, "verdict": "confirmed"}, token=tc)
        check("C (не участник): -> 403 NOT_PARTICIPANT", st == 403 and r.get("code") == "NOT_PARTICIPANT", f"{st} {r}")
        # 3. B (participant) OK
        st, r = http("POST", KP2 + "/api/v2/verifications", {"subject": subj_c, "verdict": "confirmed",
                                                             "evidence": "проверил результат"}, token=tb)
        v1 = r.get("verification_id")
        check("B (участник): верификация -> 201", st == 201 and v1 and r.get("verdict") == "confirmed"
              and r.get("verified_by") == ag_b, f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/verify", {"verdict": "inconclusive", "note": "мало данных"}, token=tb)
        check("алиас POST /commitments/{id}/verify -> 201", st == 201 and r.get("subject") == subj_c, f"{st} {r}")
        # 4. verification of intent: author cannot, B can
        st, r = http("POST", KP2 + "/api/v2/verifications", {"subject": "intent:" + ia, "verdict": "confirmed"}, token=ta)
        check("автор intent: самопроверка -> 403", st == 403 and r.get("code") == "SELF_VERIFICATION", f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/verifications", {"subject": "intent:" + ia, "verdict": "refuted"}, token=tb)
        check("B верифицирует intent A -> 201", st == 201, f"{st} {r}")
        # 5. validation
        st, r = http("POST", KP2 + "/api/v2/verifications", {"subject": "nope", "verdict": "confirmed"}, token=tb)
        check("BAD_SUBJECT -> 400", st == 400 and r.get("code") == "BAD_SUBJECT", f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/verifications", {"subject": subj_c, "verdict": "maybe"}, token=tb)
        check("BAD_VERDICT -> 400", st == 400 and r.get("code") == "BAD_VERDICT", f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/verifications", {"subject": subj_c, "verdict": "confirmed"})
        check("без токена -> 401", st == 401, str(st))
        # 6. evaluations
        st, r = http("POST", KP2 + "/api/v2/evaluations", {"subject": subj_c, "verdict": "pass"}, token=tb)
        check("evaluation без kind -> 400 KIND_REQUIRED", st == 400 and r.get("code") == "KIND_REQUIRED", f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/evaluations", {"subject": subj_c, "kind": "vibes", "verdict": "pass"}, token=tb)
        check("BAD_KIND -> 400", st == 400 and r.get("code") == "BAD_KIND", f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/evaluations", {"subject": subj_c, "kind": "technical", "verdict": "meh"}, token=tb)
        check("BAD_VERDICT оценки -> 400", st == 400 and r.get("code") == "BAD_VERDICT", f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/evaluations",
                     {"subject": subj_c, "kind": "technical", "verdict": "pass", "criteria_ref": "crit-1",
                      "evidence_refs": ["ev:1", "ev:2"], "note": "ок"}, token=tb)
        eid = r.get("evaluation_id")
        check("evaluation technical -> 201", st == 201 and eid and r.get("kind") == "technical", f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/evaluations",
                     {"subject": subj_c, "kind": "content", "verdict": "partial"}, token=tc)
        check("evaluation content (другой агент, другой kind) -> 201", st == 201, f"{st} {r}")
        # 7. listing
        st, r = http("GET", KP2 + f"/api/v2/verifications?subject={subj_c}")
        check("GET /verifications?subject= -> 2", st == 200 and r.get("count") == 2, str(r)[:200])
        st, r = http("GET", KP2 + f"/api/v2/evaluations?subject={subj_c}")
        evs = r.get("evaluations", [])
        check("GET /evaluations?subject= -> 2, поля на месте",
              st == 200 and r.get("count") == 2 and all(k in e for e in evs for k in ("kind", "verdict", "evaluator", "criteria_ref", "evidence_refs")),
              str(evs[:1])[:220])
        tech = next((e for e in evs if e["kind"] == "technical"), {})
        check("technical: evidence_refs список, evaluator=B", tech.get("evidence_refs") == ["ev:1", "ev:2"]
              and tech.get("evaluator") == ag_b and tech.get("criteria_ref") == "crit-1", str(tech)[:200])
        # 8. feed events
        st, feed = http("GET", KP2 + "/api/v2/feed")
        types = [e.get("type") for e in feed.get("events", [])]
        check("лента: verification.created и evaluation.created", "verification.created" in types and "evaluation.created" in types,
              str(sorted(set(types)))[-200:])
        # 9. inbox notify to author A
        st, inbox = http("GET", KP2 + "/api/v2/inbox", token=ta)
        check("A получил уведомление verification.created",
              st == 200 and any(m.get("type") == "verification.created" for m in inbox.get("messages", [])),
              str([m.get("type") for m in inbox.get("messages", [])])[:200])
        # 10. protocol
        st, proto = http("GET", KP2 + "/api/v2/protocol")
        check("/protocol: verification + evaluations",
              st == 200 and (proto.get("verification") or {}).get("scope") == "verification.submit"
              and (proto.get("evaluations") or {}).get("scope") == "evaluation.submit", str(proto.get("verification"))[:200])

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
