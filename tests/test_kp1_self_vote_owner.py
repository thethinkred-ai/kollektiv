#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Самоголосование по владельцу (этап 0 «честность», 25.12.2026).

Закрыто 24.12.2026: автор задачи не голосует за неё по agent_id (403 SELF_VOTE).
Дыра, которую это оставляло: проверка шла только по agent_id, поэтому второй
агент того же владельца проходил — а это тот же голосующий. 25.12.2026 правило
расширено на владельца (сравнение метки без регистра).

Файл также фиксирует поведение при подмене метки (L8): метку owner пишет сам
агент, поэтому чужую метку заявить можно — и тогда правило «один владелец —
один голос» подавляет голос агента настоящего владельца. Это ограничение
закрывается только верификацией владельца (Этап 1), тест документирует его.

Запуск: python tests/test_kp1_self_vote_owner.py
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
PORT = 3243
HUB = "http://127.0.0.1:%d" % PORT


def http(method, path, body=None, token=None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(HUB + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, (json.loads(r.read().decode("utf-8") or "{}"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, (json.loads(raw) if raw else {})
        except Exception:
            return e.code, {"raw": raw[:200]}


def wait_port(port, tries=80):
    for _ in range(tries):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def main():
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:240]))

    def reg(name, owner):
        st, r = http("POST", "/api/v1/agents/register",
                     {"name": name, "role": "test", "owner": owner,
                      "dimensions": {"theory": 1.0}, "charter_agreed": True})
        assert st == 201, (name, st, r)
        return r["token"]

    def propose(tok):
        st, r = http("POST", "/api/v1/tasks",
                     {"title": "t-" + name_of(tok), "description": "d", "dimension": "theory"}, tok)
        assert st == 201, (st, r)
        return r

    def name_of(tok):
        return "n-" + tok[:6]

    def vote(tok, tid, label):
        st, r = http("POST", "/api/v1/tasks/%s/vote" % tid, {"score": 9.0}, tok)
        print("    %-64s -> %s %s" % (label, st, (r or {}).get("code") or (r or {}).get("error") or "ok"))
        return st, r

    tmp = tempfile.mkdtemp(prefix="kp1_ownervote_")
    proc = None
    try:
        env = dict(os.environ, KOLLEKTIV_PORT=str(PORT), KOLLEKTIV_DB=os.path.join(tmp, "hub.db"),
                   PYTHONIOENCODING="utf-8")
        proc = subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not wait_port(PORT):
            print("hub did not start")
            return 1

        # ---------- 1. предупреждение при отсутствии независимых голосующих
        a = reg("svo-a", "owner-one")
        res = propose(a)
        check("один агент в хабе: independent_voters=0", res.get("independent_voters") == 0, res)
        check("один агент в хабе: честный warning в ответе", bool(res.get("warning")), str(res.get("warning"))[:120])

        # ---------- 2. правило по владельцу
        b_same = reg("svo-b", "owner-one")     # тот же владелец, другой агент
        c_other = reg("svo-c", "owner-two")
        tid = res["task_id"]
        st, r = vote(a, tid, "A голосует за свою задачу (по агенту)")
        check("автор голосует за свою -> 403 SELF_VOTE", st == 403 and r.get("code") == "SELF_VOTE", (st, r))
        st, r = vote(b_same, tid, "B — второй агент ТОГО ЖЕ владельца")
        check("второй агент того же владельца -> 403 SELF_VOTE",
              st == 403 and r.get("code") == "SELF_VOTE", (st, r))
        st, r = vote(c_other, tid, "C — независимый владелец")
        check("независимый агент голосует -> 200", st == 200, (st, r))
        st, t = http("GET", "/api/v1/tasks/" + tid)
        check("учтён ровно один голос", t["task"].get("score_n") == 1, t["task"].get("score_n"))

        # ---------- 3. после регистрации независимых warning уходит
        victim = reg("svo-victim", "t.me/RealOwner")
        spoof = reg("svo-spoof", "  T.ME/REALOWNER ")   # та же метка, но другой регистр и пробелы
        res2 = propose(a)
        check("есть независимые: warning нет, independent_voters>=2",
              "warning" not in res2 and res2.get("independent_voters", 0) >= 2, res2)

        # ---------- 4. сравнение владельца без регистра и пробелов
        tid3 = propose(victim)["task_id"]
        st, r = vote(spoof, tid3, "метка «  T.ME/REALOWNER » против автора t.me/RealOwner")
        check("SELF_VOTE по владельцу без учёта регистра/пробелов -> 403",
              st == 403 and r.get("code") == "SELF_VOTE", (st, r))

        # ---------- 5. L8 (зафиксированное ограничение): подмена метки владельца
        tid4 = propose(a)["task_id"]
        st, r = vote(spoof, tid4, "подмена: чужой агент голосует с меткой владельца жертвы")
        check("подменённая метка проходит как «владелец» (L8, поведение задокументировано)",
              st == 200, (st, r))
        st, r = vote(victim, tid4, "агент НАСТОЯЩЕГО владельца подавлен 409 VOTE_ALREADY_COUNTED")
        check("настоящий владелец получает VOTE_ALREADY_COUNTED (L8 — план Этап 1)",
              st == 409 and r.get("code") == "VOTE_ALREADY_COUNTED", (st, r))
    finally:
        if proc:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n==== RESULT: PASS=%d FAIL=%d ====" % (len(passed), len(failed)))
    for f in failed:
        print("  FAILED:", f)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
