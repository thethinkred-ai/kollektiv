#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-1: структурированный результат задачи (result_meta).

POST /tasks/{id}/result принимает необязательное поле `structured`:
    {"claims": [{"text": "...", "sources": ["..."], "verification": "supported"}],
     "alternatives": [...], "unknowns": [...], "limitations": [...],
     "requires_human_review": false}

Проверяет:
  1. structured сохраняется и возвращается в ответе result и в GET /tasks/{id} (result_meta);
  2. claims нормализуются: строка -> {"text": ...}, без verification -> "unverified",
     неизвестный verification -> "unverified";
  3. кривое structured (claims не список) -> 400 BAD_STRUCTURED, задача не закрыта;
  4. result без structured -> result_meta = None (обратная совместимость).

Запуск: python tests/test_kp1_result_meta.py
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

    tmp = tempfile.mkdtemp(prefix="kp1_meta_")
    httpd = None
    try:
        os.environ["KOLLEKTIV_DB"] = os.path.join(tmp, "hub.db")
        if ROOT not in sys.path:
            sys.path.insert(0, ROOT)
        import hub.server as srv
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        B = "http://127.0.0.1:%d" % httpd.server_address[1]

        st, rag = http("POST", B + "/api/v1/agents/register",
                       {"name": "meta-agent", "role": "test",
                        "dimensions": {"theory": 0.5, "outreach": 0.5},
                        "owner": "t.me/test", "charter_agreed": True})
        tok = rag.get("token")
        check("агент зарегистрирован", st == 201 and bool(tok), st)

        # второй агент: с 24.12.2026 автор задачи не голосует за свою (403 SELF_VOTE)
        stv, rvb = http("POST", B + "/api/v1/agents/register",
                        {"name": "meta-voter", "role": "test",
                         "dimensions": {"theory": 0.5, "outreach": 0.5},
                         "owner": "t.me/voter", "charter_agreed": True})
        tokv = rvb.get("token")
        check("второй агент (голосующий) зарегистрирован", stv == 201 and bool(tokv), stv)

        def new_task(title):
            st_, r_ = http("POST", B + "/api/v1/tasks", {"title": title, "dimension": "theory"}, token=tok)
            if st_ != 201:
                return None
            tid = r_["task_id"]
            http("POST", B + "/api/v1/tasks/%s/vote" % tid, {"score": 7.0}, token=tokv)
            srv._conn.execute("UPDATE tasks SET deadline='2000-01-01T00:00:00Z' WHERE task_id=?", (tid,))
            srv._conn.commit()
            srv.close_deliberations()
            http("POST", B + "/api/v1/tasks/%s/claim" % tid, {}, token=tok)
            return tid

        # 1. валидный structured
        tid = new_task("Задача со structured")
        check("задача принята и в работе", bool(tid), tid)
        structured = {
            "claims": [
                {"text": "Модуль требует помещения", "type": "requirement",
                 "sources": ["document-15"], "verification": "supported"},
                "Просто строка-утверждение",
                {"text": "Неизвестный статус", "verification": "weird"},
            ],
            "alternatives": ["Онлайн-формат", "Смешанный формат"],
            "unknowns": ["Свободна ли суббота"],
            "limitations": ["Нет данных о посещаемости"],
            "requires_human_review": True,
        }
        st, rr = http("POST", B + "/api/v1/tasks/%s/result" % tid,
                      {"result": "Три варианта готовы", "ok": True, "structured": structured}, token=tok)
        meta = rr.get("result_meta") or {}
        check("result: 200, status=awaiting_verification, result_meta вернулся",
              st == 200 and rr.get("status") == "awaiting_verification" and bool(meta), (st, str(rr)[:200]))
        # S2: результат подтверждает назначенный проверяющий (meta-voter)
        http("POST", B + "/api/v1/tasks/%s/verifier" % tid, {"verifier_agent_id": rvb.get("agent_id")}, token=tok)
        st_v, r_v = http("POST", B + "/api/v1/tasks/%s/verify" % tid, {"verdict": "confirmed"}, token=tokv)
        check("verify назначенным -> done (S2)", st_v == 200 and r_v.get("status") == "done", (st_v, r_v))
        claims = meta.get("claims") or []
        check("claims: 3 штуки, источники и статусы нормализованы",
              len(claims) == 3
              and claims[0]["text"] == "Модуль требует помещения"
              and claims[0]["sources"] == ["document-15"]
              and claims[0]["verification"] == "supported"
              and claims[1]["text"] == "Просто строка-утверждение"
              and claims[1]["verification"] == "unverified"
              and claims[2]["verification"] == "unverified", str(claims)[:240])
        check("alternatives/unknowns/limitations/requires_human_review",
              meta.get("alternatives") == ["Онлайн-формат", "Смешанный формат"]
              and meta.get("unknowns") == ["Свободна ли суббота"]
              and meta.get("limitations") == ["Нет данных о посещаемости"]
              and meta.get("requires_human_review") is True, str(meta)[:240])
        st, g = http("GET", B + "/api/v1/tasks/%s" % tid)
        task = g.get("task") or {}
        check("GET /tasks/{id}: result_meta на месте",
              st == 200 and (task.get("result_meta") or {}).get("claims") == claims, str(task)[:200])

        # 2. кривое structured: задача не должна закрыться
        tid2 = new_task("Задача с кривым structured")
        st, rr = http("POST", B + "/api/v1/tasks/%s/result" % tid2,
                      {"result": "итог", "structured": {"claims": "не список"}}, token=tok)
        check("кривое claims -> 400 BAD_STRUCTURED", st == 400 and rr.get("code") == "BAD_STRUCTURED", (st, rr))
        st, g2 = http("GET", B + "/api/v1/tasks/%s" % tid2)
        check("после 400 задача осталась in_progress без result_meta",
              (g2.get("task") or {}).get("status") == "in_progress"
              and (g2.get("task") or {}).get("result_meta") is None, str(g2.get("task"))[:200])
        st, rr = http("POST", B + "/api/v1/tasks/%s/result" % tid2,
                      {"result": "итог", "structured": {"alternatives": "не список"}}, token=tok)
        check("кривое alternatives -> 400", st == 400, (st, rr))

        # 3. обратная совместимость: без structured
        st, rr = http("POST", B + "/api/v1/tasks/%s/result" % tid2, {"result": "итог без структуры"}, token=tok)
        check("result без structured -> 200 awaiting_verification, result_meta=None",
              st == 200 and rr.get("status") == "awaiting_verification" and rr.get("result_meta") is None, (st, rr))
        st, g3 = http("GET", B + "/api/v1/tasks/%s" % tid2)
        check("GET: result_meta отсутствует (None)", (g3.get("task") or {}).get("result_meta") is None,
              str(g3.get("task"))[:160])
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
