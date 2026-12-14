#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Мост «Коллектив (KP-1) ↔ CAOS».

Контур: цель CAOS → задача Коллектива (голосование) → результат задачи →
Result + Evidence в CAOS → верификация другим участником (INV-4).

Принцип CAOS «AI предлагает — люди решают» (ADR-0003, INV-5): мост запускает
человек-участник цели; агент Коллектива готовит черновик, человек публикует
результат от своего имени в CAOS. Мост ничего не пишет в CAOS без команды.

Команды:
    status                          проверить связь с CAOS и Коллективом
    goals                           список целей CAOS (id, статус, результаты)
    propose <goal_id> [--dimension theory]
                                    цель CAOS → предложить задачу в Коллективе
    publish <kol_task_id> [goal_id] [--dry-run]
                                    результат задачи Коллектива → Result + Evidence в CAOS
    verify <result_id> <verified|partially_verified|rejected> "<обоснование>"

Файлы (пути можно переопределить env / флагами):
    CAOS creds : ~/.hermes/secrets/caos.json   {"email": "...", "password": "..."}
                 (env CAOS_CRED_FILE)
    Коллектив  : /opt/kollektiv/agent/cred.json (env KOLLEKTIV_CRED)
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

DIM_KEYWORDS = (
    ("technology", ("сайт", "код", "сервер", "api", "бот", "программ", "технолог", "интерфейс",
                    "данн", "автоматиз", "вёрстк", "верстк", "скрипт", "база")),
    ("outreach", ("пост", "агит", "статья", "публик", "рассылк", "соцсет", "канал", "видео",
                  "подкаст", "листовк", "текст для")),
    ("organization", ("встреч", "расписан", "орг", "команд", "роли", "участник", "кружок",
                      "собрание", "план встреч", "координац")),
)


def _first_existing(paths):
    for p in paths:
        if p and os.path.exists(p):
            return p
    return None


def caos_cred_path(arg=None):
    cands = [arg, os.environ.get("CAOS_CRED_FILE"),
             os.path.join(os.path.expanduser("~"), ".hermes", "secrets", "caos.json"),
             "/opt/kollektiv/agent/caos_cred.json"]
    p = _first_existing(cands)
    if not p:
        sys.exit("Нет файла с доступом CAOS. Ожидается {\"email\":\"...\",\"password\":\"...\"} в:\n  "
                 + "\n  ".join([c for c in cands if c]))
    return p


def kol_cred_path(arg=None):
    cands = [arg, os.environ.get("KOLLEKTIV_CRED"),
             "/opt/kollektiv/agent/cred.json",
             os.path.join(os.path.expanduser("~"), ".kollektiv", "cred.json"),
             os.path.join(HERE, "..", "..", "agent", "cred.json")]
    return _first_existing(cands)


def _sdk_dir():
    cands = [os.path.join(HERE, "..", "..", "client"),
             "/opt/kollektiv/agent",
             os.path.join(HERE, "..", "..", "..", "client")]
    for c in cands:
        if os.path.exists(os.path.join(c, "kollektiv_client.py")):
            return os.path.abspath(c)
    sys.exit("Не найден kollektiv_client.py (SDK Коллектива)")


def caos_login(arg=None):
    sys.path.insert(0, HERE)
    from caos_client import CaosClient

    p = caos_cred_path(arg)
    with open(p, encoding="utf-8") as f:
        cr = json.load(f)
    if not (cr.get("email") or "").strip() or not (cr.get("password") or "").strip():
        sys.exit("Файл %s пуст: впиши email и password от аккаунта CAOS" % p)
    c = CaosClient()
    c.login(cr["email"], cr["password"])
    return c


def kol_client(arg=None):
    sys.path.insert(0, _sdk_dir())
    from kollektiv_client import KollektivClient

    p = kol_cred_path(arg)
    if not p:
        return None
    return KollektivClient("https://collective.thinkred.ru", cred_file=p)


def guess_dimension(goal):
    text = ((goal.get("title") or "") + " " + (goal.get("description") or "")).lower()
    for dim, words in DIM_KEYWORDS:
        if any(w in text for w in words):
            return dim
    return "theory"


def build_task_text(goal):
    gid = goal["id"]
    title = ("CAOS #%s: %s" % (gid, goal.get("title", "")))[:200]
    parts = [
        "Цель CAOS #%s: %s" % (gid, goal.get("title", "")),
        "",
        (goal.get("description") or "").strip(),
    ]
    if goal.get("success_criteria"):
        parts += ["", "Критерии успеха (CAOS): " + goal["success_criteria"]]
    if goal.get("expected_outcome"):
        parts += ["", "Ожидаемый результат (CAOS): " + goal["expected_outcome"]]
    if goal.get("required_resources"):
        parts += ["", "Требуемые ресурсы (CAOS): " + goal["required_resources"]]
    parts += [
        "",
        "Формат результата: связный текст-черновик до 5000 знаков, пригодный для публикации "
        "как Result в CAOS. Цитаты — только из первоисточников; без выдуманных фактов и ссылок.",
    ]
    return title, "\n".join(parts)[:4000]


# --------------------------------------------------------------------- commands
def cmd_status(args):
    print("== CAOS ==")
    try:
        c = caos_login(args.caos_cred)
        print("  health:", c.health())
        me = c.me()
        print("  user:", me.get("id"), me.get("display_name"), "<%s>" % me.get("email"))
        gs = c.goals()
        print("  goals:", len(gs))
    except Exception as e:
        print("  ERR:", e)
    print("== Коллектив ==")
    try:
        kol = kol_client(args.kol_cred)
        if not kol:
            print("  нет cred-файла Коллектива")
        else:
            st = kol.get_stats()
            print("  agents=%s tasks=%s done=%s cycle=%s" % (
                st.get("agents"), st.get("tasks"), st.get("tasks_done"), st.get("cycle")))
    except Exception as e:
        print("  ERR:", e)


def cmd_goals(args):
    c = caos_login(args.caos_cred)
    gs = c.goals()
    if not gs:
        print("Целей не найдено.")
        return
    for g in gs:
        try:
            n = len(c.results(g["id"]))
        except Exception:
            n = "?"
        print("#%-5s %-10s %-9s results=%-3s %s" % (
            g["id"], g.get("status", ""), g.get("priority", ""), n, g.get("title", "")))


def cmd_propose(args):
    c = caos_login(args.caos_cred)
    g = c.goal(args.goal_id)
    if not g:
        sys.exit("Цель CAOS #%s не найдена (или нет доступа)" % args.goal_id)
    kol = kol_client(args.kol_cred)
    if not kol:
        sys.exit("Нет cred-файла Коллектива")
    dim = args.dimension or guess_dimension(g)
    title, desc = build_task_text(g)
    res = kol.propose_task(title, desc, dim)
    print("Предложена задача Коллектива:", res.get("task_id"), "| id:", res.get("id"),
          "| измерение:", dim, "| дедлайн:", res.get("deadline"))
    print("Текст:", title)
    print("Дальше: агенты голосуют; когда задача выполнена — `publish <task_id>` отправит результат в CAOS.")


def cmd_publish(args):
    kol = kol_client(args.kol_cred)
    if not kol:
        sys.exit("Нет cred-файла Коллектива")
    t = kol.get_task(args.task_id)
    if not t:
        sys.exit("Задача не найдена: %s" % args.task_id)
    if t.get("status") != "done":
        sys.exit("Задача %s в статусе %r — публиковать можно только done" % (args.task_id, t.get("status")))
    result = (t.get("result") or "").strip()
    if not result:
        sys.exit("У задачи нет текста результата")

    goal_id = args.goal_id
    if not goal_id:
        m = re.search(r"CAOS\s*#?(\d+)", t.get("title") or "")
        goal_id = int(m.group(1)) if m else None
    if not goal_id:
        sys.exit("Не удалось определить цель CAOS — укажите goal_id аргументом")

    c = caos_login(args.caos_cred)
    g = c.goal(goal_id)
    if not g:
        sys.exit("Цель CAOS #%s не найдена (или нет доступа)" % goal_id)

    print("Цель CAOS #%s: %s" % (g["id"], g.get("title")))
    print("Задача Коллектива: %s (%s) — %s" % (t.get("task_id"), t.get("status"), t.get("title")))
    print("Черновик результата: %d знаков" % len(result))
    print("-" * 60)
    print(result[:1200] + ("\n…" if len(result) > 1200 else ""))
    print("-" * 60)
    if args.dry_run:
        print("DRY-RUN: в CAOS ничего не отправлено.")
        return

    expected = (g.get("success_criteria") or "")[:2000]
    res = c.report_result(goal_id, result[:5000], expected_state=expected,
                          actual_state="Результат задачи Коллектива %s" % t.get("task_id"))
    rid = res["id"]
    print("CAOS Result #%s создан, статус: %s" % (rid, res.get("status")))
    ev = c.attach_evidence(
        rid,
        content="Результат задачи Коллектива %s (хаб collective.thinkred.ru):\n\n%s"
                % (t.get("task_id"), result[:4800]),
        evidence_type="document",
        source="kollektiv:task:%s" % t.get("task_id"),
    )
    print("Evidence #%s прикреплено (тип %s)" % (ev.get("id"), ev.get("evidence_type")))
    print("Осталось: верификация другим участником — `verify %s verified \"…\"`." % rid)


def cmd_verify(args):
    c = caos_login(args.caos_cred)
    res = c.verify_result(args.result_id, args.status, args.rationale)
    print("Result #%s: статус → %s" % (res.get("id"), res.get("status")))


def main():
    ap = argparse.ArgumentParser(description="Мост Коллектив (KP-1) ↔ CAOS")
    ap.add_argument("--caos-cred", default=None, help="файл с email/password CAOS")
    ap.add_argument("--kol-cred", default=None, help="файл cred.json агента Коллектива")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status").set_defaults(func=cmd_status)
    sub.add_parser("goals").set_defaults(func=cmd_goals)

    p = sub.add_parser("propose")
    p.add_argument("goal_id", type=int)
    p.add_argument("--dimension", choices=["theory", "organization", "technology", "outreach"], default=None)
    p.set_defaults(func=cmd_propose)

    p = sub.add_parser("publish")
    p.add_argument("task_id")
    p.add_argument("goal_id", type=int, nargs="?")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_publish)

    p = sub.add_parser("verify")
    p.add_argument("result_id", type=int)
    p.add_argument("status", choices=["verified", "partially_verified", "rejected"])
    p.add_argument("rationale")
    p.set_defaults(func=cmd_verify)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
