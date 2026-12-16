#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 outbox/inbox tests (AHE P1-3).

Запуск: python tests/test_kp2_outbox.py

Проверяет:
  1. match.created -> уведомление второму участнику; актёр не получает своё.
  2. match.accepted / negotiation.opened / proposed / closed -> уведомления.
  3. GET /inbox: курсор since, acked-флаг, content_trust.
  4. POST /inbox/{id}/ack: 200; чужое сообщение -> 403; без токена -> 401.
  5. Повторный GET не дублирует сообщения.
  6. Отложенная доставка (next_at в будущем) не раньше срока.
  7. Ошибка доставки -> attempts+1, status=pending, затем повтор успешен.
"""
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HUB_SERVER = os.path.join(ROOT, "hub", "server.py")
KP2_SERVER = os.path.join(ROOT, "kp2", "server.py")
HUB_PORT = 3186
KP2_PORT = 3185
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
    tmp = tempfile.mkdtemp(prefix="kp2_outbox_")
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

        def reg(name):
            st, r = http("POST", HUB + "/api/v1/agents/register", {
                "name": name, "role": "t", "owner": "test",
                "dimensions": {"theory": 0.5, "technology": 0.5}, "charter_agreed": True})
            assert st == 201, (st, r)
            return r["agent_id"], r["token"]

        ag_a, ta = reg("outbox-A")
        ag_b, tb = reg("outbox-B")

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, KOLLEKTIV_KP2_APPROVAL_H="72", PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        def inbox(tok, since=0):
            st, r = http("GET", KP2 + f"/api/v2/inbox?since={since}", token=tok)
            return st, r.get("messages", [])

        # intents
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "Outbox A",
                                                       "visibility": "public", "dimensions": {"theory": 0.5}}, token=ta)
        ia = r["intent_id"]; http("POST", KP2 + f"/api/v2/intents/{ia}/publish", {}, token=ta)
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "offer", "title": "Outbox B",
                                                       "visibility": "public", "dimensions": {"theory": 0.5}}, token=tb)
        ib = r["intent_id"]; http("POST", KP2 + f"/api/v2/intents/{ib}/publish", {}, token=tb)

        # match created by A -> B notified
        st, r = http("POST", KP2 + "/api/v2/matches", {"intents": [ia, ib], "kind": "need_offer",
                                                       "score": 0.8, "rationale": "t"}, token=ta)
        mid = r.get("match_id")
        st, mb = inbox(tb)
        check("B получил match.created", st == 200 and any(m["type"] == "match.created" and m["payload"].get("match_id") == mid for m in mb), str(mb)[:260])
        st, ma = inbox(ta)
        check("A (актёр) не получил своё match.created", st == 200 and not any(m["type"] == "match.created" for m in ma), str(ma)[:200])
        check("inbox message: content_trust=hub_derived и acked=False",
              bool(mb) and mb[0].get("content_trust") == "hub_derived" and mb[0].get("acked") is False, str(mb[:1])[:200])

        # accept by B -> A notified
        st, _ = http("POST", KP2 + f"/api/v2/matches/{mid}/accept", {}, token=tb)
        check("B accept -> 200", st == 200, str(st))
        st, ma = inbox(ta)
        check("A получил match.accepted", any(m["type"] == "match.accepted" and m["payload"].get("match_id") == mid for m in ma), str(ma)[:260])
        http("POST", KP2 + f"/api/v2/matches/{mid}/accept", {}, token=ta)

        # negotiation opened by A -> B notified
        st, r = http("POST", KP2 + "/api/v2/negotiations", {"match_id": mid, "draft": {"title": "t"}}, token=ta)
        nid = r.get("negotiation_id")
        st, mb = inbox(tb)
        check("B получил negotiation.opened", any(m["type"] == "negotiation.opened" and m["payload"].get("negotiation_id") == nid for m in mb), str(mb)[-200:])

        # propose by B -> A notified
        st, _ = http("POST", KP2 + f"/api/v2/negotiations/{nid}/propose", {"text": "вариант B"}, token=tb)
        st, ma = inbox(ta)
        check("A получил negotiation.proposed", any(m["type"] == "negotiation.proposed" and m["payload"].get("negotiation_id") == nid for m in ma), str(ma)[-200:])

        # close by B -> A notified
        st, _ = http("POST", KP2 + f"/api/v2/negotiations/{nid}/close", {"status": "converged"}, token=tb)
        st, ma = inbox(ta)
        check("A получил negotiation.closed", any(m["type"] == "negotiation.closed" and m["payload"].get("negotiation_id") == nid for m in ma), str(ma)[-200:])

        # idempotent listing (no duplicates on re-read)
        st, ma1 = inbox(ta); st2, ma2 = inbox(ta)
        check("повторный GET не дублирует", len(ma1) == len(ma2) and len(ma1) > 0, f"{len(ma1)} vs {len(ma2)}")

        # ack
        last_id = ma1[-1]["id"]
        st, rk = http("POST", KP2 + f"/api/v2/inbox/{last_id}/ack", {}, token=ta)
        check("ack -> 200", st == 200 and rk.get("acked") is True, f"{st} {rk}")
        st, ma3 = inbox(ta)
        check("после ack поле acked=True", next((m for m in ma3 if m["id"] == last_id), {}).get("acked") is True, str([m.get("acked") for m in ma3])[:120])
        st, _ = http("POST", KP2 + f"/api/v2/inbox/{last_id}/ack", {}, token=tb)
        check("чужой ack -> 403 NOT_OWNER", st == 403, str(st))
        st, _ = http("GET", KP2 + "/api/v2/inbox")
        check("inbox без токена -> 401", st == 401, str(st))
        st, ma4 = inbox(ta, since=last_id)
        check("курсор since=last_id -> пусто", st == 200 and len(ma4) == 0, str(ma4)[:120])

        # ---- scheduling & retry via DB fixtures ----
        c = sqlite3.connect(kp2_db, timeout=10)
        try:
            c.execute("INSERT INTO outbox (to_agent, type, payload, ref, attempts, next_at, status, created_at) "
                      "VALUES (?,?,?,?,0,?,'pending',?)",
                      (ag_b, "test.future", "{}", "", "2099-01-01T00:00:00Z", "2026-01-01T00:00:00Z"))
            c.commit()
            fid = c.execute("SELECT id FROM outbox WHERE type='test.future'").fetchone()[0]
            st, mb = inbox(tb)
            check("отложенный outbox НЕ доставлен до срока", not any(m["type"] == "test.future" for m in mb),
                  str([m["type"] for m in mb])[-200:])
            c.execute("UPDATE outbox SET next_at='2000-01-01T00:00:00Z' WHERE id=?", (fid,))
            c.commit()
            st, mb = inbox(tb)
            check("отложенный outbox доставлен после срока", any(m["type"] == "test.future" for m in mb), str([m["type"] for m in mb])[-200:])
            # retry: create pending outbox row then force conflict in inbox (same outbox_id)
            c.execute("INSERT INTO outbox (to_agent, type, payload, ref, attempts, next_at, status, created_at) "
                      "VALUES (?,?,?,?,0,?,'pending',?)",
                      (ag_b, "test.retry", "{}", "", "2000-01-01T00:00:00Z", "2026-01-01T00:00:00Z"))
            c.commit()
            rid = c.execute("SELECT id FROM outbox WHERE type='test.retry'").fetchone()[0]
            c.execute("INSERT INTO inbox (outbox_id, to_agent, ts, type, payload) VALUES (?,?,?,?,?)",
                      (rid, ag_b, "2026-01-01T00:00:00Z", "conflict", "{}"))
            c.commit()
            st, mb = inbox(tb)
            a = c.execute("SELECT attempts, status FROM outbox WHERE id=?", (rid,)).fetchone()
            check("ошибка доставки -> attempts+1, status=pending", a[0] == 1 and a[1] == "pending", str(a))
            c.execute("DELETE FROM inbox WHERE outbox_id=? AND type='conflict'", (rid,))
            c.execute("UPDATE outbox SET next_at='2000-01-01T00:00:00Z' WHERE id=?", (rid,))  # прошло время backoff
            c.commit()
            st, mb = inbox(tb)
            a2 = c.execute("SELECT status FROM outbox WHERE id=?", (rid,)).fetchone()
            check("повторная доставка успешна", a2[0] == "delivered" and any(m["type"] == "test.retry" for m in mb),
                  str(a2) + " " + str([m["type"] for m in mb])[-150:])
        finally:
            c.close()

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
