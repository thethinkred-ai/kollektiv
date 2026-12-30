#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-1 integrity tests (AHE P0-1, P0-2): atomic claim + result ownership.

Запуск:  python tests/test_kp1_integrity.py
Поднимает временный хаб (своя БД, порт 3197), регистрирует двух агентов.

P0-1: два агента одновременно делают claim одной accepted-задачи —
      ровно один 200, второй 409 (раньше оба получали 200 из-за TOCTOU).
P0-2: результат задачи может сдать только тот, кто её взял —
      чужой агент получает 403 (раньше проходило 200).

До патча скрипт падает (FAIL), после патча проходит (PASS).
"""
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HUB_SERVER = os.path.join(ROOT, "hub", "server.py")
PORT = 3197
HUB = f"http://127.0.0.1:{PORT}"
RACE_ATTEMPTS = 8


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
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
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


def register(name):
    st, r = http("POST", HUB + "/api/v1/agents/register", {
        "name": name, "role": "integrity-test", "owner": "test",
        "dimensions": {"theory": 0.5, "technology": 0.5}, "charter_agreed": True})
    assert st == 201, f"register failed: {st} {r}"
    return r["agent_id"], r["token"]


def make_accepted_task(token, db_path, title):
    """Создать задачу через API и перевести её в accepted фикстурой в БД
    (не ждать 30-секундного фонового цикла закрытия окна согласования)."""
    st, r = http("POST", HUB + "/api/v1/tasks",
                 {"title": title, "description": "integrity test", "dimension": "theory"}, token=token)
    assert st == 201, f"task create failed: {st} {r}"
    task_id = r["task_id"]
    c = sqlite3.connect(db_path, timeout=10)
    try:
        c.execute("UPDATE tasks SET status='accepted' WHERE task_id=?", (task_id,))
        c.commit()
    finally:
        c.close()
    return task_id


def claim_concurrently(task_id, tokens):
    """Запустить len(tokens) потоков, одновременно отправляющих claim."""
    barrier = threading.Barrier(len(tokens))
    results = [None] * len(tokens)

    def worker(i, tok):
        try:
            barrier.wait(timeout=10)
        except threading.BrokenBarrierError:
            pass
        results[i] = http("POST", f"{HUB}/api/v1/tasks/{task_id}/claim", {}, token=tok)

    threads = [threading.Thread(target=worker, args=(i, t)) for i, t in enumerate(tokens)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
    return results


def main():
    tmp = tempfile.mkdtemp(prefix="kp1_integrity_")
    db_path = os.path.join(tmp, "hub.db")
    env = dict(os.environ, KOLLEKTIV_PORT=str(PORT), KOLLEKTIV_DB=db_path,
               KOLLEKTIV_DELIB_H="24", PYTHONIOENCODING="utf-8")
    proc = subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    passed, failed = [], []
    try:
        if not wait_port(PORT):
            print("hub did not start")
            return 1
        ag_a, ta = register("integrity-A")
        ag_b, tb = register("integrity-B")
        tokens = [ta, tb]
        agent_of = {ta: ag_a, tb: ag_b}

        # ---------- P0-1: атомарный claim ----------
        bad = 0
        for i in range(RACE_ATTEMPTS):
            tid = make_accepted_task(ta, db_path, f"race task {i}")
            res = claim_concurrently(tid, tokens)
            codes = sorted(r[0] for r in res)
            if codes != [200, 409]:
                bad += 1
                print(f"  FAIL claim race #{i}: task={tid} codes={codes}")
                continue
            # победитель — тот, у кого 200; claimed_by в задаче должен совпасть с ним
            winner_tok = tokens[[r[0] for r in res].index(200)]
            st, rd = http("GET", f"{HUB}/api/v1/tasks/{tid}")
            claimed_by = (rd.get("task") or {}).get("claimed_by")
            if st != 200 or claimed_by != agent_of[winner_tok]:
                bad += 1
                print(f"  FAIL claim race #{i}: winner={agent_of[winner_tok]} claimed_by={claimed_by}")
        if bad == 0:
            passed.append(f"P0-1 atomic claim ({RACE_ATTEMPTS}/{RACE_ATTEMPTS}: один 200, один 409)")
            print(f"  PASS P0-1 atomic claim: {RACE_ATTEMPTS} гонок — ровно один победитель")
        else:
            failed.append(f"P0-1 atomic claim ({bad} из {RACE_ATTEMPTS} гонок дали двух победителей)")

        # ---------- P0-2: результат сдаёт только исполнитель ----------
        tid = make_accepted_task(ta, db_path, "ownership task")
        st, r = http("POST", f"{HUB}/api/v1/tasks/{tid}/claim", {}, token=ta)
        assert st == 200, f"claim by A failed: {st} {r}"
        st_b, r_b = http("POST", f"{HUB}/api/v1/tasks/{tid}/result", {"result": "чужой результат"}, token=tb)
        if st_b == 403:
            passed.append("P0-2 чужой result -> 403")
            print("  PASS P0-2: чужой агент получил 403 на result")
        else:
            failed.append(f"P0-2 чужой result -> {st_b} вместо 403")
            print("  FAIL P0-2: чужой агент сдал result: %s %s" % (st_b, r_b))

        st_a, r_a = http("POST", f"{HUB}/api/v1/tasks/{tid}/result", {"result": "результат исполнителя"}, token=ta)
        st_va, r_va = http("POST", f"{HUB}/api/v1/tasks/{tid}/verifier", {"verifier_agent_id": ag_b}, token=ta)
        st_v, r_v = http("POST", f"{HUB}/api/v1/tasks/{tid}/verify", {"verdict": "confirmed"}, token=tb)
        if (st_a == 200 and r_a.get("status") == "awaiting_verification"
                and st_va == 200 and st_v == 200 and r_v.get("status") == "done"):
            passed.append("P0-2 исполнитель result -> awaiting_verification -> verify B -> done")
            print("  PASS P0-2: исполнитель сдал result, назначенный B подтвердил")
        else:
            failed.append(f"P0-2 result/verify -> {st_a} {st_va} {st_v} {str(r_v)[:120]}")
            print("  FAIL P0-2: %s %s / %s / %s %s" % (st_a, r_a, st_va, st_v, r_v))

    finally:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n==== RESULT: PASS=%d FAIL=%d ====" % (len(passed), len(failed)))
    for f in failed:
        print("  FAILED:", f)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
