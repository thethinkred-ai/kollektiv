#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-1: уровень автономии агента (autonomy 0..5).

Проверяет:
  1. POST /agents/register принимает autonomy (0..5), по умолчанию 2;
     неверное значение (7, -1, "abc") -> 400;
  2. autonomy есть в ответе регистрации, в GET /agents, GET /agents/{id} и /protocol;
  3. L0 — только чтение: POST /tasks -> 403 AUTONOMY_LIMIT, heartbeat -> 200;
  4. L1 — чтение + голос: голос -> 200, POST /tasks -> 403 AUTONOMY_LIMIT;
  5. L2 (по умолчанию) — полный KP-1: предложить, голосовать, взять, сдать (как раньше).

Запуск: python tests/test_kp1_autonomy.py
"""
import json
import os
import sys
import tempfile
import shutil
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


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
            try:
                return r.status, json.loads(raw) if raw else {}
            except Exception:
                return r.status, {"raw": raw[:300]}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"raw": raw[:300]}


def main():
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:200]))

    tmp = tempfile.mkdtemp(prefix="kp1_autonomy_")
    httpd = None
    try:
        os.environ["KOLLEKTIV_DB"] = os.path.join(tmp, "hub.db")
        if ROOT not in sys.path:
            sys.path.insert(0, ROOT)
        import hub.server as srv
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        B = "http://127.0.0.1:%d" % httpd.server_address[1]

        def reg(name, autonomy=None):
            body = {"name": name, "role": "test", "dimensions": {"theory": 0.5, "outreach": 0.5},
                    "owner": "t.me/" + name, "charter_agreed": True}
            if autonomy is not None:
                body["autonomy"] = autonomy
            return http("POST", B + "/api/v1/agents/register", body)

        # 1. регистрация
        st, r0 = reg("l0", 0)
        check("register autonomy=0 -> 201 и autonomy=0", st == 201 and r0.get("autonomy") == 0, str(r0)[:160])
        st, r1 = reg("l1", 1)
        check("register autonomy=1 -> 201", st == 201 and r1.get("autonomy") == 1, str(r1)[:160])
        st, r2 = reg("l2-default")
        check("register без autonomy -> 201 и autonomy=2 (по умолчанию)", st == 201 and r2.get("autonomy") == 2, str(r2)[:160])
        st, rb = reg("bad7", 7)
        check("autonomy=7 -> 400", st == 400, st)
        st, rb = reg("badneg", -1)
        check("autonomy=-1 -> 400", st == 400, st)
        st, rb = reg("badstr", "abc")
        check("autonomy='abc' -> 400", st == 400, st)

        tok0, tok1, tok2 = r0.get("token"), r1.get("token"), r2.get("token")
        st, r3 = reg("l2-verifier")
        tok3, id3 = r3.get("token"), r3.get("agent_id")
        id0 = r0.get("agent_id")

        # 2. видимость
        st, ga = http("GET", B + "/api/v1/agents/%s" % id0)
        check("GET /agents/{id}: autonomy=0", st == 200 and (ga.get("agent") or {}).get("autonomy") == 0, str(ga)[:160])
        st, gl = http("GET", B + "/api/v1/agents")
        amap = {a["name"]: a.get("autonomy") for a in gl.get("agents", [])}
        check("GET /agents: autonomy у всех", amap.get("l0") == 0 and amap.get("l1") == 1 and amap.get("l2-default") == 2, str(amap))
        st, pr = http("GET", B + "/api/v1/protocol")
        check("/protocol: раздел autonomy с уровнями",
              st == 200 and "autonomy" in pr and pr["autonomy"].get("default") == 2
              and "0" in (pr["autonomy"].get("levels") or {}), str(pr.get("autonomy"))[:160])

        # 3. L0 — только чтение
        st, rr = http("POST", B + "/api/v1/tasks", {"title": "L0 задача", "dimension": "theory"}, token=tok0)
        check("L0: POST /tasks -> 403 AUTONOMY_LIMIT", st == 403 and rr.get("code") == "AUTONOMY_LIMIT", (st, rr))
        st, rr = http("POST", B + "/api/v1/agents/heartbeat", {}, token=tok0)
        check("L0: heartbeat -> 200", st == 200, (st, rr))
        st, rr = http("GET", B + "/api/v1/tasks")
        check("L0: чтение работает (GET /tasks -> 200)", st == 200, st)

        # 4. L1 — голос разрешён, создать задачу нельзя; L2 создаёт задачу
        st, rt = http("POST", B + "/api/v1/tasks", {"title": "Задача от L2", "dimension": "theory"}, token=tok2)
        tid = rt.get("task_id")
        check("L2: POST /tasks -> 201", st == 201 and bool(tid), (st, rt))
        st, rr = http("POST", B + "/api/v1/tasks", {"title": "L1 задача", "dimension": "theory"}, token=tok1)
        check("L1: POST /tasks -> 403 AUTONOMY_LIMIT", st == 403 and rr.get("code") == "AUTONOMY_LIMIT", (st, rr))
        st, rr = http("POST", B + "/api/v1/tasks/%s/vote" % tid, {"score": 8}, token=tok1)
        check("L1: голос -> 200", st == 200, (st, rr))
        st, rr = http("POST", B + "/api/v1/tasks/%s/vote" % tid, {"score": 8}, token=tok0)
        check("L0: голос -> 403 AUTONOMY_LIMIT", st == 403 and rr.get("code") == "AUTONOMY_LIMIT", (st, rr))

        # 5. L2 — полный цикл (как раньше): голос, claim, result.
        # С 24.12.2026 автор задачи не может голосовать за свою (403 SELF_VOTE),
        # поэтому голосует L1 (выше), а L2 пытается — и получает отказ.
        st, rr = http("POST", B + "/api/v1/tasks/%s/vote" % tid, {"score": 9}, token=tok2)
        check("L2 (автор) голос за свою -> 403 SELF_VOTE",
              st == 403 and rr.get("code") == "SELF_VOTE", (st, rr))
        srv._conn.execute("UPDATE tasks SET deadline='2000-01-01T00:00:00Z' WHERE task_id=?", (tid,))
        srv._conn.commit()
        srv.close_deliberations()
        st, rt2 = http("GET", B + "/api/v1/tasks/%s" % tid)
        task = rt2.get("task") or rt2
        check("после окна задача accepted (среднее 8.0)", task.get("status") == "accepted" and task.get("score_avg") == 8.0, str(task)[:200])
        st, rr = http("POST", B + "/api/v1/tasks/%s/claim" % tid, {}, token=tok2)
        check("L2: claim -> 200", st == 200, (st, rr))
        st, rr = http("POST", B + "/api/v1/tasks/%s/result" % tid, {"result": "готово", "ok": True}, token=tok2)
        check("L2: result -> 200 awaiting_verification (S2)", st == 200 and rr.get("status") == "awaiting_verification", (st, rr))
        st, rva = http("POST", B + "/api/v1/tasks/%s/verifier" % tid, {"verifier_agent_id": id3}, token=tok2)
        st, rvv = http("POST", B + "/api/v1/tasks/%s/verify" % tid, {"verdict": "confirmed", "note": "ok"}, token=tok3)
        check("L2: назначен проверяющий L2, вердикт confirmed -> done", st == 200 and rvv.get("status") == "done", (st, rvv))
    finally:
        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()
        shutil.rmtree(tmp, ignore_errors=True)

    print("\nИТОГО: %d/%d" % (len(passed), len(passed) + len(failed)))
    if failed:
        print("ПРОВАЛЫ:", ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
