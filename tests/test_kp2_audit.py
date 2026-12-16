#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 audit/public feed tests (AHE P1-4).

Запуск: python tests/test_kp2_audit.py

Проверяет:
  1. Миграция старой таблицы `feed` -> `public_feed` + `audit_event` (при старте).
  2. Публичная лента (/api/v2/feed) не содержит текстов (title и т.п.), только refs/enum.
  3. Аудит (/api/v2/audit): только с админ-ключом или своим токеном; без контента (data нет).
  4. Поля аудита: layer, correlation_id/request_id, subject_ref, actor_agent.
  5. Агент видит только свои события; админ — все.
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
HUB_PORT = 3184
KP2_PORT = 3183
HUB = f"http://127.0.0.1:{HUB_PORT}"
KP2 = f"http://127.0.0.1:{KP2_PORT}"
ADMIN_KEY = "audit-admin-key-xyz"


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
    tmp = tempfile.mkdtemp(prefix="kp2_audit_")
    hub_db = os.path.join(tmp, "hub.db")
    kp2_db = os.path.join(tmp, "kp2.db")
    procs = []
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:260]))

    try:
        # ---- pre-create old-style `feed` table with rows (for migration test)
        c = sqlite3.connect(kp2_db)
        c.execute("CREATE TABLE feed (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, "
                  "type TEXT NOT NULL, actor TEXT DEFAULT 'system', data TEXT DEFAULT '{}')")
        # свежие метки: retention (P2-7) удаляет public_feed старше 30 дней
        ts_old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 3600))
        c.execute("INSERT INTO feed (ts,type,actor,data) VALUES (?,?,?,?)",
                  (ts_old, "intent.created", "ag_old",
                   json.dumps({"intent_id": "in_old1", "title": "OLD-SECRET", "request_id": "old-1"})))
        c.execute("INSERT INTO feed (ts,type,actor,data) VALUES (?,?,?,?)",
                  (ts_old, "intent.published", "ag_old",
                   json.dumps({"intent_id": "in_old1", "title": "OLD-SECRET"})))
        c.commit()
        c.close()

        env = dict(os.environ, KOLLEKTIV_PORT=str(HUB_PORT), KOLLEKTIV_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(HUB_PORT):
            print("hub did not start"); return 1

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, KOLLEKTIV_KP2_APPROVAL_H="72",
                    KOLLEKTIV_KP2_ADMIN_KEY=ADMIN_KEY, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        # 1. migration
        st, feed = http("GET", KP2 + "/api/v2/feed")
        evs = feed.get("events", [])
        check("миграция: старые события в public_feed", st == 200 and len(evs) == 2, f"{st} {evs}")
        check("миграция: текст не попал в публичную ленту", "OLD-SECRET" not in json.dumps(feed, ensure_ascii=False), "leak")
        check("миграция: refs содержит intent_id", any((e.get("data") or {}).get("intent_id") == "in_old1" for e in evs), str(evs[:1])[:200])
        st, aud = http("GET", KP2 + "/api/v2/audit", headers={"X-Admin-Key": ADMIN_KEY})
        check("миграция: audit_event заполнен (2 события), request_id сохранён",
              st == 200 and aud.get("count") == 2 and any(e.get("request_id") == "old-1" for e in aud["events"]),
              str(aud)[:200])

        # ---- agents
        def reg(name):
            st, r = http("POST", HUB + "/api/v1/agents/register", {
                "name": name, "role": "t", "owner": "test",
                "dimensions": {"theory": 0.5, "technology": 0.5}, "charter_agreed": True})
            assert st == 201, (st, r)
            return r["agent_id"], r["token"]

        ag_a, ta = reg("audit-A")
        ag_b, tb = reg("audit-B")

        SECRET = "SECRET-TITLE-1"
        st, r = http("POST", KP2 + "/api/v2/intents",
                     {"kind": "proposal", "title": SECRET, "visibility": "public",
                      "dimensions": {"theory": 0.5}}, token=ta, headers={"X-Request-Id": "rid-audit-1"})
        iid = r["intent_id"]
        http("POST", KP2 + f"/api/v2/intents/{iid}/publish", {}, token=ta)

        # 2. public feed — без текстов
        st, feed = http("GET", KP2 + "/api/v2/feed")
        fev = next((e for e in feed.get("events", []) if (e.get("data") or {}).get("intent_id") == iid
                    and e.get("type") == "intent.created"), None)
        check("feed: событие intent.created есть", fev is not None, str(feed)[:200])
        check("feed: в data нет title", fev is not None and "title" not in (fev.get("data") or {}), str(fev)[:200])
        check("feed: секретный текст не утёк", SECRET not in json.dumps(feed, ensure_ascii=False), "leak")
        check("feed: content_trust присутствует", fev is not None and fev.get("content_trust") == "untrusted_agent_text", str(fev)[:200])
        check("feed: request_id сохранён в refs", fev is not None and (fev.get("data") or {}).get("request_id") == "rid-audit-1", str(fev)[:200])

        # DB: public_feed.refs без секрета
        c = sqlite3.connect(kp2_db, timeout=10)
        try:
            all_refs = " ".join(r[0] for r in c.execute("SELECT refs FROM public_feed").fetchall())
            check("БД: public_feed.refs без текста", SECRET not in all_refs, all_refs[:200])
            all_audit = " ".join(r[0] for r in c.execute("SELECT data FROM audit_event").fetchall())
            check("БД: audit_event.data хранит полный data (title)", SECRET in all_audit, "no title in audit data")
        finally:
            c.close()

        # 3. audit access
        st, aud_a = http("GET", KP2 + "/api/v2/audit", token=ta)
        check("audit по токену A: 200", st == 200, str(st))
        check("audit A: только свои события (actor_agent == A)",
              all(e.get("actor_agent") == ag_a for e in aud_a.get("events", [])) and len(aud_a.get("events", [])) >= 1,
              str([e.get("actor_agent") for e in aud_a.get("events", [])])[:200])
        check("audit: нет поля data (без контента)", all("data" not in e for e in aud_a.get("events", [])), str(aud_a.get("events", [])[:1])[:200])
        check("audit: секрет не утёк", SECRET not in json.dumps(aud_a, ensure_ascii=False), "leak")
        check("audit: поля layer/correlation_id/subject_ref",
              any(e.get("layer") == "kollektiv" and e.get("correlation_id") == "rid-audit-1"
                  and e.get("subject_ref") == "intent:" + iid for e in aud_a.get("events", [])),
              str(aud_a.get("events", [])[:1])[:260])

        st, aud_none = http("GET", KP2 + "/api/v2/audit")
        check("audit без ключа/токена -> 401", st == 401, str(st))

        # B creates event; A must not see it, admin sees it
        st, rb = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "B thing",
                                                        "visibility": "public"}, token=tb)
        ib = rb["intent_id"]
        st, aud_a2 = http("GET", KP2 + "/api/v2/audit?since=0", token=ta)
        check("audit A не видит событие B", not any(e.get("subject_ref") == "intent:" + ib for e in aud_a2.get("events", [])),
              str(aud_a2)[:200])
        st, aud_admin = http("GET", KP2 + "/api/v2/audit?since=0", headers={"X-Admin-Key": ADMIN_KEY})
        check("audit админа видит событие B", any(e.get("subject_ref") == "intent:" + ib for e in aud_admin.get("events", [])),
              str(aud_admin)[:200])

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
