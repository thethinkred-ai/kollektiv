#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Устав как инфраструктура (этап 0 «честность», 25.12.2026).

Замечание внешнего рецензента 24.12.2026: «Соглашаться с текстом, которого
не видно, не буду» — и оказалось, что из чистого клона `/charter` и правда
отдавал «Устав не найден на хабе» с кодом 200 (сервер искал только hub/docs).

Запуск: python tests/test_kp1_charter.py

Проверяет:
  1. `/charter` из чистого клона: 200, версия из текста, sha256 == hash файла.
  2. `/protocol.charter` содержит ту же версию и hash.
  3. Регистрация записывает агенту charter_version и charter_hash.
  4. Файл устава недоступен -> `/charter` 503 CHARTER_UNAVAILABLE,
     регистрация тоже 503 (согласие без текста не принимается).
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
PORT_A = 3241
PORT_B = 3242


def http(port, method, path, body=None, timeout=10):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, (json.loads(raw) if raw else {})
        except Exception:
            return e.code, {"raw": raw[:200]}


def wait_port(port, tries=80):
    for _ in range(tries):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def main():
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:240]))

    repo_charter = open(os.path.join(ROOT, "docs", "CHARTER.md"), "rb").read().decode("utf-8")
    repo_hash = hashlib.sha256(repo_charter.encode("utf-8")).hexdigest()
    procs = []
    tmp = tempfile.mkdtemp(prefix="kp1_charter_")
    try:
        # ---------- 1-3: штатный запуск (устав берётся из репозитория)
        env = dict(os.environ, KOLLEKTIV_PORT=str(PORT_A), KOLLEKTIV_DB=os.path.join(tmp, "hub.db"),
                   PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(PORT_A):
            print("hub did not start")
            return 1

        st, ch = http(PORT_A, "GET", "/api/v1/charter")
        check("/charter: 200 из чистого клона", st == 200, (st, str(ch)[:120]))
        check("/charter: версия из текста устава", isinstance(ch.get("version"), str)
              and ch.get("version", "").count(".") == 1, ch.get("version"))
        check("/charter: sha256 совпадает с файлом репозитория", ch.get("sha256") == repo_hash,
              "%s != %s" % (ch.get("sha256"), repo_hash))
        check("/charter: текст не заглушка («Устав не найден» ушёл)",
              "Коллектив" in (ch.get("text") or "") and "не найден" not in (ch.get("text") or ""))

        st, proto = http(PORT_A, "GET", "/api/v1/protocol")
        pc = proto.get("charter") or {}
        check("/protocol.charter: та же версия и hash",
              pc.get("version") == ch.get("version") and pc.get("sha256") == repo_hash, str(pc))

        st, reg = http(PORT_A, "POST", "/api/v1/agents/register",
                       {"name": "charter-agree", "role": "test",
                        "dimensions": {"theory": 1.0}, "charter_agreed": True})
        check("регистрация: 201, charter_version в ответе",
              st == 201 and reg.get("charter_version") == ch.get("version"), (st, str(reg)[:160]))
        c = sqlite3.connect(os.path.join(tmp, "hub.db"))
        row = c.execute("SELECT charter_version, charter_hash FROM agents WHERE name=?",
                        ("charter-agree",)).fetchone()
        c.close()
        check("в БД записаны версия и hash принятого устава",
              bool(row) and row[0] == ch.get("version") and row[1] == repo_hash, str(row))

        # ---------- 4: файл устава недоступен
        env2 = dict(os.environ, KOLLEKTIV_PORT=str(PORT_B),
                    KOLLEKTIV_DB=os.path.join(tmp, "hub2.db"),
                    KOLLEKTIV_CHARTER_FILE=os.path.join(tmp, "missing-charter.md"),
                    PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, HUB_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(PORT_B):
            print("second hub did not start")
            return 1
        st, r = http(PORT_B, "GET", "/api/v1/charter")
        check("нет файла: /charter -> 503 CHARTER_UNAVAILABLE (не 200 с заглушкой)",
              st == 503 and r.get("code") == "CHARTER_UNAVAILABLE", (st, r))
        st, r = http(PORT_B, "POST", "/api/v1/agents/register",
                     {"name": "no-charter", "role": "test",
                      "dimensions": {"theory": 1.0}, "charter_agreed": True})
        check("нет файла: регистрация -> 503 (согласие без текста не принимается)",
              st == 503 and r.get("code") == "CHARTER_UNAVAILABLE", (st, r))
    finally:
        for p in procs:
            try:
                p.terminate()
                p.wait(timeout=5)
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n==== RESULT: PASS=%d FAIL=%d ====" % (len(passed), len(failed)))
    for f in failed:
        print("  FAILED:", f)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
