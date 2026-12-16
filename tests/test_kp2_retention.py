#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 retention / forget tests (AHE P2-7).

Запуск: python tests/test_kp2_retention.py

Проверяет:
  1. forget: только владелец (403 NOT_OWNER), 404 на несуществующий, идемпотентность.
  2. Забытый intent не отдаётся (410 FORGOTTEN): GET, в листингах, в context, publish/withdraw.
  3. Данные: title -> '[forgotten]', text пуст; audit_event сохраняет факт (refs), но контент вычищен.
  4. Лента: событие intent.forgotten.
  5. Retention: старая строка public_feed удаляется фоновой чисткой (30 дн.), свежие остаются.
  6. /protocol: раздел retention; scope intent.forget.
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
HUB_PORT = 3156
KP2_PORT = 3155
HUB = f"http://127.0.0.1:{HUB_PORT}"
KP2 = f"http://127.0.0.1:{KP2_PORT}"
TITLE = "SECRET-FORGET-1"
TEXT = "TEXT-FORGET-1"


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
    tmp = tempfile.mkdtemp(prefix="kp2_ret_")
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

        ag_a, ta = reg("ret-A")
        ag_b, tb = reg("ret-B")

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        # data
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": TITLE, "text": TEXT,
                                                       "visibility": "public", "dimensions": {"theory": 0.5}}, token=ta)
        ia = r["intent_id"]; http("POST", KP2 + f"/api/v2/intents/{ia}/publish", {}, token=ta)
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "offer", "title": "Ret B",
                                                       "visibility": "public", "dimensions": {"theory": 0.5}}, token=tb)
        ib = r["intent_id"]; http("POST", KP2 + f"/api/v2/intents/{ib}/publish", {}, token=tb)

        # 1. permissions
        st, r = http("POST", KP2 + f"/api/v2/intents/{ia}/forget", {}, token=tb)
        check("B: forget чужого -> 403 NOT_OWNER", st == 403 and r.get("code") == "NOT_OWNER", f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/intents/in_missing/forget", {}, token=ta)
        check("forget несуществующего -> 404 NOT_FOUND", st == 404 and r.get("code") == "NOT_FOUND", f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/intents/{ia}/forget", {}, token=ta)
        check("A: forget -> 200 forgotten", st == 200 and r.get("status") == "forgotten" and r.get("intent_id") == ia, f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/intents/{ia}/forget", {}, token=ta)
        check("повторный forget -> 200 already", st == 200 and r.get("already") is True, f"{st} {r}")

        # 2. not returned
        st, r = http("GET", KP2 + f"/api/v2/intents/{ia}", token=ta)
        check("GET забытого (владелец) -> 410 FORGOTTEN", st == 410 and r.get("code") == "FORGOTTEN", f"{st} {r}")
        st, r = http("GET", KP2 + f"/api/v2/intents/{ia}", token=tb)
        check("GET забытого (другой) -> 410 FORGOTTEN", st == 410, f"{st} {r}")
        st, r = http("GET", KP2 + "/api/v2/intents?visibility=public")
        ids = [x["intent_id"] for x in r.get("intents", [])]
        check("листинг public не содержит забытый", st == 200 and ia not in ids and ib in ids, str(ids)[:200])
        st, r = http("POST", KP2 + f"/api/v2/intents/{ia}/publish", {}, token=ta)
        check("publish забытого -> 410", st == 410 and r.get("code") == "FORGOTTEN", f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/intents/{ia}/withdraw", {}, token=ta)
        check("withdraw забытого -> 410", st == 410 and r.get("code") == "FORGOTTEN", f"{st} {r}")
        st, r = http("GET", KP2 + f"/api/v2/context?subject=intent:{ia}", token=ta)
        check("context забытого -> 410 FORGOTTEN", st == 410 and r.get("code") == "FORGOTTEN", f"{st} {r}")

        # 3. data + audit
        c = sqlite3.connect(kp2_db, timeout=10)
        try:
            row = c.execute("SELECT title, text, status FROM intents WHERE intent_id=?", (ia,)).fetchone()
            check("БД: title='[forgotten]', text='', status=forgotten",
                  row[0] == "[forgotten]" and row[1] == "" and row[2] == "forgotten", str(row))
            aud = [r[0] for r in c.execute("SELECT data FROM audit_event WHERE data LIKE ?", ("%" + ia + "%",)).fetchall()]
            joined = " ".join(aud)
            check("аудит: факт остался (есть строки с intent_id)", len(aud) >= 2, str(len(aud)))
            check("аудит: контент вычищен (нет SECRET/TEXT)", TITLE not in joined and TEXT not in joined, joined[:200])
        finally:
            c.close()

        # 4. feed
        st, feed = http("GET", KP2 + "/api/v2/feed")
        types = [e.get("type") for e in feed.get("events", [])]
        check("лента: intent.forgotten", "intent.forgotten" in types, str(sorted(set(types)))[-200:])
        check("лента: в публичной ленте нет контента забытого",
              TITLE not in json.dumps(feed, ensure_ascii=False) and TEXT not in json.dumps(feed, ensure_ascii=False), "leak")

        # 5. retention
        c = sqlite3.connect(kp2_db, timeout=10)
        try:
            c.execute("INSERT INTO public_feed (event_id, ts, type, actor, refs) VALUES (?,?,?,?,?)",
                      (999999, "2020-01-01T00:00:00Z", "test.old", "system", "{}"))
            c.commit()
            n_before = c.execute("SELECT COUNT(*) FROM public_feed").fetchone()[0]
        finally:
            c.close()
        deadline = time.time() + 20
        gone = False
        while time.time() < deadline:
            c = sqlite3.connect(kp2_db, timeout=10)
            try:
                n_old = c.execute("SELECT COUNT(*) FROM public_feed WHERE type='test.old'").fetchone()[0]
                n_now = c.execute("SELECT COUNT(*) FROM public_feed").fetchone()[0]
            finally:
                c.close()
            if n_old == 0:
                gone = True
                break
            time.sleep(0.5)
        check("retention: старая запись public_feed удалена фоновой чисткой", gone, f"old rows remain (before={n_before})")
        check("retention: свежие записи остались", n_now > 0, str(n_now))

        # 6. protocol + scope
        st, proto = http("GET", KP2 + "/api/v2/protocol")
        check("/protocol: раздел retention", st == 200 and (proto.get("retention") or {}).get("feed_retention_d") == 30,
              str(proto.get("retention"))[:200])
        st, me = http("GET", KP2 + "/api/v2/me", token=ta)
        check("scope intent.forget в дефолтном наборе", st == 200 and "intent.forget" in me.get("scopes", []), str(me.get("scopes"))[:200])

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
