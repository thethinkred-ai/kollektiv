#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Kollektiv experiment runner (AHE P4-2: эксперимент и сравнение).

Проверка изменения на ИЗОЛИРОВАННОЙ КОПИИ БД до прода:
  1) копия source-БД (sqlite3 backup с read-only подключением; source не изменяется — sha256 до/после);
  2) снимок метрик по копии (counts / by_status по таблицам KP-2);
  3) сравнение с baseline-снимком (diff: before → after, delta, direction);
  4) сценарный прогон (`--scenarios`) на отдельных временных БД (тесты сами создают свои БД);
  5) проверка предсказания (`--predicted` текст + `--expect` JSON) — факт vs предсказание;
  6) результат — JSON-файл в `--out`, `experiment_ref` для improvement_proposal.experiment_ref.

Примеры:
  python scripts/experiment.py --db /opt/kollektiv/data/kp2.db --out ./outputs/exp
  python scripts/experiment.py --db kp2.db --out out --baseline out/experiment-20261216T120000Z.json
  python scripts/experiment.py --db kp2.db --out out --scenarios tests/test_scenarios.py \
         --predicted "blockers.escalated не вырастет" --expect '{"blockers.escalated":{"op":"<=","value":5}}'

Коды выхода: 0 — ок; 2 — предсказание не подтверждено; 1 — ошибка (source изменён, сценарий упал и т.п.).

Stdlib only.
"""
import argparse
import datetime
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.parse

VERSION = "1.0"
OPS = {
    ">=": lambda a, b: a >= b,
    "<=": lambda a, b: a <= b,
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
    ">": lambda a, b: a > b,
    "<": lambda a, b: a < b,
}


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def copy_db(src, dst):
    """Копия SQLite-БД. Возвращает режим открытия source ('ro' | 'query_only')."""
    q = urllib.parse.quote(os.path.abspath(src).replace("\\", "/"), safe="/:")
    try:
        s = sqlite3.connect("file:%s?mode=ro" % q, uri=True)
        s.execute("SELECT 1 FROM sqlite_master LIMIT 1")
        mode = "ro"
    except sqlite3.Error:
        s = sqlite3.connect(src)
        s.execute("PRAGMA query_only=ON")
        mode = "query_only"
    try:
        d = sqlite3.connect(dst)
        with d:
            s.backup(d)
        d.close()
    finally:
        s.close()
    return mode


def _tables(conn):
    return [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()]


def _columns(conn, t):
    return [r[1] for r in conn.execute("PRAGMA table_info(%s)" % t).fetchall()]


def snapshot(db):
    """Снимок метрик: <table>.total и <table>.<status> (плоские ключи)."""
    conn = sqlite3.connect(db)
    out = {}
    try:
        for t in _tables(conn):
            try:
                n = conn.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
            except sqlite3.Error:
                continue
            if t == "schema_version":
                continue
            out["%s.total" % t] = int(n)
            cols = _columns(conn, t)
            if "status" in cols:
                try:
                    for st, cnt in conn.execute("SELECT status, COUNT(*) FROM %s GROUP BY status" % t).fetchall():
                        out["%s.%s" % (t, st)] = int(cnt)
                except sqlite3.Error:
                    pass
    finally:
        conn.close()
    return out


def diff_snap(before, after):
    out = {}
    for k in sorted(set(before) | set(after)):
        av, bv = before.get(k), after.get(k)
        if av == bv:
            continue
        # счётчик: отсутствующий статус = 0 (иначе исчезнувший статус не даёт delta)
        if av is None and isinstance(bv, int):
            av = 0
        elif bv is None and isinstance(av, int):
            bv = 0
        rec = {"before": av, "after": bv}
        if isinstance(av, int) and isinstance(bv, int):
            rec["delta"] = bv - av
            rec["direction"] = "up" if bv > av else ("down" if bv < av else "unchanged")
        out[k] = rec
    return out


def check_expect(expect, metrics):
    checks = []
    for k, rule in (expect or {}).items():
        if not isinstance(rule, dict):
            checks.append({"metric": k, "ok": False, "error": "правило должно быть {op, value}"})
            continue
        op = rule.get("op", "==")
        val = rule.get("value")
        fact = metrics.get(k)
        ok = False
        if op in OPS and fact is not None:
            try:
                ok = bool(OPS[op](fact, val))
            except TypeError:
                ok = False
        checks.append({"metric": k, "op": op, "value": val, "fact": fact, "ok": ok})
    confirmed = all(c.get("ok") for c in checks) if checks else None
    return checks, confirmed


def run_scenarios(files, cwd, timeout):
    out = []
    for f in files:
        t0 = time.time()
        rc, passed, failed, tail = None, None, None, ""
        try:
            p = subprocess.run([sys.executable, f], cwd=cwd, capture_output=True, text=True,
                               timeout=timeout, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
            rc = p.returncode
            lines = [l for l in (p.stdout or "").strip().splitlines() if l.strip()]
            tail = lines[-1][:200] if lines else ""
            if "PASS=" in tail:
                try:
                    passed = int(tail.split("PASS=")[1].split()[0])
                    failed = int(tail.split("FAIL=")[1].split()[0])
                except Exception:
                    pass
        except subprocess.TimeoutExpired:
            rc = 124
            tail = "timeout %ss" % timeout
        except Exception as e:  # noqa
            rc = 1
            tail = str(e)[:200]
        out.append({"file": f, "rc": rc, "pass": passed, "fail": failed,
                    "seconds": round(time.time() - t0, 2), "tail": tail})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Kollektiv experiment runner (P4-2): копия БД → метрики → baseline → сценарии → предсказание")
    ap.add_argument("--db", required=True, help="исходная SQLite БД (НЕ изменяется: read-only backup)")
    ap.add_argument("--out", default=".", help="каталог для результата (experiment-<ts>.json)")
    ap.add_argument("--baseline", help="JSON-результат предыдущего эксперимента (или снимок метрик) для diff")
    ap.add_argument("--expect", help="JSON: предсказания {metric: {op, value}} для проверки фактом")
    ap.add_argument("--predicted", help="текст предсказания (для протокола)")
    ap.add_argument("--scenarios", default="", help="список сценарных файлов через запятую (прогон на их временных БД)")
    ap.add_argument("--timeout", type=int, default=600, help="таймаут на сценарий, сек")
    ap.add_argument("--work-dir", help="каталог для копии БД (по умолчанию временный)")
    ap.add_argument("--keep-copy", action="store_true", help="не удалять копию БД после прогона")
    ap.add_argument("--note", default="", help="примечание")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)

    if not os.path.isfile(a.db):
        print(json.dumps({"error": "db not found", "db": a.db}, ensure_ascii=False))
        return 1

    os.makedirs(a.out, exist_ok=True)
    ts = stamp()
    work = a.work_dir or tempfile.mkdtemp(prefix="kollektiv_exp_")
    os.makedirs(work, exist_ok=True)
    copy_path = os.path.join(work, "copy-%s.db" % ts)

    sha_before = sha256_file(a.db)
    mode = copy_db(a.db, copy_path)
    metrics = snapshot(copy_path)

    baseline = None
    if a.baseline:
        try:
            with open(a.baseline, "r", encoding="utf-8") as f:
                bl = json.load(f)
            baseline = bl.get("metrics", bl) if isinstance(bl, dict) else None
        except Exception as e:  # noqa
            print(json.dumps({"error": "bad baseline: %s" % e}, ensure_ascii=False))
            return 1

    expect = {}
    if a.expect:
        try:
            expect = json.loads(a.expect)
        except Exception as e:  # noqa
            print(json.dumps({"error": "bad --expect JSON: %s" % e}, ensure_ascii=False))
            return 1
    checks, confirmed = check_expect(expect, metrics)

    scen = []
    if a.scenarios.strip():
        files = [x.strip() for x in a.scenarios.split(",") if x.strip()]
        scen = run_scenarios(files, os.getcwd(), a.timeout)

    sha_after = sha256_file(a.db)
    source_unchanged = (sha_before == sha_after)

    if not a.keep_copy:
        for p in (copy_path, copy_path + "-wal", copy_path + "-shm"):
            if os.path.exists(p):
                os.remove(p)

    verdict = "no_prediction" if confirmed is None else ("confirmed" if confirmed else "refuted")
    result = {
        "experiment_ref": "exp:%s:%s" % (ts, sha_before[:12]),
        "version": VERSION,
        "ts": now_iso(),
        "note": a.note,
        "source_db": os.path.abspath(a.db),
        "source_mode": mode,
        "source_sha256_before": sha_before,
        "source_sha256_after": sha_after,
        "source_unchanged": source_unchanged,
        "copy_db": copy_path if a.keep_copy else None,
        "metrics_count": len(metrics),
        "metrics": metrics,
        "baseline": {"source": a.baseline, "diff": diff_snap(baseline, metrics) if baseline is not None else None},
        "prediction": {"text": a.predicted or "", "expect": expect, "checks": checks, "confirmed": confirmed},
        "verdict": verdict,
        "scenarios": scen,
        "ok": bool(source_unchanged and all(s["rc"] == 0 for s in scen) and confirmed is not False),
    }
    out_path = os.path.join(a.out, "experiment-%s.json" % ts)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    summary = {k: result[k] for k in ("experiment_ref", "source_unchanged", "verdict", "ok")}
    summary["result_file"] = os.path.abspath(out_path)
    summary["metrics_count"] = len(metrics)
    if scen:
        summary["scenarios"] = [{"file": s["file"], "rc": s["rc"], "pass": s["pass"], "fail": s["fail"]} for s in scen]
    if baseline is not None:
        summary["changed_metrics"] = len(result["baseline"]["diff"] or {})
    print(json.dumps(summary, ensure_ascii=False, indent=2))

    if not source_unchanged:
        return 1
    if scen and any(s["rc"] != 0 for s in scen):
        return 1
    if confirmed is False:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
