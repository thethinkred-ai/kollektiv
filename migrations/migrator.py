#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Нумерованные миграции схемы SQLite (P1-7). Только stdlib.

Правила:
  * таблица schema_version(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
  * шаги применяются по возрастанию version, каждый — в отдельной транзакции;
  * если в БД версия БОЛЬШЕ максимальной известной коду — MigrationError
    (защита от отката кода на старую схему);
  * повторный запуск — no-op.
"""
import sqlite3
from datetime import datetime, timezone


class MigrationError(RuntimeError):
    pass


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _split_sql(sql):
    return [stmt.strip() for stmt in str(sql).split(";") if stmt.strip()]


def _apply_step(conn, step):
    if callable(step):
        step(conn)
    elif isinstance(step, (list, tuple)):
        for stmt in step:
            conn.execute(stmt)
    else:
        for stmt in _split_sql(step):
            conn.execute(stmt)


def apply_migrations(conn, migrations, log=None):
    """Применить миграции к соединению.

    migrations: [(version: int, name: str, step: SQL-текст | SQL-список | callable(conn))].
    Возвращает (prev_version, new_version, applied_versions).
    """
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version ("
                 "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
    conn.commit()
    row = conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_version").fetchone()
    cur = int(row[0] if row else 0)
    steps = sorted(migrations, key=lambda x: int(x[0]))
    known = max((int(v) for v, _, _ in steps), default=0)
    if cur > known:
        raise MigrationError("БД новее кода: schema_version=%d, поддерживается до %d" % (cur, known))
    applied = []
    for version, name, step in steps:
        version = int(version)
        if version <= cur:
            continue
        try:
            conn.execute("BEGIN")
            _apply_step(conn, step)
            conn.execute("INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
                         (version, _now()))
            conn.commit()
        except Exception as e:
            conn.rollback()
            raise MigrationError("миграция %s (%s) не применена: %s" % (version, name, e)) from e
        applied.append(version)
        if log:
            log("migration applied: %s %s" % (version, name))
    return cur, (applied[-1] if applied else cur), applied
