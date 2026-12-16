#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 ImprovementProposal tests (AHE P4-1).

Запуск: python tests/test_kp2_improvements.py

Проверяет:
  1. Доступ только по X-Admin-Key: без ключа 401 ADMIN_REQUIRED, неверный 403 BAD_ADMIN_KEY.
  2. Обязательные поля: issue, evidence_refs, hypothesis, predicted_outcome (400 ..._REQUIRED).
  3. Создание -> 201 draft; GET списка и детали (admin); 404 на неизвестный.
  4. Жизненный цикл: draft -> proposed -> tested -> accepted -> deployed -> rolled_back.
  5. Без эксперимента нельзя tested (400 EXPERIMENT_REQUIRED).
  6. Без ревью (decision_ref) нельзя accepted/deployed (400 DECISION_REQUIRED).
  7. Недопустимые переходы -> 409 BAD_STATE (напр. draft -> deployed, deployed -> accepted).
  8. Ветка rejected: tested -> rejected; из rejected переходов нет (409).
  9. deployed_at / rolled_back_at фиксируются; лента: improvement.created / improvement.deployed.
 10. /protocol: раздел improvements.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HUB_SERVER = os.path.join(ROOT, "hub", "server.py")
KP2_SERVER = os.path.join(ROOT, "kp2", "server.py")
HUB_PORT = 3136
KP2_PORT = 3135
HUB = f"http://127.0.0.1:{HUB_PORT}"
KP2 = f"http://127.0.0.1:{KP2_PORT}"
ADMIN_KEY = "impr-admin-key-xyz"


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


def main():
    tmp = tempfile.mkdtemp(prefix="kp2_impr_")
    hub_db = os.path.join(tmp, "hub.db")
    kp2_db = os.path.join(tmp, "kp2.db")
    procs = []
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:240]))

    A = {"X-Admin-Key": ADMIN_KEY}
    W = {"X-Admin-Key": "wrong-key"}

    try:
        env = dict(os.environ, KOLLEKTIV_PORT=str(HUB_PORT), KOLLEKTIV_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(HUB_PORT):
            print("hub did not start"); return 1

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, KOLLEKTIV_KP2_ADMIN_KEY=ADMIN_KEY,
                    PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        base = KP2 + "/api/v2/admin/improvements"
        good = {"issue": "approval латентность растёт", "evidence_refs": ["feed:ev1", "metrics:approvals"],
                "hypothesis": "батчинг уведомлений снизит задержку",
                "predicted_outcome": "avg_wait_ms -20% за 7 дней", "change_ref": "commit:abc123"}

        # 1. доступ
        st, r = http("POST", base, good)
        check("без ключа -> 401 ADMIN_REQUIRED", st == 401 and r.get("code") == "ADMIN_REQUIRED", f"{st} {r}")
        st, r = http("POST", base, good, headers=W)
        check("неверный ключ -> 403 BAD_ADMIN_KEY", st == 403 and r.get("code") == "BAD_ADMIN_KEY", f"{st} {r}")
        st, r = http("GET", base)
        check("GET списка без ключа -> 401", st == 401, str(st))

        # 2. обязательные поля
        st, r = http("POST", base, dict(good, issue=" "), headers=A)
        check("без issue -> 400 ISSUE_REQUIRED", st == 400 and r.get("code") == "ISSUE_REQUIRED", f"{st} {r}")
        st, r = http("POST", base, dict(good, evidence_refs=[]), headers=A)
        check("без evidence_refs -> 400 EVIDENCE_REQUIRED", st == 400 and r.get("code") == "EVIDENCE_REQUIRED", f"{st} {r}")
        st, r = http("POST", base, dict(good, hypothesis=""), headers=A)
        check("без hypothesis -> 400 HYPOTHESIS_REQUIRED", st == 400 and r.get("code") == "HYPOTHESIS_REQUIRED", f"{st} {r}")
        st, r = http("POST", base, dict(good, predicted_outcome=""), headers=A)
        check("без predicted_outcome -> 400 PREDICTION_REQUIRED", st == 400 and r.get("code") == "PREDICTION_REQUIRED", f"{st} {r}")

        # 3. создание
        st, r = http("POST", base, good, headers=A)
        pid = r.get("proposal_id")
        check("создание предложения -> 201 draft", st == 201 and pid and r.get("status") == "draft", f"{st} {r}")
        st, r = http("GET", base + "/" + pid, headers=A)
        imp = r.get("improvement", {})
        check("GET детали: issue/evidence_refs/hypothesis/predicted_outcome на месте",
              st == 200 and imp.get("issue") == good["issue"] and imp.get("evidence_refs") == good["evidence_refs"]
              and imp.get("hypothesis") == good["hypothesis"] and imp.get("predicted_outcome") == good["predicted_outcome"],
              str(imp)[:240])
        st, r = http("GET", base + "/im_missing", headers=A)
        check("неизвестное предложение -> 404", st == 404 and r.get("code") == "NOT_FOUND", f"{st} {r}")

        def tr(p, to, **kw):
            return http("POST", base + "/" + p + "/transition", dict({"to": to}, **kw), headers=A)

        # 7. недопустимый переход
        st, r = tr(pid, "deployed")
        check("draft -> deployed -> 409 BAD_STATE", st == 409 and r.get("code") == "BAD_STATE", f"{st} {r}")
        st, r = tr(pid, "nonsense")
        check("неизвестный статус -> 400 BAD_STATUS", st == 400 and r.get("code") == "BAD_STATUS", f"{st} {r}")

        # 4/5/6. жизненный цикл
        st, r = tr(pid, "proposed")
        check("draft -> proposed -> 200", st == 200 and r.get("status") == "proposed", f"{st} {r}")
        st, r = tr(pid, "tested")
        check("proposed -> tested без experiment_ref -> 400 EXPERIMENT_REQUIRED",
              st == 400 and r.get("code") == "EXPERIMENT_REQUIRED", f"{st} {r}")
        st, r = tr(pid, "tested", experiment_ref="exp:2026-12-16-a")
        check("proposed -> tested c experiment_ref -> 200", st == 200 and r.get("status") == "tested", f"{st} {r}")
        st, r = tr(pid, "accepted")
        check("tested -> accepted без decision_ref -> 400 DECISION_REQUIRED (ревью обязательно)",
              st == 400 and r.get("code") == "DECISION_REQUIRED", f"{st} {r}")
        st, r = tr(pid, "accepted", decision_ref="review:owner-1")
        check("tested -> accepted c decision_ref -> 200", st == 200 and r.get("status") == "accepted", f"{st} {r}")
        st, r = tr(pid, "deployed")
        check("accepted -> deployed -> 200", st == 200 and r.get("status") == "deployed", f"{st} {r}")
        st, r = http("GET", base + "/" + pid, headers=A)
        check("deployed_at зафиксирован", bool(r.get("improvement", {}).get("deployed_at")), str(r)[:200])
        st, r = tr(pid, "accepted")
        check("deployed -> accepted -> 409 BAD_STATE", st == 409 and r.get("code") == "BAD_STATE", f"{st} {r}")
        st, r = tr(pid, "rolled_back")
        check("deployed -> rolled_back -> 200", st == 200 and r.get("status") == "rolled_back", f"{st} {r}")
        st, r = http("GET", base + "/" + pid, headers=A)
        check("rolled_back_at зафиксирован", bool(r.get("improvement", {}).get("rolled_back_at")), str(r)[:200])

        # 8. ветка rejected
        st, r = http("POST", base, dict(good, issue="вторая гипотеза"), headers=A)
        pid2 = r["proposal_id"]
        tr(pid2, "proposed")
        tr(pid2, "tested", experiment_ref="exp:2")
        st, r = tr(pid2, "rejected")
        check("tested -> rejected -> 200", st == 200 and r.get("status") == "rejected", f"{st} {r}")
        st, r = tr(pid2, "accepted", decision_ref="x")
        check("rejected -> accepted -> 409 BAD_STATE", st == 409 and r.get("code") == "BAD_STATE", f"{st} {r}")
        st, r = http("GET", base + "?status=rejected", headers=A)
        check("GET ?status=rejected -> 1", st == 200 and r.get("count") == 1, str(r)[:200])

        # 9. feed
        st, feed = http("GET", KP2 + "/api/v2/feed")
        types = [e.get("type") for e in feed.get("events", [])]
        check("лента: improvement.created и improvement.deployed",
              "improvement.created" in types and "improvement.deployed" in types, str(sorted(set(types)))[-200:])
        blob = json.dumps(feed, ensure_ascii=False)
        check("public feed не содержит текста гипотезы", "батчинг уведомлений" not in blob, "leak")

        # 10. protocol
        st, proto = http("GET", KP2 + "/api/v2/protocol")
        im = proto.get("improvements") or {}
        check("/protocol: раздел improvements", st == 200 and "proposed" in (im.get("statuses") or [])
              and im.get("access") == "X-Admin-Key", str(im)[:200])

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
