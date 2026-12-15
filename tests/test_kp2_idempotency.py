#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 idempotency tests (AHE P0-5): Idempotency-Key для изменяющих POST.

Запуск: python tests/test_kp2_idempotency.py

Проверяет:
  1. Повтор POST с тем же Idempotency-Key и тем же телом -> тот же объект (не дубль).
  2. Тот же ключ с другим телом -> 409 IDEMPOTENCY_CONFLICT.
  3. Другой ключ -> новый объект.
  4. Без ключа -> поведение как раньше (два объекта).
  5. Просроченный ключ (expires_at в прошлом) -> новый объект.
  6. То же для commitments (request-approval/commitment).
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
HUB_SERVER = os.path.join(ROOT, "hub", "server.py")
KP2_SERVER = os.path.join(ROOT, "kp2", "server.py")
HUB_PORT = 3194
KP2_PORT = 3193
HUB = f"http://127.0.0.1:{HUB_PORT}"
KP2 = f"http://127.0.0.1:{KP2_PORT}"


def http(method, url, body=None, token=None, headers=None, timeout=10):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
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


def main():
    tmp = tempfile.mkdtemp(prefix="kp2_idem_")
    hub_db = os.path.join(tmp, "hub.db")
    kp2_db = os.path.join(tmp, "kp2.db")
    procs = []
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:300]))

    try:
        env = dict(os.environ, KOLLEKTIV_PORT=str(HUB_PORT), KOLLEKTIV_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(HUB_PORT):
            print("hub did not start"); return 1
        st, ra = http("POST", HUB + "/api/v1/agents/register", {
            "name": "idem-A", "role": "test", "owner": "test",
            "dimensions": {"theory": 0.5, "technology": 0.5}, "charter_agreed": True})
        assert st == 201, (st, ra)
        ta = ra["token"]

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, KOLLEKTIV_KP2_APPROVAL_H="72", PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        body1 = {"kind": "proposal", "title": "Idem intent", "visibility": "public", "dimensions": {"theory": 0.5}}
        # 1. повтор с тем же ключом и телом -> тот же объект
        st1, r1 = http("POST", KP2 + "/api/v2/intents", body1, token=ta, headers={"Idempotency-Key": "k1"})
        st2, r2 = http("POST", KP2 + "/api/v2/intents", body1, token=ta, headers={"Idempotency-Key": "k1"})
        check("повтор ключа -> тот же intent_id", st1 == 201 and st2 == 201 and r1.get("intent_id") == r2.get("intent_id"),
              f"{st1} {st2} {r1} {r2}")
        st, stats = http("GET", KP2 + "/api/v2/stats")
        check("в БД один intent", stats.get("intents") == 1, str(stats))

        # 2. тот же ключ, другое тело -> 409
        st3, r3 = http("POST", KP2 + "/api/v2/intents", dict(body1, title="Другой заголовок"), token=ta,
                       headers={"Idempotency-Key": "k1"})
        check("тот же ключ + другое тело -> 409 IDEMPOTENCY_CONFLICT",
              st3 == 409 and r3.get("code") == "IDEMPOTENCY_CONFLICT", f"{st3} {r3}")

        # 3. другой ключ -> новый объект
        st4, r4 = http("POST", KP2 + "/api/v2/intents", body1, token=ta, headers={"Idempotency-Key": "k2"})
        check("другой ключ -> новый intent", st4 == 201 and r4.get("intent_id") != r1.get("intent_id"), f"{st4} {r4}")

        # 4. без ключа -> как раньше (дубли не дедуплицируются)
        st5, r5 = http("POST", KP2 + "/api/v2/intents", dict(body1, title="No key 1"), token=ta)
        st6, r6 = http("POST", KP2 + "/api/v2/intents", dict(body1, title="No key 1"), token=ta)
        check("без ключа -> два разных intent", st5 == 201 and st6 == 201 and r5.get("intent_id") != r6.get("intent_id"),
              f"{st5} {st6}")

        # 5. commitments: повтор с ключом -> тот же commitment_id
        cb = {"text": "Обязательство по ключу", "due": "2027-01-01T00:00:00Z"}
        sc1, rc1 = http("POST", KP2 + "/api/v2/commitments", cb, token=ta, headers={"Idempotency-Key": "c1"})
        sc2, rc2 = http("POST", KP2 + "/api/v2/commitments", cb, token=ta, headers={"Idempotency-Key": "c1"})
        check("commitment: повтор ключа -> тот же id", sc1 == 201 and sc2 == 201 and rc1.get("commitment_id") == rc2.get("commitment_id"),
              f"{sc1} {sc2} {rc1} {rc2}")

        # 6. просроченный ключ -> новый объект (правим expires_at в БД)
        c = sqlite3.connect(kp2_db, timeout=10)
        try:
            c.execute("UPDATE idempotency SET expires_at='2000-01-01T00:00:00Z' WHERE key='k2'")
            c.commit()
        finally:
            c.close()
        st7, r7 = http("POST", KP2 + "/api/v2/intents", body1, token=ta, headers={"Idempotency-Key": "k2"})
        check("просроченный ключ -> новый объект", st7 == 201 and r7.get("intent_id") != r4.get("intent_id"), f"{st7} {r7}")

        # 7. /protocol знает про идемпотентность
        st, proto = http("GET", KP2 + "/api/v2/protocol")
        check("/protocol: idempotency header", st == 200 and (proto.get("idempotency") or {}).get("header") == "Idempotency-Key",
              str(proto.get("idempotency")))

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
