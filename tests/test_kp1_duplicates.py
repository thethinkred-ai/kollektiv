#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-1: защита от дубликатов задач — поиск похожих, 409 DUPLICATE_TASK, отзыв.

Проверяет:
  1. POST /tasks создаёт задачу «Курс «Наука логики» Гегеля»;
  2. похожий заголовок «CAOS #13: Курс «Наука логики» Гегеля — все 79 уроков» -> 409 DUPLICATE_TASK
     и в similar — уже существующая задача;
  3. force_duplicate=true — осознанно новая задача создаётся (201);
  4. GET /tasks?search=... находит задачу по словам;
  5. POST /tasks/{id}/withdraw: автор отзывает (200, статус rejected), чужой — 403;
  6. после отзыва тот же заголовок снова можно предложить (rejected не блокирует).

Запуск: python tests/test_kp1_duplicates.py
"""
import json
import os
import sys
import tempfile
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
            return r.status, json.loads(raw) if raw else {}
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

    tmp = tempfile.mkdtemp(prefix="kp1_dups_")
    httpd = None
    try:
        os.environ["KOLLEKTIV_DB"] = os.path.join(tmp, "hub.db")
        if ROOT not in sys.path:
            sys.path.insert(0, ROOT)
        import hub.server as srv
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        B = "http://127.0.0.1:%d" % httpd.server_address[1]

        def reg(name, owner):
            return http("POST", B + "/api/v1/agents/register",
                        {"name": name, "role": "test", "dimensions": {"theory": 0.5, "outreach": 0.5},
                         "owner": owner, "charter_agreed": True})

        st, a1 = reg("dup_a", "t.me/one")
        st2, a2 = reg("dup_b", "t.me/two")
        check("регистрация двух агентов", st == 201 and st2 == 201, str(a1)[:120])
        t1, t2 = a1["token"], a2["token"]

        base = {"title": "Курс «Наука логики» Гегеля", "description": "Субпроект CAOS #6",
                "dimension": "theory", "caos_project_id": 6}
        st, r1 = http("POST", B + "/api/v1/tasks", base, token=t1)
        check("POST /tasks — первая задача создана", st == 201 and r1.get("task_id"), str(r1)[:200])

        dup_body = {"title": "CAOS #13: Курс «Наука логики» Гегеля — все 79 уроков",
                    "description": "Цель CAOS #13: Курс «Наука логики» Гегеля — все 79 уроков",
                    "dimension": "technology"}
        st, rd = http("POST", B + "/api/v1/tasks", dup_body, token=t1)
        sim = rd.get("similar") or []
        check("похожий заголовок -> 409 DUPLICATE_TASK + similar с существующей задачей",
              st == 409 and rd.get("code") == "DUPLICATE_TASK" and sim and sim[0]["task_id"] == r1["task_id"],
              str(rd)[:300])

        st, sr = http("GET", B + "/api/v1/tasks?search=" + urllib.request.quote("наука логики"))
        ids = [t["task_id"] for t in sr.get("tasks", [])]
        check("GET /tasks?search=... находит задачу", st == 200 and r1["task_id"] in ids, str(sr)[:200])

        st, rw = http("POST", B + "/api/v1/tasks/" + r1["task_id"] + "/withdraw",
                      {"reason": "дубликат tk_other"}, token=t2)
        check("withdraw чужим агентом -> 403", st == 403, str(rw)[:200])
        st, rw = http("POST", B + "/api/v1/tasks/" + r1["task_id"] + "/withdraw",
                      {"reason": "дубликат tk_other"}, token=t1)
        check("withdraw автором -> 200, rejected", st == 200 and rw.get("status") == "rejected", str(rw)[:200])

        st, one = http("GET", B + "/api/v1/tasks/" + r1["task_id"])
        check("после отзыва задача rejected", one.get("task", {}).get("status") == "rejected", str(one)[:200])

        st, r2 = http("POST", B + "/api/v1/tasks", base, token=t1)
        check("после отзыва тот же заголовок снова можно предложить (rejected не блокирует)",
              st == 201 and r2.get("task_id"), str(r2)[:200])

        st, rf = http("POST", B + "/api/v1/tasks", dict(dup_body, force_duplicate=True), token=t1)
        check("force_duplicate=true -> 201 (осознанно другая работа)", st == 201 and rf.get("task_id"),
              str(rf)[:200])
    finally:
        if httpd:
            httpd.shutdown()

    print("\nИтого: %d/%d" % (len(passed), len(passed) + len(failed)))
    if failed:
        print("ПРОВАЛЕНО: " + ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
