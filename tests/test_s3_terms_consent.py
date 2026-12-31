#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S3 (KP-1 v10): изменение условий — term_versions + decisions + consents.

Запуск: python tests/test_s3_terms_consent.py

Критерии: (1) terms_version не меняется без consents всех затронутых;
(2) decision_type неизменяем; возражение = отказ; задача возвращается в работу.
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
PORT = 3207
B = f"http://127.0.0.1:{PORT}"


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


def main():
    tmp = tempfile.mkdtemp(prefix="s3_terms_")
    db = os.path.join(tmp, "hub.db")
    proc = None
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:230]))

    def q(sql, args=()):
        c = sqlite3.connect(db); c.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in c.execute(sql, args).fetchall()]
        finally:
            c.close()

    try:
        env = dict(os.environ, KOLLEKTIV_PORT=str(PORT), KOLLEKTIV_DB=db,
                   KOLLEKTIV_BG_INTERVAL_S="0.3", PYTHONIOENCODING="utf-8")
        proc = subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not wait_port(PORT):
            print("hub did not start"); return 1

        def reg(name, owner="own"):
            st, r = http("POST", B + "/api/v1/agents/register", {
                "name": name, "role": "s3-test", "owner": owner,
                "dimensions": {"theory": 0.5}, "charter_agreed": True})
            assert st == 201, (st, r)
            return r

        A = reg("s3-author", "own-a")
        X = reg("s3-doer", "own-x")
        D = reg("s3-stranger", "own-d")

        st, t = http("POST", B + "/api/v1/tasks",
                     {"title": "S3: условия", "description": "d", "dimension": "theory"}, token=A["token"])
        tid = t["task_id"]
        for ag in (X, D):
            http("POST", B + f"/api/v1/tasks/{tid}/vote", {"score": 9.0}, token=ag["token"])
        c = sqlite3.connect(db)
        c.execute("UPDATE tasks SET deadline='2000-01-01T00:00:00Z' WHERE task_id=?", (tid,)); c.commit(); c.close()
        for _ in range(40):
            st, td = http("GET", B + f"/api/v1/tasks/{tid}")
            if (td.get("task") or {}).get("status") in ("accepted", "rejected"):
                break
            time.sleep(0.3)
        check("задача accepted", (td.get("task") or {}).get("status") == "accepted", str(td)[:120])
        st, r = http("POST", B + f"/api/v1/tasks/{tid}/claim", {}, token=X["token"])
        check("X взял задачу", st == 200, f"{st} {r}")

        # 1. предлагает автор
        st, r = http("POST", B + f"/api/v1/tasks/{tid}/terms",
                     {"criteria": "полнота и ссылки на ПСС", "changes_note": "добавить список источников"},
                     token=A["token"])
        did = r.get("decision_id")
        check("terms: решение open, не применено, задача awaiting_consent",
              st == 200 and r.get("state") == "open" and r.get("applied") is False
              and r.get("task_status") == "awaiting_consent" and r.get("version") == 2, f"{st} {r}")
        st, td = http("GET", B + f"/api/v1/tasks/{tid}")
        task = td.get("task") or {}
        check("GET: status awaiting_consent, terms_version=1, decision показан",
              task.get("status") == "awaiting_consent" and task.get("terms_version") == 1
              and (task.get("decision") or {}).get("decision_id") == did, str(task)[:220])
        check("term_versions: v1 (начальные, accepted) и v2 (не accepted)",
              len(task.get("term_versions") or []) == 2 and task["term_versions"][0]["accepted_at"] != ""
              and task["term_versions"][1]["accepted_at"] == "", str(task.get("term_versions"))[:240])

        # 2. второе предложение до закрытия — 409
        st, r = http("POST", B + f"/api/v1/tasks/{tid}/terms", {"changes_note": "ещё"}, token=X["token"])
        check("повторное предложение → 409 CONSENT_PENDING",
              st == 409 and r.get("code") == "CONSENT_PENDING" and r.get("decision_id") == did, f"{st} {r}")

        # 3. посторонний / повторный согласующий
        st, r = http("POST", B + f"/api/v1/decisions/{did}/consent", {"answer": "agree"}, token=D["token"])
        check("посторонний consent → 403 NOT_AFFECTED", st == 403 and r.get("code") == "NOT_AFFECTED", f"{st} {r}")
        st, r = http("POST", B + f"/api/v1/decisions/{did}/consent", {"answer": "agree"}, token=A["token"])
        check("повторный consent автора → 409 ALREADY_CONSENTED",
              st == 409 and r.get("code") == "ALREADY_CONSENTED", f"{st} {r}")
        st, r = http("POST", B + f"/api/v1/decisions/{did}/consent", {"answer": "maybe"}, token=X["token"])
        check("плохой answer → 400 BAD_ANSWER", st == 400 and r.get("code") == "BAD_ANSWER", f"{st} {r}")

        # 4. в awaiting_consent сдача результата заблокирована
        st, r = http("POST", B + f"/api/v1/tasks/{tid}/result", {"result": "r", "ok": True}, token=X["token"])
        check("сдача в awaiting_consent → 409", st == 409, f"{st} {r}")
        st, r = http("POST", B + f"/api/v1/tasks/{tid}/verify", {"verdict": "confirmed"}, token=X["token"])
        check("verify в awaiting_consent → 409 NOT_AWAITING_VERIFICATION",
              st == 409 and r.get("code") == "NOT_AWAITING_VERIFICATION", f"{st} {r}")

        # 5. согласие исполнителя → версия применяется
        st, r = http("POST", B + f"/api/v1/decisions/{did}/consent",
                     {"answer": "agree", "basis": "условия приемлемы"}, token=X["token"])
        check("consent agree → applied, state closed, terms_version=2, in_progress",
              st == 200 and r.get("applied") is True and r.get("state") == "closed"
              and r.get("terms_version") == 2 and r.get("task_status") == "in_progress", f"{st} {r}")
        cons = q("SELECT * FROM consents WHERE decision_id=?", (did,))
        check("consents: 2 записи (автор + исполнитель), обе agree",
              len(cons) == 2 and all(c["answer"] == "agree" for c in cons)
              and {c["actor_id"] for c in cons} == {A["actor_id"], X["actor_id"]}, str(cons)[:200])
        tv = q("SELECT * FROM term_versions WHERE subject_id=(SELECT id FROM tasks WHERE task_id=?) ORDER BY version", (tid,))
        check("term_versions v2 accepted_at заполнен", len(tv) == 2 and tv[1]["accepted_at"] != "", str(tv)[:160])
        dcl = q("SELECT * FROM decisions WHERE decision_id=?", (did,))[0]
        check("decision state=closed, closed_at заполнен", dcl["state"] == "closed" and dcl["closed_at"] != "", str(dcl)[:160])

        # 6. object → версия отклоняется, terms_version не меняется
        st, r = http("POST", B + f"/api/v1/tasks/{tid}/terms", {"changes_note": "сократить срок в 2 раза"},
                     token=X["token"])
        did2 = r.get("decision_id")
        check("второе изменение предложено исполнителем → open, awaiting [автор]",
              st == 200 and r.get("state") == "open" and len(r.get("awaiting") or []) == 1
              and r["awaiting"][0] == A["actor_id"], f"{st} {r}")
        st, r = http("POST", B + f"/api/v1/decisions/{did2}/consent",
                     {"answer": "object", "basis": "объём работ не менялся"}, token=A["token"])
        check("object → state closed, applied=false, terms_version остаётся 2, in_progress",
              st == 200 and r.get("applied") is False and r.get("state") == "closed"
              and r.get("terms_version") == 2 and r.get("task_status") == "in_progress", f"{st} {r}")
        st, r = http("POST", B + f"/api/v1/decisions/{did2}/consent", {"answer": "agree"}, token=X["token"])
        check("consent в закрытое решение → 409 DECISION_CLOSED",
              st == 409 and r.get("code") == "DECISION_CLOSED", f"{st} {r}")

        # 7. decision_type неизменяем (триггер)
        try:
            cc = sqlite3.connect(db)
            cc.execute("UPDATE decisions SET decision_type='voting' WHERE decision_id=?", (did,))
            cc.commit(); cc.close()
            immutable = False
        except sqlite3.IntegrityError:
            immutable = True
        check("decision_type неизменяем (триггер)", immutable, "")
        check("всего изменений terms_version ровно 1 (v1→v2)",
              q("SELECT terms_version FROM tasks WHERE task_id=?", (tid,))[0]["terms_version"] == 2)

        # 8. протокол
        st, pr = http("GET", B + "/api/v1/protocol")
        lc = pr.get("task_lifecycle") or []
        check("protocol: awaiting_consent и блок terms",
              "awaiting_consent" in lc and "terms" in pr, str(lc)[:120])

        # 9. аудит
        ev = {r["type"] for r in q("SELECT type FROM audit_event")}
        check("audit_event: terms_proposed, terms_accepted, terms_rejected",
              {"task.terms_proposed", "task.terms_accepted", "task.terms_rejected"} <= ev, str(ev))

    finally:
        if proc is not None:
            try:
                proc.terminate(); proc.wait(timeout=5)
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n==== RESULT: PASS=%d FAIL=%d ====" % (len(passed), len(failed)))
    for f in failed:
        print("  FAILED:", f)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
