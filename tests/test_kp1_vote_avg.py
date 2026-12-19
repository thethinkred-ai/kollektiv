#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-1: средний балл после закрытия окна согласования (P0-регрессия).

Баг: close_deliberations() писала среднее (avg) обратно в score_sum, а _task_public()
считает среднее как score_sum / score_n — после закрытия окна среднее делилось дважды
(8 и 6 → 7 → показывалось 3.5 при двух голосах).

Проверяет:
  1. 2, 3, 10 и 100 голосов — score_avg до и после закрытия окна совпадает и равно
     арифметическому среднему;
  2. status accepted/rejected считается по-прежнему верно (порог 5.0);
  3. repair_score_sums() чинит исторические строки, где score_sum = avg, по таблице votes:
     после починки score_sum = сумме голосов, score_n = числу голосов.

Запуск: python tests/test_kp1_vote_avg.py
"""
import os
import sys
import tempfile
import shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_server(tmp):
    """Импорт hub/server.py на отдельной временной БД (без запуска HTTP-сервера)."""
    os.environ["KOLLEKTIV_DB"] = os.path.join(tmp, "hub.db")
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    import hub.server as srv
    return srv


def add_task(srv, tid, scores, deadline="2000-01-01T00:00:00Z"):
    """Задача с истёкшим окном и голосами (как после POST /tasks + /vote)."""
    conn = srv._conn
    conn.execute(
        "INSERT INTO tasks (task_id,title,description,dimension,status,proposer,created_at,deadline) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (tid, "Задача " + tid, "", "theory", "deliberation", "ag_proposer",
         "2020-01-01T00:00:00Z", deadline))
    row = conn.execute("SELECT id FROM tasks WHERE task_id=?", (tid,)).fetchone()
    for i, sc in enumerate(scores):
        conn.execute("INSERT INTO votes (task_id,agent_id,score,concern,ts) VALUES (?,?,?,?,?)",
                     (row["id"], "ag_%d" % i, sc, "", "2020-01-01T00:00:00Z"))
        conn.execute("UPDATE tasks SET score_sum=score_sum+?, score_n=score_n+1 WHERE id=?",
                     (sc, row["id"]))
    conn.commit()
    return row["id"]


def main():
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:200]))

    tmp = tempfile.mkdtemp(prefix="kp1_votes_")
    try:
        srv = load_server(tmp)
        cases = [
            ("два голоса (8,6)", [8.0, 6.0], 7.0, "accepted"),
            ("три голоса (10,6,5)", [10.0, 6.0, 5.0], 7.0, "accepted"),
            ("десять голосов (сумма 65)", [6.5] * 10, 6.5, "accepted"),
            ("сто голосов (сумма 700)", [7.0] * 100, 7.0, "accepted"),
            ("низкий балл (2,3)", [2.0, 3.0], 2.5, "rejected"),
        ]
        for name, scores, expected, exp_status in cases:
            tid = "tk_" + str(abs(hash(name)) % 10 ** 8)
            add_task(srv, tid, scores)
            before = srv._conn.execute("SELECT score_sum, score_n FROM tasks WHERE task_id=?", (tid,)).fetchone()
            avg_before = round(before["score_sum"] / before["score_n"], 2)
            srv.close_deliberations()
            row = srv._conn.execute("SELECT * FROM tasks WHERE task_id=?", (tid,)).fetchone()
            pub = srv.Handler._task_public(None, row)
            check("%s: среднее до = после" % name, avg_before == expected and pub["score_avg"] == expected,
                  "до=%s после=%s (score_sum=%s, score_n=%s)" % (avg_before, pub["score_avg"],
                                                                 row["score_sum"], row["score_n"]))
            check("%s: score_sum остался суммой" % name,
                  abs(row["score_sum"] - sum(scores)) < 1e-9 and row["score_n"] == len(scores),
                  "score_sum=%s score_n=%s" % (row["score_sum"], row["score_n"]))
            if exp_status != "any":
                check("%s: статус %s" % (name, exp_status), row["status"] == exp_status, row["status"])

        # repair_score_sums(): историческая строка, где в score_sum записано среднее
        tid = "tk_broken01"
        tid_row = add_task(srv, tid, [8.0, 6.0])
        srv.close_deliberations()
        srv._conn.execute("UPDATE tasks SET score_sum=7.0, score_n=2 WHERE task_id=?", (tid,))
        srv._conn.commit()
        broken = srv._conn.execute("SELECT * FROM tasks WHERE task_id=?", (tid,)).fetchone()
        check("поломка воспроизведена: 7.0/2 → 3.5", srv.Handler._task_public(None, broken)["score_avg"] == 3.5,
              srv.Handler._task_public(None, broken)["score_avg"])
        fixed = srv.repair_score_sums()
        row = srv._conn.execute("SELECT * FROM tasks WHERE task_id=?", (tid,)).fetchone()
        check("repair_score_sums(): вернул сумму и число голосов",
              fixed >= 1 and row["score_sum"] == 14.0 and row["score_n"] == 2, (fixed, row["score_sum"], row["score_n"]))
        check("после ремонта среднее снова 7.0",
              srv.Handler._task_public(None, row)["score_avg"] == 7.0,
              srv.Handler._task_public(None, row)["score_avg"])
        check("повторный вызов ничего не меняет", srv.repair_score_sums() == 0, "")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\nИТОГО: %d/%d" % (len(passed), len(passed) + len(failed)))
    if failed:
        print("ПРОВАЛЫ:", ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
