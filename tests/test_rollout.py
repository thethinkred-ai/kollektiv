#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P4-3 rollout / rollback / monitor tests: scripts/rollout.py.

Запуск: python tests/test_rollout.py

Проверяет:
  1. backup: бэкап создан (sqlite3.backup), source_unchanged, schema_version верный.
  2. stage: копия в work-db, миграции (no-op на актуальной схеме), source не тронут.
  3. rollback на копии: после «деплоя» (новая таблица + изменённые данные + schema_version+1)
     восстановление из бэкапа возвращает прежнюю версию (схема, данные, метрики равны).
  4. Прод-БД за всю процедуру не изменена (sha256 до == после).
  5. monitor: baseline без изменений -> diff пуст, verdict ok, complete по окну часов;
     --alert с невыполнимым условием -> verdict attention, rc 3.
"""
import hashlib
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
HUB_SERVER = os.path.join(ROOT, "hub", "server.py")
KP2_SERVER = os.path.join(ROOT, "kp2", "server.py")
ROLLOUT = os.path.join(ROOT, "scripts", "rollout.py")
HUB_PORT = 3132
KP2_PORT = 3131
HUB = f"http://127.0.0.1:{HUB_PORT}"
KP2 = f"http://127.0.0.1:{KP2_PORT}"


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
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, (json.loads(raw) if raw else {})
        except Exception:
            return e.code, {"raw": raw[:300]}


def wait_port(port, tries=80):
    for _ in range(tries):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def ro(db):
    return sqlite3.connect("file:%s?mode=ro" % os.path.abspath(db).replace("\\", "/"), uri=True)


def run(*args, script=ROLLOUT):
    p = subprocess.run([sys.executable, script] + list(args), cwd=ROOT, capture_output=True, text=True,
                       timeout=300, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    try:
        out = json.loads(p.stdout)
    except Exception:
        out = {"raw": p.stdout[-400:], "err": p.stderr[-400:]}
    return p.returncode, out, p.stderr


def _kp2_latest():
    """Последняя версия схемы KP-2 из migrations/kp2.py (без хардкода 10/11/...)."""
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    from migrations import kp2 as _kp2
    return _kp2.MIGRATIONS[-1][0]


def main():
    tmp = tempfile.mkdtemp(prefix="kp2_rollout_")
    cur = _kp2_latest()
    nxt = cur + 1
    hub_db = os.path.join(tmp, "hub.db")
    kp2_db = os.path.join(tmp, "kp2.db")
    backups = os.path.join(tmp, "backups")
    work_db = os.path.join(tmp, "work", "stage.db")
    out_dir = os.path.join(tmp, "out")
    procs = []
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:240]))

    try:
        env = dict(os.environ, KOLLEKTIV_PORT=str(HUB_PORT), KOLLEKTIV_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        assert wait_port(HUB_PORT)
        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        assert wait_port(KP2_PORT)

        st, r = http("POST", HUB + "/api/v1/agents/register", {
            "name": "roll-A", "role": "t", "owner": "test",
            "dimensions": {"theory": 0.5}, "charter_agreed": True})
        ta = r["token"]
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "R1",
                                                       "visibility": "public", "dimensions": {"theory": 1.0}}, token=ta)
        i1 = r["intent_id"]; http("POST", KP2 + f"/api/v2/intents/{i1}/publish", {}, token=ta)
        http("POST", KP2 + "/api/v2/commitments", {"text": "Обязательство R", "due": "2027-05-01T00:00:00Z"}, token=ta)

        for p in procs:
            p.terminate(); p.wait(timeout=5)
        procs = []
        time.sleep(0.3)
        sha0 = sha(kp2_db)

        # 1. backup
        rc, out, err = run("backup", "--db", kp2_db, "--backups-dir", backups)
        bk = out.get("backup")
        check("backup: rc 0, файл бэкапа создан", rc == 0 and bk and os.path.isfile(bk), f"{rc} {out} {err[:200]}")
        check("backup: source_unchanged, schema_version=%d" % cur,
              out.get("source_unchanged") is True and out.get("schema_version") == cur,
              str({k: out.get(k) for k in ('source_unchanged', 'schema_version')}))
        check("backup: sha прод-БД не изменился", sha(kp2_db) == sha0, "")

        # 2. stage
        rc, stg, err = run("stage", "--db", kp2_db, "--work-db", work_db, "--migrate")
        check("stage: rc 0, work-db создан, миграции no-op (scheme %d)" % cur,
              rc == 0 and os.path.isfile(work_db) and stg.get("schema_version_before") == cur
              and stg.get("schema_version_after") == cur and stg.get("migrations_applied") == [],
              f"{rc} {str(stg)[:200]} {err[:120]}")
        check("stage: source_unchanged и метрики копии (intents.total=1)",
              stg.get("source_unchanged") is True and (stg.get("metrics") or {}).get("intents.total") == 1, str(stg.get("metrics"))[:160])

        # 3. «деплой» на копии: новая таблица + изменённые данные + schema_version +1
        c = sqlite3.connect(work_db)
        c.execute("CREATE TABLE hotfix_change (x INTEGER)")
        c.execute("INSERT INTO hotfix_change VALUES (1)")
        c.execute("UPDATE intents SET status='withdrawn' WHERE intent_id=?", (i1,))
        c.execute("INSERT INTO schema_version (version, applied_at) VALUES (?, '2026-12-16T00:00:00Z')", (nxt,))
        c.commit(); c.close()
        check("подготовка: копия изменена (schema_version=%d, intents.withdrawn=1)" % nxt,
              [r_[0] for r_ in ro(work_db).execute("SELECT MAX(version) FROM schema_version")] == [nxt], "")

        # rollback на копии
        rc, rb, err = run("rollback", "--db", work_db, "--backup", bk)
        check("rollback: rc 0, rolled_back=true, metrics_equal=true",
              rc == 0 and rb.get("rolled_back") is True and rb.get("metrics_equal") is True, f"{rc} {str(rb)[:300]} {err[:150]}")
        check("rollback вернул прежнюю версию схемы: %d -> %d" % (nxt, cur),
              rb.get("schema_version_before") == nxt and rb.get("schema_version_after") == cur
              and rb.get("backup_schema_version") == cur,
              str({k: rb.get(k) for k in ('schema_version_before', 'schema_version_after')}))
        cow = ro(work_db)
        tbls = [x[0] for x in cow.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        n_int = cow.execute("SELECT COUNT(*) FROM intents").fetchone()[0]
        sts = dict(cow.execute("SELECT status, COUNT(*) FROM intents GROUP BY status").fetchall())
        cow.close()
        check("rollback убрал таблицу hotfix_change и вернул данные (intents: published=1)",
              "hotfix_change" not in tbls and n_int == 1 and sts.get("published") == 1 and sts.get("withdrawn") is None, str(sts))
        check("rollback: diff_before_after зафиксирован (changed_by_rollback>=1)",
              (rb.get("changed_by_rollback") or 0) >= 1, str(rb.get("changed_by_rollback")))

        # 4. прод не тронут
        check("прод-БД не тронута всей процедурой (sha == исходный)", sha(kp2_db) == sha0, "")

        # 5. monitor
        base_file = os.path.join(tmp, "baseline.json")
        with open(base_file, "w", encoding="utf-8") as f:
            json.dump({"ts": stg["ts"], "metrics": stg["metrics"]}, f, ensure_ascii=False)
        rc, mon, err = run("monitor", "--db", kp2_db, "--baseline", base_file, "--window-hours", "24", "--out", out_dir)
        check("monitor: rc 0, verdict ok, diff пуст", rc == 0 and mon.get("verdict") == "ok" and mon.get("diff") == {}, f"{rc} {str(mon)[:240]}")
        check("monitor: окно 24 ч не завершено (complete=false), файл записан",
              mon.get("complete") is False and os.path.isfile(mon.get("result_file", "")), str(mon.get("complete")))
        rc, mon2, _ = run("monitor", "--db", kp2_db, "--baseline", base_file, "--window-hours", "0")
        check("monitor: окно 0 ч -> complete=true", rc == 0 and mon2.get("complete") is True, str(mon2.get("complete")))
        rc, mon3, _ = run("monitor", "--db", kp2_db, "--baseline", base_file, "--window-hours", "24", "--out", out_dir,
                          "--alert", '{"intents.total": {"op": ">=", "value": 999}}')
        check("monitor: невыполнимый алерт -> verdict attention, rc 3",
              rc == 3 and mon3.get("verdict") == "attention" and mon3["alerts"][0].get("ok") is False, f"{rc} {str(mon3.get('verdict'))}")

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
