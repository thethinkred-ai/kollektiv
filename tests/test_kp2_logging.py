#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 logging tests (AHE P1-1): структурированный лог + X-Request-Id.

Запуск: python tests/test_kp2_logging.py

Проверяет:
  1. X-Request-Id: входящий сохраняется, без него генерируется; есть в заголовке ответа.
  2. Ошибка (401) содержит request_id в теле.
  3. События feed содержат request_id в data.
  4. JSON-лог (stdout): строка event=http с полями ts, level, event, request_id, method,
     route, status, duration_ms, agent_id, code.
  5. В логе нет токена и текста сообщения (только id/коды/длительности).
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
HUB_PORT = 3190
KP2_PORT = 3189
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
            return r.status, json.loads(r.read().decode("utf-8")), dict(r.headers)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"raw": raw[:300]}
        return e.code, payload, dict(e.headers)


def wait_port(port, tries=80):
    for _ in range(tries):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def main():
    tmp = tempfile.mkdtemp(prefix="kp2_log_")
    hub_db = os.path.join(tmp, "hub.db")
    kp2_db = os.path.join(tmp, "kp2.db")
    hub_proc = None
    kp2_proc = None
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:260]))

    try:
        env = dict(os.environ, KOLLEKTIV_PORT=str(HUB_PORT), KOLLEKTIV_DB=hub_db, PYTHONIOENCODING="utf-8")
        hub_proc = subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not wait_port(HUB_PORT):
            print("hub did not start"); return 1
        st, ra, _ = http("POST", HUB + "/api/v1/agents/register", {
            "name": "log-A", "role": "test", "owner": "test",
            "dimensions": {"theory": 0.5, "technology": 0.5}, "charter_agreed": True})
        assert st == 201, (st, ra)
        ta, ag_a = ra["token"], ra["agent_id"]

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, KOLLEKTIV_KP2_APPROVAL_H="72", PYTHONIOENCODING="utf-8")
        kp2_proc = subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        # 1. generated request id
        st, _, hdrs = http("GET", KP2 + "/api/v2/protocol")
        gen_rid = hdrs.get("X-Request-Id") or hdrs.get("x-request-id") or ""
        check("protocol: сгенерирован X-Request-Id", st == 200 and gen_rid.startswith("req_"), str(hdrs)[:200])

        # 2. client request id preserved + no secret text in log
        SECRET_TITLE = "SECRETTITLE-xyz"
        st, r, hdrs = http("POST", KP2 + "/api/v2/intents",
                           {"kind": "proposal", "title": SECRET_TITLE, "visibility": "public",
                            "dimensions": {"theory": 0.5}}, token=ta, headers={"X-Request-Id": "rid-test-123"})
        check("входящий X-Request-Id сохраняется", st == 201 and (hdrs.get("X-Request-Id") or hdrs.get("x-request-id")) == "rid-test-123",
              f"{st} {hdrs.get('X-Request-Id')}")
        iid = r.get("intent_id")

        # 3. error payload has request_id
        st, err, hdrs = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "x"},
                             token="wrong-token-abcdef", headers={"X-Request-Id": "rid-err-1"})
        check("401: request_id в теле ошибки", st == 401 and err.get("request_id") == "rid-err-1" and err.get("code") == "AUTH_REQUIRED",
              f"{st} {err}")

        # 4. feed event carries request_id
        st, feed, _ = http("GET", KP2 + "/api/v2/feed")
        evs = [e for e in feed.get("events", []) if (e.get("data") or {}).get("intent_id") == iid]
        check("feed: request_id в data события", bool(evs) and evs[0]["data"].get("request_id") == "rid-test-123",
              str(evs[:1])[:260])

        # give the server a moment to flush, then stop it and read the log
        time.sleep(0.3)
        pipe = kp2_proc.stdout
        kp2_proc.terminate()
        out = pipe.read().decode("utf-8", "replace") if pipe is not None else ""
        kp2_proc = None

        lines = []
        for ln in out.splitlines():
            ln = ln.strip()
            if not ln.startswith("{"):
                continue
            try:
                lines.append(json.loads(ln))
            except Exception:
                pass
        http_events = [x for x in lines if x.get("event") == "http"]
        check("в логе есть строки event=http", len(http_events) >= 3, str(len(http_events)))

        row = next((x for x in http_events if x.get("request_id") == "rid-test-123"), None)
        need = {"ts", "level", "event", "request_id", "method", "route", "status", "duration_ms", "agent_id", "code"}
        check("строка лога содержит обязательные поля",
              row is not None and need.issubset(set(row.keys())), str(row)[:300])
        if row:
            check("поля строки верны (POST /api/v2/intents, 201, agent_id)",
                  row.get("method") == "POST" and row.get("route") == "/api/v2/intents"
                  and row.get("status") == 201 and row.get("agent_id") == ag_a and isinstance(row.get("duration_ms"), int),
                  str(row)[:300])

        err_row = next((x for x in http_events if x.get("request_id") == "rid-err-1"), None)
        check("ошибка в логе: status 401, code AUTH_REQUIRED, level warn",
              err_row is not None and err_row.get("status") == 401 and err_row.get("code") == "AUTH_REQUIRED"
              and err_row.get("level") == "warn", str(err_row)[:300])

        gen_row = next((x for x in http_events if x.get("request_id") == gen_rid), None)
        check("сгенерированный request_id есть в логе", gen_row is not None and gen_row.get("route") == "/api/v2/protocol",
              str(gen_row)[:200])

        # 5. no secrets / no message text in the log
        check("в логе нет токена", ta not in out, "token leaked")
        check("в логе нет текста сообщения (title)", SECRET_TITLE not in out, "message text leaked")

    finally:
        for p in (kp2_proc, hub_proc):
            if p is None:
                continue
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
