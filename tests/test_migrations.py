#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Migrations tests (AHE P1-7): schema_version, нумерованные шаги, защита от отката.

Запуск: python tests/test_migrations.py

Проверяет:
  1. Пустая БД + kp1/kp2 MIGRATIONS -> все шаги применяются, schema_version заполнен.
  2. Повторный apply -> no-op (applied == []).
  3. БД с будущей версией (99) -> MigrationError.
  4. Старая БД с таблицей feed -> шаги kp2 (v1..v10) переносят события в public_feed.
  5. Серверы: свежая БД -> старт; повторный старт -> ok; БД с версией 999 -> процесс
     завершается с кодом 1 и не открывает порт.
"""
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from migrations.migrator import apply_migrations, MigrationError  # noqa: E402
from migrations import kp1, kp2  # noqa: E402

HUB_SERVER = os.path.join(ROOT, "hub", "server.py")
KP2_SERVER = os.path.join(ROOT, "kp2", "server.py")
HUB_PORT = 3178
KP2_PORT = 3177
HUB = f"http://127.0.0.1:{HUB_PORT}"
KP2 = f"http://127.0.0.1:{KP2_PORT}"


def get(url, timeout=5):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, {}
    except Exception:
        return 0, {}


def port_open(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


def wait_port(port, tries=80):
    for _ in range(tries):
        if port_open(port):
            return True
        time.sleep(0.2)
    return False


def versions(db):
    c = sqlite3.connect(db)
    try:
        return [r[0] for r in c.execute("SELECT version FROM schema_version ORDER BY version").fetchall()]
    finally:
        c.close()


def main():
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:240]))

    # ---------- unit: in-memory
    kp1_versions = [m[0] for m in kp1.MIGRATIONS]
    kp2_versions = [m[0] for m in kp2.MIGRATIONS]
    kp1_last = kp1_versions[-1]
    kp2_last = kp2_versions[-1]

    c = sqlite3.connect(":memory:")
    prev, now, applied = apply_migrations(c, kp1.MIGRATIONS)
    check("kp1: пустая БД -> применены v1..v%d" % kp1_last,
          prev == 0 and now == kp1_last and applied == kp1_versions, f"{prev} {now} {applied}")
    t = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    check("kp1: таблицы созданы (agents, tasks)", "agents" in t and "tasks" in t, str(t)[:200])
    prev, now, applied = apply_migrations(c, kp1.MIGRATIONS)
    check("kp1: повторный запуск -> no-op", applied == [] and now == kp1_last, f"{prev} {now} {applied}")
    c.close()

    c = sqlite3.connect(":memory:")
    prev, now, applied = apply_migrations(c, kp2.MIGRATIONS)
    check("kp2: пустая БД -> применены v1..v%d" % kp2_last,
          now == kp2_last and applied == kp2_versions, f"{applied}")
    cols = [r[1] for r in c.execute("PRAGMA table_info(intents)").fetchall()]
    check("kp2: intents.version есть", "version" in cols, str(cols))
    prev, now, applied = apply_migrations(c, kp2.MIGRATIONS)
    check("kp2: повторный запуск -> no-op", applied == [] and now == kp2_last, f"{applied}")
    c.close()

    # future version -> error
    c = sqlite3.connect(":memory:")
    apply_migrations(c, kp2.MIGRATIONS)
    c.execute("INSERT INTO schema_version (version, applied_at) VALUES (99, '2099-01-01T00:00:00Z')")
    c.commit()
    raised = False
    try:
        apply_migrations(c, kp2.MIGRATIONS)
    except MigrationError as e:
        raised = "новее кода" in str(e)
    check("kp2: будущая версия (99) -> MigrationError", raised)
    c.close()

    # old DB with feed rows (old-style) -> v1..v10 migrate feed into public_feed/audit
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE feed (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, "
              "type TEXT NOT NULL, actor TEXT DEFAULT 'system', data TEXT DEFAULT '{}')")
    c.execute("INSERT INTO feed (ts,type,actor,data) VALUES (?,?,?,?)",
              ("2026-01-01T00:00:00Z", "intent.created", "ag_old",
               json.dumps({"intent_id": "in_old1", "title": "OLD-SECRET", "request_id": "old-1"})))
    c.execute("INSERT INTO feed (ts,type,actor,data) VALUES (?,?,?,?)",
              ("2026-01-01T00:00:01Z", "intent.published", "ag_old", json.dumps({"intent_id": "in_old1"})))
    c.commit()
    prev, now, applied = apply_migrations(c, kp2.MIGRATIONS)
    n_pub = c.execute("SELECT COUNT(*) FROM public_feed").fetchone()[0]
    n_aud = c.execute("SELECT COUNT(*) FROM audit_event").fetchone()[0]
    refs = " ".join(r[0] for r in c.execute("SELECT refs FROM public_feed").fetchall())
    check("kp2 (старая БД): feed перенесён (2 события) и версии применены",
          applied == kp2_versions and n_pub == 2 and n_aud == 2, f"{applied} pub={n_pub} aud={n_aud}")
    check("kp2 (старая БД): public_feed без текстов (нет OLD-SECRET)", "OLD-SECRET" not in refs, refs[:160])
    c.close()

    # ---------- server-level
    tmp = tempfile.mkdtemp(prefix="kp2_mig_")
    procs = []
    try:
        hub_db = os.path.join(tmp, "hub.db")
        kp2_db = os.path.join(tmp, "kp2.db")

        env = dict(os.environ, KOLLEKTIV_PORT=str(HUB_PORT), KOLLEKTIV_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(HUB_PORT):
            print("hub did not start"); return 1
        st, _ = get(HUB + "/api/v1/stats")
        check("hub: старт на свежей БД", st == 200, str(st))
        check("hub: schema_version = %s" % kp1_versions, versions(hub_db) == kp1_versions, str(versions(hub_db)))
        procs[0].terminate(); procs[0].wait(timeout=5)

        env = dict(os.environ, KOLLEKTIV_PORT=str(HUB_PORT), KOLLEKTIV_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs[0] = subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        check("hub: повторный старт (миграции no-op)", wait_port(HUB_PORT) and get(HUB + "/api/v1/stats")[0] == 200)
        check("hub: schema_version не изменился", versions(hub_db) == kp1_versions, str(versions(hub_db)))
        procs[0].terminate(); procs[0].wait(timeout=5)

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, KOLLEKTIV_KP2_APPROVAL_H="72", PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1
        check("kp2: старт, /healthz ok", get(KP2 + "/api/v2/healthz")[0] == 200)
        check("kp2: schema_version = %s" % kp2_versions,
              versions(kp2_db) == kp2_versions, str(versions(kp2_db)))
        procs[1].terminate(); procs[1].wait(timeout=5)
        procs[1] = subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        check("kp2: повторный старт (no-op)", wait_port(KP2_PORT) and get(KP2 + "/api/v2/healthz")[0] == 200)
        check("kp2: schema_version не изменился", versions(kp2_db) == kp2_versions, str(versions(kp2_db)))
        procs[1].terminate(); procs[1].wait(timeout=5)

        # future version -> refuse to start
        fut = os.path.join(tmp, "future.db")
        c = sqlite3.connect(fut)
        c.execute("CREATE TABLE schema_version (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
        c.execute("INSERT INTO schema_version VALUES (999, '2099-01-01T00:00:00Z')")
        c.commit(); c.close()
        env3 = dict(env2, KOLLEKTIV_KP2_DB=fut, KOLLEKTIV_KP2_PORT=str(KP2_PORT + 50))
        p = subprocess.run([sys.executable, KP2_SERVER], env=env3, capture_output=True, text=True, timeout=20)
        out = (p.stdout or "") + (p.stderr or "")
        check("kp2: БД с будущей версией 999 -> отказ стартовать (rc=1, 'новее кода')",
              p.returncode == 1 and "новее кода" in out, f"rc={p.returncode} {out[:200]}")
        fut_h = os.path.join(tmp, "future_hub.db")
        c = sqlite3.connect(fut_h)
        c.execute("CREATE TABLE schema_version (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
        c.execute("INSERT INTO schema_version VALUES (999, '2099-01-01T00:00:00Z')")
        c.commit(); c.close()
        env4 = dict(env, KOLLEKTIV_DB=fut_h, KOLLEKTIV_PORT=str(HUB_PORT + 50))
        p = subprocess.run([sys.executable, HUB_SERVER], env=env4, capture_output=True, text=True, timeout=20)
        out = (p.stdout or "") + (p.stderr or "")
        check("hub: БД с будущей версией 999 -> отказ стартовать (rc=1, 'новее кода')",
              p.returncode == 1 and "новее кода" in out, f"rc={p.returncode} {out[:200]}")
    finally:
        for p in procs:
            try:
                p.terminate(); p.wait(timeout=5)
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n==== RESULT: PASS=%d FAIL=%d ====" % (len(passed), len(failed)))
    for f in failed:
        print("  FAILED:", f)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
