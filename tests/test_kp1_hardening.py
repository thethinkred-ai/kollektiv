#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-1 hardening tests (AHE P1-8).

Запуск: python tests/test_kp1_hardening.py

Проверяет:
  1. CORS: allowlist (Origin из KOLLEKTIV_CORS_ORIGINS -> эхо-origin, не '*'); чужой Origin -> нет ACAO.
  2. X-Forwarded-For: учитывается только от доверенного прокси (берётся правый недоверенный адрес);
     от недоверенного клиента XFF игнорируется (reg_ip = реальный адрес).
  3. /admin/agents: без token_hash и reg_ip.
  4. 500: без текста исключения, с request_id и заголовком X-Request-Id.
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
ADMIN_KEY = "test-admin-key-123"


def http(method, url, body=None, headers=None, timeout=10):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            try:
                payload = json.loads(raw) if raw else {}
            except Exception:
                payload = {"raw": raw[:300]}
            return r.status, payload, {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"raw": raw[:300]}
        return e.code, payload, {k.lower(): v for k, v in e.headers.items()}


def wait_port(port, tries=80):
    for _ in range(tries):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def prepare(dst):
    """Копия hub/ + migrations/ + docs/ в temp (нужен свой data/admin_key.txt).

    docs/CHARTER.md обязателен: без файла устава хаб отклоняет регистрацию
    (503 CHARTER_UNAVAILABLE) — с 25.12.2026 это штатное поведение, поэтому
    тестовая раскладка повторяет деплой (см. deploy/DEPLOY.md, шаг 1).
    """
    os.makedirs(os.path.join(dst, "hub", "data"), exist_ok=True)
    shutil.copyfile(os.path.join(ROOT, "hub", "server.py"), os.path.join(dst, "hub", "server.py"))
    with open(os.path.join(dst, "hub", "data", "admin_key.txt"), "w", encoding="utf-8") as f:
        f.write(ADMIN_KEY)
    shutil.copytree(os.path.join(ROOT, "migrations"), os.path.join(dst, "migrations"),
                    ignore=shutil.ignore_patterns("__pycache__"))
    os.makedirs(os.path.join(dst, "docs"), exist_ok=True)
    shutil.copyfile(os.path.join(ROOT, "docs", "CHARTER.md"),
                    os.path.join(dst, "docs", "CHARTER.md"))
    return os.path.join(dst, "hub", "server.py")


def main():
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:240]))

    tmp = tempfile.mkdtemp(prefix="kp1_hard_")
    procs = []
    try:
        server = prepare(tmp)
        db1 = os.path.join(tmp, "hub1.db")
        P1 = 3176
        env1 = dict(os.environ, KOLLEKTIV_PORT=str(P1), KOLLEKTIV_DB=db1,
                    KOLLEKTIV_CORS_ORIGINS="https://allowed.example",
                    KOLLEKTIV_TRUSTED_PROXIES="127.0.0.1",
                    PYTHONIOENCODING="utf-8")
        proc = subprocess.Popen([sys.executable, server], env=env1,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        procs.append(proc)
        if not wait_port(P1):
            print("hub did not start"); return 1
        B = f"http://127.0.0.1:{P1}"

        # 1. CORS allowlist
        st, _, hd = http("GET", B + "/api/v1/stats", headers={"Origin": "https://allowed.example"})
        check("CORS: разрешённый Origin -> эхо, не '*'", st == 200 and hd.get("access-control-allow-origin") == "https://allowed.example",
              str(hd.get("access-control-allow-origin")))
        st, _, hd = http("GET", B + "/api/v1/stats", headers={"Origin": "https://evil.example"})
        check("CORS: чужой Origin -> нет ACAO", st == 200 and "access-control-allow-origin" not in hd, str(hd.get("access-control-allow-origin")))
        st, _, hd = http("OPTIONS", B + "/api/v1/stats", headers={"Origin": "https://allowed.example"})
        check("OPTIONS: разрешённый Origin -> 204 + эхо", st == 204 and hd.get("access-control-allow-origin") == "https://allowed.example",
              f"{st} {hd.get('access-control-allow-origin')}")
        st, _, hd = http("OPTIONS", B + "/api/v1/stats", headers={"Origin": "https://evil.example"})
        check("OPTIONS: чужой Origin -> без ACAO", st == 204 and "access-control-allow-origin" not in hd, str(hd.get("access-control-allow-origin")))

        # 2. XFF от доверенного прокси: правый недоверенный адрес
        st, r, _ = http("POST", B + "/api/v1/agents/register", {
            "name": "hard-A", "role": "t", "owner": "test",
            "dimensions": {"theory": 0.5, "technology": 0.5}, "charter_agreed": True},
            headers={"X-Forwarded-For": "1.2.3.4, 5.6.7.8"})
        check("register с XFF (доверенный прокси) -> 201", st == 201, f"{st} {r}")
        c = sqlite3.connect(db1, timeout=10)
        try:
            ip1 = c.execute("SELECT reg_ip FROM agents WHERE name='hard-A'").fetchone()[0]
        finally:
            c.close()
        check("XFF от доверенного прокси: взят правый недоверенный адрес (5.6.7.8)", ip1 == "5.6.7.8", ip1)

        # 3. /admin/agents без секретов
        st, r, _ = http("GET", B + "/api/v1/admin/agents", headers={"X-Admin-Key": ADMIN_KEY})
        ags = r.get("agents", [])
        check("/admin/agents: 200 и агент есть", st == 200 and len(ags) >= 1, f"{st} {str(r)[:120]}")
        check("/admin/agents: нет token_hash и reg_ip",
              all("token_hash" not in a and "reg_ip" not in a for a in ags) and bool(ags)
              and all("agent_id" in a and "name" in a for a in ags), str(ags[:1])[:220])
        st, r, _ = http("GET", B + "/api/v1/admin/agents", headers={"X-Admin-Key": "wrong"})
        check("/admin/agents: неверный ключ -> 403", st == 403, str(st))

        # 4. 500 без текста исключения + request_id
        st, r, hd = http("GET", B + "/api/v1/tasks?limit=abc", headers={"X-Request-Id": "rid-err-500"})
        body_txt = json.dumps(r, ensure_ascii=False)
        check("500: код 500", st == 500, f"{st} {body_txt[:120]}")
        check("500: error без текста исключения", r.get("error") == "внутренняя ошибка" and "invalid literal" not in body_txt.lower()
              and "traceback" not in body_txt.lower(), body_txt[:200])
        check("500: request_id в теле и заголовке", r.get("request_id") == "rid-err-500" and hd.get("x-request-id") == "rid-err-500",
              f"{r.get('request_id')} {hd.get('x-request-id')}")
        st, _, hd = http("GET", B + "/healthz", headers={"X-Request-Id": "rid-ok-1"})
        check("X-Request-Id входящий возвращается в заголовке", hd.get("x-request-id") == "rid-ok-1", str(hd.get("x-request-id")))

        # log has the rid
        time.sleep(0.3)
        pipe = proc.stdout
        proc.terminate()
        out = pipe.read().decode("utf-8", "replace") if pipe is not None else ""
        procs.remove(proc)
        check("в логе hub есть строка с rid-err-500", "rid-err-500" in out, out[-300:])

        # 5. недоверенный клиент: XFF игнорируется
        db2 = os.path.join(tmp, "hub2.db")
        P2 = 3175
        env2 = dict(os.environ, KOLLEKTIV_PORT=str(P2), KOLLEKTIV_DB=db2,
                    KOLLEKTIV_TRUSTED_PROXIES="10.0.0.9", PYTHONIOENCODING="utf-8")
        proc2 = subprocess.Popen([sys.executable, server], env=env2,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        procs.append(proc2)
        if not wait_port(P2):
            print("hub2 did not start"); return 1
        B2 = f"http://127.0.0.1:{P2}"
        st, r, _ = http("POST", B2 + "/api/v1/agents/register", {
            "name": "hard-B", "role": "t", "owner": "test",
            "dimensions": {"theory": 0.5, "technology": 0.5}, "charter_agreed": True},
            headers={"X-Forwarded-For": "9.9.9.9"})
        check("register без доверенного прокси -> 201", st == 201, f"{st} {r}")
        c = sqlite3.connect(db2, timeout=10)
        try:
            ip2 = c.execute("SELECT reg_ip FROM agents WHERE name='hard-B'").fetchone()[0]
        finally:
            c.close()
        check("XFF от недоверенного клиента игнорируется (reg_ip=127.0.0.1)", ip2 == "127.0.0.1", ip2)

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
