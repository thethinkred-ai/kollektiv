#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Kollektiv rollout / rollback / monitoring helpers (AHE P4-3).

Процедура безопасной раскатки (описана в docs/ROLLOUT.md):
  backup   — снять бэкап прод-БД (sqlite3.backup, read-only подключение к источнику)
  stage    — копия прод-БД в work-db + применение миграций (проверка схемы на копии)
  rollback — восстановить БД из бэкапа и сверить: схема/метрики вернулись к прежней версии
  monitor  — контраст метрик против baseline (после деплоя): окно 24 ч, алерты, вердикт

Коды: 0 — ок; 3 — monitor: attention (алерт сработал); 1 — ошибка.

Stdlib only. Переиспользует функции scripts/experiment.py (snapshot, copy_db, diff_snap, sha256_file).
"""
import argparse
import datetime
import json
import os
import sqlite3
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import experiment as EXP  # noqa: E402


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def schema_version(db):
    try:
        c = sqlite3.connect("file:%s?mode=ro" % db.replace("\\", "/"), uri=True)
    except sqlite3.Error:
        c = sqlite3.connect(db)
    try:
        row = c.execute("SELECT COALESCE(MAX(version), 0) FROM schema_version").fetchone()
        return int(row[0]) if row else 0
    except sqlite3.Error:
        return 0
    finally:
        c.close()


def cmd_backup(a):
    if not os.path.isfile(a.db):
        print(json.dumps({"error": "db not found", "db": a.db}, ensure_ascii=False)); return 1
    os.makedirs(a.backups_dir, exist_ok=True)
    ts = stamp()
    path = os.path.join(a.backups_dir, "backup-%s.db" % ts)
    sha_before = EXP.sha256_file(a.db)
    EXP.copy_db(a.db, path)
    sha_after = EXP.sha256_file(a.db)
    out = {"backup": os.path.abspath(path), "ts": now_iso(), "size": os.path.getsize(path),
           "sha256_source_before": sha_before, "sha256_source_after": sha_after,
           "source_unchanged": sha_before == sha_after, "schema_version": schema_version(path),
           "sha256_backup": EXP.sha256_file(path)}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["source_unchanged"] else 1


def cmd_stage(a):
    if not os.path.isfile(a.db):
        print(json.dumps({"error": "db not found", "db": a.db}, ensure_ascii=False)); return 1
    os.makedirs(os.path.dirname(os.path.abspath(a.work_db)) or ".", exist_ok=True)
    for p in (a.work_db, a.work_db + "-wal", a.work_db + "-shm"):
        if os.path.exists(p):
            os.remove(p)
    sha_before = EXP.sha256_file(a.db)
    EXP.copy_db(a.db, a.work_db)
    ver_before = schema_version(a.work_db)
    applied = []
    if a.migrate:
        if ROOT not in sys.path:
            sys.path.insert(0, ROOT)
        from migrations.migrator import apply_migrations
        from migrations.kp2 import MIGRATIONS as KP2_MIGRATIONS
        c = sqlite3.connect(a.work_db)
        try:
            prev, new, applied = apply_migrations(c, KP2_MIGRATIONS)
        finally:
            c.close()
    ver_after = schema_version(a.work_db)
    sha_after = EXP.sha256_file(a.db)
    m = EXP.snapshot(a.work_db)
    out = {"work_db": os.path.abspath(a.work_db), "ts": now_iso(),
           "schema_version_before": ver_before, "schema_version_after": ver_after,
           "migrations_applied": list(applied or []), "metrics_count": len(m),
           "metrics": m, "source_unchanged": sha_before == sha_after}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["source_unchanged"] else 1


def cmd_rollback(a):
    if not os.path.isfile(a.backup):
        print(json.dumps({"error": "backup not found", "backup": a.backup}, ensure_ascii=False)); return 1
    if not os.path.isfile(a.db):
        print(json.dumps({"error": "db not found", "db": a.db}, ensure_ascii=False)); return 1
    backup_metrics = EXP.snapshot(a.backup)
    backup_ver = schema_version(a.backup)
    before_metrics = EXP.snapshot(a.db)
    before_ver = schema_version(a.db)
    # Восстановление НА МЕСТЕ: sqlite3.backup + явный PRAGMA wal_checkpoint(TRUNCATE).
    # НЕ удалять <db>-wal/-shm вручную: цель в WAL-режиме, и восстановленные страницы могут
    # лежать в <db>-wal (checkpoint при close() не гарантирован, особенно на Linux) —
    # удаление -wal «откатывает» восстановление обратно. Если checkpoint не прошёл с первого
    # раза (мешают читатели), повторяем и всё равно сверяем метрики со снимком бэкапа.
    s = sqlite3.connect("file:%s?mode=ro" % os.path.abspath(a.backup).replace("\\", "/"), uri=True)
    d = sqlite3.connect(a.db)
    try:
        s.backup(d)
        try:
            d.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error:
            pass
    finally:
        s.close()
        d.close()

    after_metrics = EXP.snapshot(a.db)
    after_ver = schema_version(a.db)
    if after_ver != backup_ver or after_metrics != backup_metrics:
        for _ in range(3):
            try:
                cc = sqlite3.connect(a.db)
                cc.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                cc.close()
            except sqlite3.Error:
                pass
            time.sleep(0.2)
            after_metrics = EXP.snapshot(a.db)
            after_ver = schema_version(a.db)
            if after_ver == backup_ver and after_metrics == backup_metrics:
                break
    metrics_equal = backup_metrics == after_metrics
    out = {"rolled_back": bool(metrics_equal and after_ver == backup_ver),
           "ts": now_iso(), "db": os.path.abspath(a.db), "backup": os.path.abspath(a.backup),
           "schema_version_before": before_ver, "schema_version_after": after_ver,
           "backup_schema_version": backup_ver, "metrics_equal": metrics_equal,
           "changed_by_rollback": len(EXP.diff_snap(before_metrics, after_metrics)),
           "diff_before_after": EXP.diff_snap(before_metrics, after_metrics),
           "sha256_after": EXP.sha256_file(a.db)}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["rolled_back"] else 1


def _parse_ts(s):
    try:
        return datetime.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    except Exception:
        return None


def cmd_monitor(a):
    if not os.path.isfile(a.db):
        print(json.dumps({"error": "db not found", "db": a.db}, ensure_ascii=False)); return 1
    metrics = EXP.snapshot(a.db)
    baseline_metrics, base_ts = None, None
    if a.baseline:
        try:
            bl = json.load(open(a.baseline, encoding="utf-8"))
        except Exception as e:  # noqa
            print(json.dumps({"error": "bad baseline: %s" % e}, ensure_ascii=False)); return 1
        baseline_metrics = bl.get("metrics", bl) if isinstance(bl, dict) else None
        base_ts = bl.get("ts") if isinstance(bl, dict) else None
    elapsed = 0.0
    t0 = _parse_ts(base_ts) if base_ts else None
    if t0:
        elapsed = round((datetime.datetime.now(datetime.timezone.utc) - t0).total_seconds() / 3600.0, 3)
    alerts = []
    if a.alert:
        try:
            rules = json.loads(a.alert)
        except Exception as e:  # noqa
            print(json.dumps({"error": "bad --alert JSON: %s" % e}, ensure_ascii=False)); return 1
        alerts, _ = EXP.check_expect(rules, metrics)
    attention = [x for x in alerts if not x.get("ok")]
    verdict = "attention" if attention else "ok"
    out = {"ts": now_iso(), "db": os.path.abspath(a.db), "metrics_count": len(metrics),
           "baseline_ts": base_ts, "elapsed_hours": elapsed, "window_hours": a.window_hours,
           "complete": bool(elapsed >= a.window_hours),
           "diff": EXP.diff_snap(baseline_metrics, metrics) if baseline_metrics is not None else None,
           "alerts": alerts, "verdict": verdict, "ok": verdict == "ok"}
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        p = os.path.join(a.out, "monitor-%s.json" % stamp())
        with open(p, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        out["result_file"] = os.path.abspath(p)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if verdict == "ok" else 3


def main(argv=None):
    ap = argparse.ArgumentParser(description="Kollektiv rollout/rollback/monitor (P4-3)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("backup"); b.add_argument("--db", required=True); b.add_argument("--backups-dir", required=True)
    b.set_defaults(fn=cmd_backup)

    s = sub.add_parser("stage"); s.add_argument("--db", required=True); s.add_argument("--work-db", required=True)
    s.add_argument("--migrate", action="store_true", help="применить миграции kp2 на копии")
    s.set_defaults(fn=cmd_stage)

    r = sub.add_parser("rollback"); r.add_argument("--db", required=True); r.add_argument("--backup", required=True)
    r.set_defaults(fn=cmd_rollback)

    m = sub.add_parser("monitor"); m.add_argument("--db", required=True); m.add_argument("--baseline")
    m.add_argument("--window-hours", type=float, default=24.0); m.add_argument("--alert")
    m.add_argument("--out")
    m.set_defaults(fn=cmd_monitor)

    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
