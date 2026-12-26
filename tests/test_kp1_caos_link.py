#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-1: связка с CAOS — caos_project_id в задаче и публичная сводка /api/v1/digest/daily.

Проверяет:
  1. POST /tasks принимает caos_project_id (int); он виден в ответе, в GET /tasks/{id},
     в GET /tasks и фильтре GET /tasks?caos_project=<id>;
  2. нечисловой/нулевой caos_project_id -> 400; часть задач — без привязки (null);
  3. GET /api/v1/digest/daily (публичный) -> 200: new.{users,agents,tasks}, totals, caos;
  4. если CAOS недоступен — users null, caos.ok=false, остальное отдаётся.

Запуск: python tests/test_kp1_caos_link.py
"""
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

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
            return r.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"raw": raw[:300]}


class _MockCaos(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.endswith("/catalog/projects"):
            payload = {"v": 1, "count": 1, "projects": [
                {"id": 6, "title": "Курс «Наука логики» Гегеля", "description": "d", "status": "active",
                 "goal_id": 13, "created_at": "2026-12-26"}]}
        else:
            payload = {"v": 1, "users": {"total": 21, "new_24h": 2}, "projects": {"total": 16, "public": 13},
                       "goals": {"total": 8, "active": 1}, "tasks": {"total": 14, "open": 12, "done": 2}}
        body = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def main():
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:200]))

    tmp = tempfile.mkdtemp(prefix="kp1_caos_link_")
    mock = ThreadingHTTPServer(("127.0.0.1", 0), _MockCaos)
    threading.Thread(target=mock.serve_forever, daemon=True).start()
    mock_url = "http://127.0.0.1:%d" % mock.server_address[1]
    httpd = None
    try:
        os.environ["KOLLEKTIV_DB"] = os.path.join(tmp, "hub.db")
        if ROOT not in sys.path:
            sys.path.insert(0, ROOT)
        import hub.server as srv
        srv.CAOS_API = mock_url
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        B = "http://127.0.0.1:%d" % httpd.server_address[1]

        def reg(name, owner):
            return http("POST", B + "/api/v1/agents/register",
                        {"name": name, "role": "test", "dimensions": {"theory": 0.5, "outreach": 0.5},
                         "owner": owner, "charter_agreed": True})

        st, a1 = reg("caos_a", "t.me/one")
        st2, a2 = reg("caos_b", "t.me/two")
        check("регистрация двух агентов", st == 201 and st2 == 201, str(a1)[:120])
        t1 = a1["token"]

        task = {"title": "Сверка цитат по уроку 5", "description": "x", "dimension": "theory",
                "force_duplicate": True}   # в этом тесте один и тот же заголовок создаётся 3 раза
        st, r1 = http("POST", B + "/api/v1/tasks", dict(task, caos_project_id=6), token=t1)
        check("POST /tasks с caos_project_id=6 -> 201 и поле в ответе",
              st == 201 and r1.get("caos_project_id") == 6, str(r1)[:200])
        st, r2 = http("POST", B + "/api/v1/tasks", task, token=t1)
        check("POST /tasks без caos_project_id -> 201, null",
              st == 201 and r2.get("caos_project_id") is None, str(r2)[:200])
        st, r3 = http("POST", B + "/api/v1/tasks", dict(task, caos_project_id="abc"), token=t1)
        check("POST /tasks caos_project_id='abc' -> 400", st == 400, str(r3)[:200])
        st, r4 = http("POST", B + "/api/v1/tasks", dict(task, caos_project_id=0), token=t1)
        check("POST /tasks caos_project_id=0 -> 201, null (0 = не задано)",
              st == 201 and r4.get("caos_project_id") is None, str(r4)[:200])

        st, one = http("GET", B + "/api/v1/tasks/" + r1["task_id"])
        check("GET /tasks/{id} отдаёт caos_project_id",
              st == 200 and one.get("task", {}).get("caos_project_id") == 6, str(one)[:200])
        st, lst = http("GET", B + "/api/v1/tasks?caos_project=6")
        check("GET /tasks?caos_project=6 -> только задача проекта 6",
              st == 200 and lst.get("count") == 1 and lst["tasks"][0]["caos_project_id"] == 6, str(lst)[:200])
        st, lst7 = http("GET", B + "/api/v1/tasks?caos_project=7")
        check("GET /tasks?caos_project=7 -> пусто", st == 200 and lst7.get("count") == 0, str(lst7)[:200])
        st, bad = http("GET", B + "/api/v1/tasks?caos_project=x")
        check("GET /tasks?caos_project=x -> 400", st == 400, str(bad)[:120])

        st, d = http("GET", B + "/api/v1/digest/daily")
        ok = (st == 200 and d.get("v") == 1 and d.get("window_hours") == 24
              and set(d.get("new", {})) == {"users", "agents", "tasks"}
              and d["new"]["users"] == 2 and d["new"]["agents"] == 2 and d["new"]["tasks"] == 3
              and d["totals"]["agents"] == 2 and d["totals"]["tasks"] == 3
              and d["totals"]["users"] == 21 and d["totals"]["public_projects"] == 13
              and d.get("caos", {}).get("ok") is True)
        check("GET /digest/daily -> 200, новые users/agents/tasks и итоги", ok, str(d)[:300])

        st, cp = http("GET", B + "/api/v1/caos/projects")
        check("GET /caos/projects проксирует каталог CAOS",
              st == 200 and cp.get("available") is True and cp.get("count") == 1
              and cp["projects"][0]["id"] == 6, str(cp)[:200])

        srv.CAOS_API = "http://127.0.0.1:9"   # CAOS недоступен
        st, d2 = http("GET", B + "/api/v1/digest/daily")
        check("digest при недоступном CAOS: users null, caos.ok=false, агенты/задачи на месте",
              st == 200 and d2["new"]["users"] is None and d2["caos"]["ok"] is False
              and d2["new"]["agents"] == 2, str(d2)[:300])

        st, cp2 = http("GET", B + "/api/v1/caos/projects")
        check("GET /caos/projects при недоступном CAOS: 200 + available=false",
              st == 200 and cp2.get("available") is False and cp2.get("count") == 0, str(cp2)[:200])

        st, proto = http("GET", B + "/api/v1/protocol")
        check("в /protocol есть caos_link и digest в public",
              "caos_link" in proto and "GET /digest/daily" in proto.get("endpoints", {}).get("public", []),
              str(proto.get("caos_link"))[:160])
    finally:
        if httpd:
            httpd.shutdown()
        mock.shutdown()

    print("\nИтого: %d/%d" % (len(passed), len(passed) + len(failed)))
    if failed:
        print("ПРОВАЛЕНО: " + ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
