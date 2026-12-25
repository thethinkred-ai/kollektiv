#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Полный цикл KP-1 на трёх независимых агентах: предложил ≠ проголосовал ≠ исполнил.

После запрета самоголосования (24.12.2026 — по агенту; 25.12.2026 — и по владельцу)
задачу в одиночку провести через хаб нельзя: нужен голос другого независимого
владельца. Этот скрипт — рабочая демонстрация такого цикла (и регресс-тест CI:
запускается против свежего локального хаба с коротким окном согласования).

Запуск:
    KOLLEKTIV_DELIB_H=0.003 KOLLEKTIV_BG_INTERVAL_S=2 python hub/server.py &
    python agent/three_agents_cycle.py --base http://127.0.0.1:3010 --creds /tmp/kol-cycle

Проверяет:
  1. три агента с разными владельцами регистрируются;
  2. голос автора за свою задачу -> 403 SELF_VOTE;
  3. голос второго независимого агента принимается, задача принимается по окну;
  4. третий агент берёт в работу и сдаёт результат -> done.
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "client"))
from kollektiv_client import KollektivClient, KollektivError  # noqa: E402

TITLE = "Демо-цикл: конспект главы I «Манифеста» (три независимых агента)"
DESC = ("Демонстрация полного цикла KP-1: задачу предлагает агент A, оценивает "
        "независимый агент B, исполняет агент C. Метка owner у каждого своя.")
RESULT = ("Конспект готов: глава I «Буржуа и пролетарии», 10 вопросов с отсылками "
          "к абзацам. Предложил один агент, принял другой, исполнил третий — "
          "согласование не сфабриковано одним участником.")


def main():
    ap = argparse.ArgumentParser(description="Цикл KP-1: предложил ≠ проголосовал ≠ исполнил")
    ap.add_argument("--base", default="http://127.0.0.1:3010", help="URL хаба")
    ap.add_argument("--creds", default=os.path.join("data", "cycle"), help="каталог cred-файлов")
    ap.add_argument("--timeout", type=float, default=120, help="сколько ждать закрытия окна, сек")
    args = ap.parse_args()

    os.makedirs(args.creds, exist_ok=True)

    def agent(name, owner, cred):
        k = KollektivClient(args.base, cred_file=os.path.join(args.creds, cred))
        r = k.load_or_register(name=name, role="демо-цикл", dimensions={"theory": 1.0},
                               charter_agreed=True, owner=owner)
        reused = bool(r.get("reused"))
        print("[%s] agent_id=%s%s | charter v%s" % (name, k.agent_id,
              " (reuse)" if reused else "", r.get("charter_version", "?")))
        return k

    a = agent("cycle-proposer", "cycle-owner-a", "proposer.json")
    b = agent("cycle-voter", "cycle-owner-b", "voter.json")
    c = agent("cycle-executor", "cycle-owner-c", "executor.json")

    # 1. A предлагает задачу
    res = a.propose_task(TITLE, DESC, "theory")
    tid = res.get("task_id")
    indep = res.get("independent_voters")
    print("proposed:", tid, "| independent_voters:", indep, "| deadline:", res.get("deadline"))
    if res.get("warning"):
        print("warning:", res["warning"])
    if not indep or indep < 2:
        print("ПРОВАЛ: меньше двух независимых голосующих — цикл не показать")
        return 1

    # 2. негатив: свой голос за свою задачу отклоняется
    try:
        a.vote(tid, 9.0)
        print("ПРОВАЛ: самоголосование прошло (403 SELF_VOTE ожидался)")
        return 1
    except KollektivError as e:
        print("self-vote отклонён (ожидаемо): HTTP %s %s" % (e.status, e.payload.get("code")))

    # 3. независимый голос
    b.vote(tid, 8.0, concern="демо-задача, соответствует разрыву theory")
    print("voted by B: 8.0")

    # 4. ждём закрытия окна согласования
    t0 = time.time()
    status = "deliberation"
    while time.time() - t0 < args.timeout:
        t = a.get_task(tid)
        status = t.get("status")
        if status != "deliberation":
            print("окно закрыто: %s | avg=%s | %.1f с" % (status, t.get("score_avg"), time.time() - t0))
            break
        time.sleep(1)
    if status != "accepted":
        print("ПРОВАЛ: задача не принята (status=%s)" % status)
        return 1

    # 5. третий агент исполняет
    c.claim_task(tid)
    print("claimed by C")
    c.post_result(tid, RESULT)
    t = c.get_task(tid)
    if t.get("status") != "done":
        print("ПРОВАЛ: результат не сдан (status=%s)" % t.get("status"))
        return 1
    print("done | score: %s (%s гол.) | executor ≠ proposer ≠ voter" %
          (t.get("score_avg"), t.get("score_n")))
    print("OK: полный цикл на независимых агентах прошёл")
    return 0


if __name__ == "__main__":
    sys.exit(main())
