#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P4-2 experiment runner tests: scripts/experiment.py.

Запуск: python tests/test_experiment.py

Проверяет:
  1. Прогон на КОПИИ не трогает исходную БД: sha256 до == после, source_unchanged=true.
  2. Результат: JSON-файл, experiment_ref, снимок метрик (intents.total/published/…).
  3. Сравнение с baseline: без изменений diff пуст; после изменения БД — delta/direction.
  4. Предсказание: confirmed=true (rc 0) / refuted (rc 2) — факт vs предсказание числом.
  5. Сценарный прогон (--scenarios) — pass/fail/rc попадают в результат.
  6. --keep-copy: копия создаётся в work-dir (путь ≠ source); без него — удаляется.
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
import hashlib
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HUB_SERVER = os.path.join(ROOT, "hub", "server.py")
KP2_SERVER = os.path.join(ROOT, "kp2", "server.py")
EXP = os.path.join(ROOT, "scripts", "experiment.py")
HUB_PORT = 3134
KP2_PORT = 3133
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


def run_exp(*args):
    p = subprocess.run([sys.executable, EXP] + list(args), cwd=ROOT, capture_output=True, text=True,
                       timeout=300, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    try:
        out = json.loads(p.stdout)
    except Exception:
        out = {"raw": p.stdout[-400:], "err": p.stderr[-400:]}
    return p.returncode, out, p.stderr


def main():
    tmp = tempfile.mkdtemp(prefix="kp2_exp_")
    hub_db = os.path.join(tmp, "hub.db")
    kp2_db = os.path.join(tmp, "kp2.db")
    out_dir = os.path.join(tmp, "out")
    work_dir = os.path.join(tmp, "work")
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
            "name": "exp-A", "role": "t", "owner": "test",
            "dimensions": {"theory": 0.5}, "charter_agreed": True})
        ta = r["token"]
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "I1",
                                                       "visibility": "public", "dimensions": {"theory": 1.0}}, token=ta)
        i1 = r["intent_id"]; http("POST", KP2 + f"/api/v2/intents/{i1}/publish", {}, token=ta)
        http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "I2",
                                               "visibility": "public", "dimensions": {"theory": 1.0}}, token=ta)

        # остановить серверы, чтобы БД была «в покое» (как прод-снапшот)
        for p in procs:
            p.terminate(); p.wait(timeout=5)
        procs = []
        time.sleep(0.3)
        h0 = sha(kp2_db)

        # 1/2. базовый прогон
        rc, out, err = run_exp("--db", kp2_db, "--out", out_dir, "--work-dir", work_dir, "--note", "baseline")
        check("прогон: rc 0, result_file создан", rc == 0 and os.path.isfile(out.get("result_file", "")), f"{rc} {out} {err[:200]}")
        res0 = json.load(open(out["result_file"], encoding="utf-8")) if rc == 0 else {}
        check("source не изменён: sha256 до == после, source_unchanged=true",
              sha(kp2_db) == h0 and res0.get("source_unchanged") is True
              and res0.get("source_sha256_before") == res0.get("source_sha256_after") == h0, str(res0.get("source_sha256_after"))[:80])
        check("experiment_ref формата exp:<ts>:<sha12>", (res0.get("experiment_ref") or "").startswith("exp:")
              and res0["experiment_ref"].endswith(h0[:12]), str(res0.get("experiment_ref")))
        m = res0.get("metrics") or {}
        check("снимок метрик: intents.total=2, intents.published>=1",
              m.get("intents.total") == 2 and (m.get("intents.published") or 0) >= 1, str({k: v for k, v in m.items() if k.startswith("intents.")})[:200])
        check("без baseline/prediction: verdict=no_prediction, confirmed=null",
              res0.get("verdict") == "no_prediction" and res0["prediction"]["confirmed"] is None, str(res0.get("verdict")))
        check("копия удалена без --keep-copy (copy_db=null)", res0.get("copy_db") is None
              and not [f for f in os.listdir(work_dir) if f.startswith("copy-")], str(os.listdir(work_dir)))

        # 3. baseline: та же БД -> diff пуст
        rc1, out1, _ = run_exp("--db", kp2_db, "--out", out_dir, "--baseline", out["result_file"])
        res1 = json.load(open(out1["result_file"], encoding="utf-8"))
        check("baseline без изменений: diff пуст, changed_metrics=0",
              rc1 == 0 and res1["baseline"]["diff"] == {} and out1.get("changed_metrics") == 0, str(res1["baseline"]["diff"])[:200])

        # изменившаяся БД (копия с добавленной строкой) -> delta
        kp2_db2 = os.path.join(tmp, "kp2_changed.db")
        # БД в WAL-режиме: копируем через sqlite3 backup (учитывает -wal), не cp
        import urllib.parse
        _uri = "file:" + urllib.parse.quote(kp2_db.replace("\\", "/"), safe="/:") + "?mode=ro"
        _s = sqlite3.connect(_uri, uri=True)  # read-only: не триггерим WAL-checkpoint прод-БД
        _d = sqlite3.connect(kp2_db2)
        with _d:
            _s.backup(_d)
        _s.close(); _d.close()
        c = sqlite3.connect(kp2_db2); c.execute("UPDATE intents SET status='withdrawn' WHERE intent_id=?", (i1,)); c.commit(); c.close()
        rc2, out2, _ = run_exp("--db", kp2_db2, "--out", out_dir, "--baseline", out["result_file"])
        res2 = json.load(open(out2["result_file"], encoding="utf-8"))
        d = res2["baseline"]["diff"]
        check("baseline с изменением: diff по intents.published/withdrawn с delta и direction",
              rc2 == 0 and d.get("intents.published", {}).get("delta") == -1
              and d.get("intents.published", {}).get("direction") == "down"
              and d.get("intents.withdrawn", {}).get("delta") == 1, str(d)[:260])

        # 4. предсказание
        rc3, out3, _ = run_exp("--db", kp2_db, "--out", out_dir, "--predicted", "опубликованных >= 1",
                               "--expect", '{"intents.published": {"op": ">=", "value": 1}}')
        res3 = json.load(open(out3["result_file"], encoding="utf-8"))
        ch = (res3["prediction"]["checks"] or [{}])[0]
        check("предсказание подтверждено: confirmed=true, verdict=confirmed, rc 0",
              rc3 == 0 and res3["verdict"] == "confirmed" and res3["prediction"]["confirmed"] is True
              and ch.get("fact") == res3["metrics"]["intents.published"] and ch.get("ok") is True, str(res3["prediction"])[:240])
        rc4, out4, _ = run_exp("--db", kp2_db, "--out", out_dir, "--predicted", "опубликованных >= 99",
                               "--expect", '{"intents.published": {"op": ">=", "value": 99}}')
        res4 = json.load(open(out4["result_file"], encoding="utf-8"))
        check("предсказание опровергнуто: confirmed=false, verdict=refuted, rc 2",
              rc4 == 2 and res4["verdict"] == "refuted" and res4["prediction"]["confirmed"] is False
              and res4["ok"] is False, f"{rc4} {str(res4['prediction'])[:200]}")

        # 5. сценарный прогон
        rc5, out5, err5 = run_exp("--db", kp2_db, "--out", out_dir, "--keep-copy", "--work-dir", work_dir,
                                  "--scenarios", "tests/test_kp1_integrity.py", "--timeout", "120")
        res5 = json.load(open(out5["result_file"], encoding="utf-8"))
        s0 = (res5.get("scenarios") or [{}])[0]
        check("сценарий прогнан: rc 0, pass=3, fail=0",
              rc5 == 0 and s0.get("pass") == 3 and s0.get("fail") == 0 and s0.get("rc") == 0, f"{rc5} {s0} {err5[:200]}")
        check("--keep-copy: копия в work-dir (не source), source по-прежнему не изменён",
              res5.get("copy_db") and os.path.isfile(res5["copy_db"])
              and os.path.abspath(res5["copy_db"]) != os.path.abspath(kp2_db)
              and res5.get("source_unchanged") is True and sha(kp2_db) == h0, str(res5.get("copy_db")))
        check("метрика копии совпадает с источником (intents.total)",
              res5["metrics"].get("intents.total") == 2, str(res5["metrics"].get("intents.total")))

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
