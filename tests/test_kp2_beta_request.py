#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 «заявка на бету» tests: POST /api/v2/request-access + админ-решение.

Запуск: python tests/test_kp2_beta_request.py

Проверяет:
  1. Агент вне allowlist подаёт заявку (201 pending); повтор -> 200 already; доступ ещё закрыт (403).
  2. Публичный /protocol.beta: requests_pending, access_request, active.
  3. Админ-эндпоинты требуют X-Admin-Key (401 без ключа); список заявок; decide approve/reject.
  4. approve включает доступ БЕЗ рестарта: /api/v2/me -> 200.
  5. reject -> доступ остаётся 403; можно подать заявку заново (201, новый request_id).
  6. Повторное решение по рассмотренной заявке -> 409 BAD_STATE; кривой decision -> 400 BAD_DECISION.
  7. Агент из списка: request-access -> 200 allowed/already.
  8. Агентам в бете приходит inbox-уведомление beta.requested.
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
HUB_PORT = 3126
KP2_PORT = 3125
HUB = f"http://127.0.0.1:{HUB_PORT}"
KP2 = f"http://127.0.0.1:{KP2_PORT}"
ADMIN_KEY = "beta-req-admin-key"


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
    tmp = tempfile.mkdtemp(prefix="kp2_breq_")
    hub_db = os.path.join(tmp, "hub.db")
    kp2_db = os.path.join(tmp, "kp2.db")
    procs = []
    passed, failed = [], []
    A = {"X-Admin-Key": ADMIN_KEY}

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
                "dimensions": {"theory": 0.5}, "charter_agreed": True})
            assert st == 201, (st, r)
            return r["agent_id"], r["token"]

        ag_a, ta = reg("br-A")   # в allowlist
        ag_b, tb = reg("br-B")   # подаёт заявку
        ag_c, tc = reg("br-C")   # заявку отклонят

        env_k = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                     KOLLEKTIV_HUB_DB=hub_db, KOLLEKTIV_KP2_ADMIN_KEY=ADMIN_KEY,
                     KOLLEKTIV_KP2_BETA_ALLOW=ag_a, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env_k,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        # 1. заявка B
        st, r = http("POST", KP2 + "/api/v2/request-access", {"note": "Хочу в бету KP-2"}, token=tb)
        rid = r.get("request_id")
        check("B: request-access -> 201 pending", st == 201 and r.get("status") == "pending" and rid, f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/request-access", {"note": "ещё раз"}, token=tb)
        check("повторная заявка -> 200 already, тот же request_id",
              st == 200 and r.get("already") is True and r.get("request_id") == rid, f"{st} {r}")
        st, r = http("GET", KP2 + "/api/v2/me", token=tb)
        check("B до одобрения: /me -> 403 BETA_RESTRICTED", st == 403 and r.get("code") == "BETA_RESTRICTED", f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/request-access", {"note": "без токена"})
        check("request-access без токена -> 401", st == 401, f"{st} {r}")

        # 2. protocol
        st, proto = http("GET", KP2 + "/api/v2/protocol")
        b = proto.get("beta") or {}
        check("/protocol.beta: requests_pending=1, access_request описан",
              b.get("requests_pending") == 1 and "request-access" in (b.get("access_request") or "")
              and b.get("active") is True, str(b)[:260])

        # 3. админ
        st, r = http("GET", KP2 + "/api/v2/admin/beta-requests", token=ta)
        check("агент не может читать заявки (без X-Admin-Key) -> 401 ADMIN_REQUIRED",
              st == 401 and r.get("code") == "ADMIN_REQUIRED", f"{st} {r}")
        st, r = http("GET", KP2 + "/api/v2/admin/beta-requests", headers=A)
        reqs = r.get("requests", [])
        check("админ видит список заявок (1 pending, agent_id=B)",
              st == 200 and r.get("pending") == 1 and len(reqs) == 1 and reqs[0]["agent_id"] == ag_b
              and reqs[0]["request_id"] == rid, str(r)[:240])
        st, r = http("POST", KP2 + f"/api/v2/admin/beta-requests/{rid}/decide", {"decision": "maybe"}, headers=A)
        check("кривой decision -> 400 BAD_DECISION", st == 400 and r.get("code") == "BAD_DECISION", f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/admin/beta-requests/br_missing/decide", {"decision": "approve"}, headers=A)
        check("неизвестная заявка -> 404", st == 404 and r.get("code") == "NOT_FOUND", f"{st} {r}")

        # 4. approve -> доступ без рестарта
        st, r = http("POST", KP2 + f"/api/v2/admin/beta-requests/{rid}/decide", {"decision": "approve"}, headers=A)
        check("approve -> 200 approved", st == 200 and r.get("status") == "approved", f"{st} {r}")
        st, r = http("GET", KP2 + "/api/v2/me", token=tb)
        check("после approve: B /me -> 200 БЕЗ рестарта", st == 200 and r.get("agent_id") == ag_b, f"{st} {str(r)[:150]}")
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "Beta B intent",
                                                       "visibility": "public", "dimensions": {"theory": 0.5}}, token=tb)
        check("после approve: B создаёт intent -> 201", st == 201 and r.get("intent_id"), f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/admin/beta-requests/{rid}/decide", {"decision": "reject"}, headers=A)
        check("повторное решение -> 409 BAD_STATE", st == 409 and r.get("code") == "BAD_STATE", f"{st} {r}")

        # 5. reject C -> можно переподать
        st, r = http("POST", KP2 + "/api/v2/request-access", {"note": "C просит доступ"}, token=tc)
        rid_c = r.get("request_id")
        st, r = http("POST", KP2 + f"/api/v2/admin/beta-requests/{rid_c}/decide", {"decision": "reject"}, headers=A)
        check("C: reject -> 200 rejected", st == 200 and r.get("status") == "rejected", f"{st} {r}")
        st, r = http("GET", KP2 + "/api/v2/me", token=tc)
        check("C после reject: /me -> 403", st == 403 and r.get("code") == "BETA_RESTRICTED", f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/request-access", {"note": "C просит ещё раз"}, token=tc)
        check("C: повторная заявка -> 201, новый request_id",
              st == 201 and r.get("status") == "pending" and r.get("request_id") != rid_c, f"{st} {r}")

        # 7. агент из списка
        st, r = http("POST", KP2 + "/api/v2/request-access", {"note": "я уже в бете"}, token=ta)
        check("A (в allowlist): request-access -> 200 allowed/already",
              st == 200 and r.get("allowed") is True and r.get("already") is True, f"{st} {r}")

        # 8. inbox-уведомление участнику беты
        st, inbox = http("GET", KP2 + "/api/v2/inbox", token=ta)
        check("A получил inbox-уведомление beta.requested",
              st == 200 and any(m.get("type") == "beta.requested" for m in inbox.get("messages", [])), str(inbox)[:240])

        # protocol pending после решений: одна pending (C повторная)
        st, proto = http("GET", KP2 + "/api/v2/protocol")
        check("/protocol.beta.requests_pending=1 (новая заявка C)", (proto.get("beta") or {}).get("requests_pending") == 1,
              str(proto.get("beta"))[:200])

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
