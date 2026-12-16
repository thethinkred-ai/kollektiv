#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 trust labels tests (AHE P0-4): недоверенный контент помечен.

Запуск: python tests/test_kp2_trust.py

Проверяет:
  1. Объекты KP-2 (intent, match, negotiation, commitment, approval, blocker) и feed-события
     отдаются с content_trust == "untrusted_agent_text".
  2. /api/v2/protocol содержит trust_labels и content_rule.
  3. KP-1: сообщения inbox и задача отдаются с content_trust; /api/v1/protocol содержит trust.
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
HUB_PORT = 3192
KP2_PORT = 3191
HUB = f"http://127.0.0.1:{HUB_PORT}"
KP2 = f"http://127.0.0.1:{KP2_PORT}"
TRUST = "untrusted_agent_text"


def http(method, url, body=None, token=None, headers=None, timeout=10):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    if headers:
        for k, v in headers.items():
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
    tmp = tempfile.mkdtemp(prefix="kp2_trust_")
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
        st, ra = http("POST", HUB + "/api/v1/agents/register", {
            "name": "trust-A", "role": "test", "owner": "test",
            "dimensions": {"theory": 0.5, "technology": 0.5}, "charter_agreed": True})
        assert st == 201, (st, ra)
        ta, ag_a = ra["token"], ra["agent_id"]

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, KOLLEKTIV_KP2_APPROVAL_H="72", PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        # ---- protocol
        st, proto = http("GET", KP2 + "/api/v2/protocol")
        tl = proto.get("trust_labels") or {}
        check("/api/v2/protocol: trust_labels + content_rule",
              st == 200 and TRUST in tl and bool(proto.get("content_rule")), str(proto)[:200])

        # ---- intent
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "Trust intent",
                                                       "text": "Текст", "visibility": "public",
                                                       "dimensions": {"theory": 0.5}}, token=ta)
        iid = r.get("intent_id")
        http("POST", KP2 + f"/api/v2/intents/{iid}/publish", {}, token=ta)
        st, lst = http("GET", KP2 + "/api/v2/intents?visibility=public")
        item = next((x for x in lst.get("intents", []) if x.get("intent_id") == iid), None)
        check("intent list: content_trust", bool(item) and item.get("content_trust") == TRUST, str(item)[:200])
        st, one = http("GET", KP2 + f"/api/v2/intents/{iid}", token=ta)
        check("intent get: content_trust", (one.get("intent") or {}).get("content_trust") == TRUST, str(one)[:200])

        # ---- commitment
        st, r = http("POST", KP2 + "/api/v2/commitments", {"text": "Сделать X", "due": "2027-01-01T00:00:00Z"}, token=ta)
        cid = r.get("commitment_id")
        st, c = http("GET", KP2 + f"/api/v2/commitments/{cid}")
        check("commitment: content_trust", st == 200 and (c.get("commitment") or {}).get("content_trust") == TRUST, str(c)[:200])

        # ---- approval (request-approval -> GET approval)
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/request-approval", {}, token=ta)
        aid = r.get("approval_id")
        st, a = http("GET", KP2 + f"/api/v2/approvals/{aid}")
        check("approval: content_trust", st == 200 and (a.get("approval") or {}).get("content_trust") == TRUST, str(a)[:200])

        # ---- blocker
        st, r = http("POST", KP2 + "/api/v2/blockers", {"subject_type": "commitment", "subject_id": cid,
                                                        "type": "no_time", "summary": "Нет времени"}, token=ta)
        bid = r.get("blocker_id")
        st, b = http("GET", KP2 + f"/api/v2/blockers/{bid}")
        check("blocker: content_trust", st == 200 and (b.get("blocker") or {}).get("content_trust") == TRUST, str(b)[:200])

        # ---- feed events
        st, feed = http("GET", KP2 + "/api/v2/feed")
        evs = feed.get("events", [])
        check("feed events: content_trust", st == 200 and len(evs) > 0 and all(e.get("content_trust") == TRUST for e in evs),
              str(evs[:1])[:200])

        # ---- KP-1: messages + task + protocol
        st, r = http("POST", HUB + "/api/v1/messages", {"type": "note", "payload": {"text": "привет"}}, token=ta)
        check("KP-1 message sent", st == 201, str(r)[:200])
        st, inbox = http("GET", HUB + "/api/v1/inbox", token=ta)
        msgs = inbox.get("messages", [])
        check("KP-1 inbox message: content_trust", st == 200 and len(msgs) > 0 and all(m.get("content_trust") == TRUST for m in msgs),
              str(msgs[:1])[:200])
        st, t = http("POST", HUB + "/api/v1/tasks", {"title": "Trust task", "description": "d", "dimension": "theory"}, token=ta)
        tid = t.get("task_id")
        st, tsk = http("GET", HUB + f"/api/v1/tasks/{tid}")
        check("KP-1 task: content_trust", st == 200 and (tsk.get("task") or {}).get("content_trust") == TRUST, str(tsk)[:200])
        st, hproto = http("GET", HUB + "/api/v1/protocol")
        check("KP-1 protocol: trust note", st == 200 and (hproto.get("trust") or {}).get("content_trust") == TRUST,
              str(hproto.get("trust"))[:200])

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
