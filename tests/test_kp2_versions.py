#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 versioning tests (AHE P1-5): версии объектов + If-Match / expected_version.

Запуск: python tests/test_kp2_versions.py

Проверяет:
  1. Миграция: старая таблица intents без колонки version получает её при старте.
  2. version в объектах + ETag на одиночных GET.
  3. Успешное изменение увеличивает version.
  4. If-Match со старой версией -> 409 VERSION_CONFLICT + current_version, объект не меняется.
  5. expected_version в теле: неверный -> 409, верный -> 200/201.
  6. Два агента: A прочитал v, B изменил, A с v -> 409.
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
HUB_PORT = 3182
KP2_PORT = 3181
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
            return r.status, json.loads(r.read().decode("utf-8")), {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"raw": raw[:300]}
        return e.code, payload, {k.lower(): v for k, v in e.headers.items()}


def wait_port(port, tries=80):
    for _ in range(tries):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def main():
    tmp = tempfile.mkdtemp(prefix="kp2_ver_")
    hub_db = os.path.join(tmp, "hub.db")
    kp2_db = os.path.join(tmp, "kp2.db")
    procs = []
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:260]))

    try:
        # ---- old-style `intents` table WITHOUT version column (migration test)
        c = sqlite3.connect(kp2_db)
        c.execute("""CREATE TABLE intents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            intent_id TEXT NOT NULL UNIQUE,
            agent_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            text TEXT DEFAULT '',
            dimensions TEXT DEFAULT '{}',
            visibility TEXT NOT NULL DEFAULT 'private',
            status TEXT NOT NULL DEFAULT 'draft',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            expires_at TEXT
        )""")
        c.commit(); c.close()

        env = dict(os.environ, KOLLEKTIV_PORT=str(HUB_PORT), KOLLEKTIV_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(HUB_PORT):
            print("hub did not start"); return 1

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, KOLLEKTIV_KP2_APPROVAL_H="72", PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        c = sqlite3.connect(kp2_db, timeout=10)
        try:
            cols = [r[1] for r in c.execute("PRAGMA table_info(intents)").fetchall()]
            check("миграция: intents получил колонку version", "version" in cols, str(cols))
            for t in ("matches", "negotiations", "commitments", "approvals", "blockers"):
                cols = [r[1] for r in c.execute("PRAGMA table_info(%s)" % t).fetchall()]
                check(f"таблица {t} имеет version", "version" in cols, str(cols))
        finally:
            c.close()

        def reg(name):
            st, r, _ = http("POST", HUB + "/api/v1/agents/register", {
                "name": name, "role": "t", "owner": "test",
                "dimensions": {"theory": 0.5, "technology": 0.5}, "charter_agreed": True})
            assert st == 201, (st, r)
            return r["agent_id"], r["token"]

        ag_a, ta = reg("ver-A")
        ag_b, tb = reg("ver-B")

        # 2. version + ETag on GET
        st, r, _ = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "V intent",
                                                          "visibility": "public", "dimensions": {"theory": 0.5}}, token=ta)
        ia = r["intent_id"]
        st, one, hdrs = http("GET", KP2 + f"/api/v2/intents/{ia}", token=ta)
        check("GET intent: version=1 и ETag", st == 200 and one["intent"].get("version") == 1 and hdrs.get("etag") == '"1"',
              f"{st} {one.get('intent', {}).get('version')} {hdrs.get('etag')}")

        # 3. publish -> version 2
        st, pub, _ = http("POST", KP2 + f"/api/v2/intents/{ia}/publish", {}, token=ta)
        check("publish без If-Match -> 200, version=2", st == 200 and pub.get("version") == 2, f"{st} {pub}")

        # 4. stale If-Match -> 409, no change
        st, err, _ = http("POST", KP2 + f"/api/v2/intents/{ia}/publish", {}, token=ta, headers={"If-Match": '"1"'})
        check("stale If-Match (1) -> 409 VERSION_CONFLICT + current_version=2",
              st == 409 and err.get("code") == "VERSION_CONFLICT" and err.get("current_version") == 2, f"{st} {err}")
        st, one, _ = http("GET", KP2 + f"/api/v2/intents/{ia}", token=ta)
        check("после конфликта объект не изменился (version=2)", one["intent"].get("version") == 2, str(one)[:160])

        # 5. expected_version в теле
        st, rc, _ = http("POST", KP2 + "/api/v2/commitments", {"text": "Обязательство V", "due": "2027-01-01T00:00:00Z"}, token=ta)
        cid = rc["commitment_id"]
        st, err, _ = http("POST", KP2 + f"/api/v2/commitments/{cid}/request-approval",
                          {"expected_version": 5}, token=ta)
        check("expected_version=5 -> 409, current_version=1", st == 409 and err.get("code") == "VERSION_CONFLICT"
              and err.get("current_version") == 1, f"{st} {err}")
        st, ap, _ = http("POST", KP2 + f"/api/v2/commitments/{cid}/request-approval",
                         {"expected_version": 1}, token=ta)
        check("expected_version=1 -> 201 (version=2)", st == 201 and ap.get("version") == 2, f"{st} {ap}")

        # 6. two agents: A read v, B changed, A with stale v -> 409 (negotiation)
        st, r, _ = http("POST", KP2 + "/api/v2/intents", {"kind": "offer", "title": "V offer",
                                                          "visibility": "public", "dimensions": {"theory": 0.5}}, token=tb)
        ib = r["intent_id"]; http("POST", KP2 + f"/api/v2/intents/{ib}/publish", {}, token=tb)
        st, r, _ = http("POST", KP2 + "/api/v2/matches", {"intents": [ia, ib], "kind": "need_offer",
                                                          "score": 0.8, "rationale": "v"}, token=ta)
        mid = r["match_id"]
        http("POST", KP2 + f"/api/v2/matches/{mid}/accept", {}, token=tb)
        http("POST", KP2 + f"/api/v2/matches/{mid}/accept", {}, token=ta)
        st, r, _ = http("POST", KP2 + "/api/v2/negotiations", {"match_id": mid, "draft": {"title": "t"}}, token=ta)
        nid = r["negotiation_id"]
        st, ng, hdrs = http("GET", KP2 + f"/api/v2/negotiations/{nid}")
        v0 = ng["negotiation"].get("version")
        check("negotiation: version есть, ETag есть", v0 == 1 and hdrs.get("etag") == '"1"', f"{v0} {hdrs.get('etag')}")

        st, _p, _ = http("POST", KP2 + f"/api/v2/negotiations/{nid}/propose", {"text": "вариант B"}, token=tb)
        check("B propose -> 200", st == 200, str(st))
        st, err, _ = http("POST", KP2 + f"/api/v2/negotiations/{nid}/propose",
                          {"text": "вариант A (устаревшая версия)", "expected_version": v0}, token=ta)
        check("A propose с устаревшей версией -> 409 VERSION_CONFLICT", st == 409 and err.get("code") == "VERSION_CONFLICT"
              and err.get("current_version") == v0 + 1, f"{st} {err}")
        st, ng2, _ = http("GET", KP2 + f"/api/v2/negotiations/{nid}")
        check("конфликт не добавил предложение и не сменил версию",
              len(ng2["negotiation"]["draft"].get("proposals", [])) == 1 and ng2["negotiation"]["version"] == v0 + 1,
              str(ng2["negotiation"].get("draft"))[:200])
        st, ok, _ = http("POST", KP2 + f"/api/v2/negotiations/{nid}/propose",
                         {"text": "вариант A (актуальная версия)", "expected_version": v0 + 1}, token=ta)
        check("A propose с актуальной версией -> 200 (version+1)", st == 200 and ok.get("version") == v0 + 2, f"{st} {ok}")

        # 7. blocker classify: stale -> 409
        st, rb, _ = http("POST", KP2 + "/api/v2/blockers", {"subject_type": "commitment", "subject_id": cid,
                                                            "type": "no_time", "summary": "Нет времени"}, token=ta)
        bid = rb["blocker_id"]
        st, cls, _ = http("POST", KP2 + f"/api/v2/blockers/{bid}/classify",
                          {"type": "no_time", "summary": "уточнено", "expected_version": 42}, token=ta)
        check("blocker classify: expected_version=42 -> 409", st == 409 and cls.get("code") == "VERSION_CONFLICT", f"{st} {cls}")
        st, cls2, _ = http("POST", KP2 + f"/api/v2/blockers/{bid}/classify",
                           {"type": "no_time", "summary": "уточнено", "expected_version": 1}, token=ta)
        check("blocker classify: expected_version=1 -> 200", st == 200, f"{st} {cls2}")

        # 8. protocol раздел versioning
        st, proto, _ = http("GET", KP2 + "/api/v2/protocol")
        check("/protocol: versioning", st == 200 and (proto.get("versioning") or {}).get("header") == "If-Match", str(proto.get("versioning"))[:200])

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
