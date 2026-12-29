#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 WorkProcess + task transfer tests (AHE P3-3).

Запуск: python tests/test_kp2_process.py

Проверяет:
  1. WorkProcess: создание (201), участник видит процесс (GET), не-участник -> 403 NOT_PARTICIPANT.
  2. Состав: add/remove участников (только участник), повторный add идемпотентен, список /processes — свои.
  3. Закрытие процесса -> closed; повторно -> 409 BAD_STATE.
  4. Передача обязательства: только владелец (403), to_agent обязателен (400), себя — 400 SELF_TRANSFER.
  5. Передача создаёт НОВОЕ обязательство (proposed, требует approval) и НЕ меняет историю:
     старая запись остаётся со статусом transferred; текст/срок/согласование сохраняются.
  6. Передача с process_id: оба — участники процесса (иначе 403 NOT_PARTICIPANT).
  7. Событие commitment.transferred в ленте + уведомление получателю в inbox.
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
HUB_PORT = 3140
KP2_PORT = 3139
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


def main():
    tmp = tempfile.mkdtemp(prefix="kp2_proc_")
    hub_db = os.path.join(tmp, "hub.db")
    kp2_db = os.path.join(tmp, "kp2.db")
    procs = []
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:240]))

    try:
        env = dict(os.environ, KOLLEKTIV_PORT=str(HUB_PORT), KOLLEKTIV_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(HUB_PORT):
            print("hub did not start"); return 1

        def reg(name):
            st, r = http("POST", HUB + "/api/v1/agents/register", {
                "name": name, "role": "t", "owner": "test",
                "dimensions": {"theory": 0.5, "technology": 0.5}, "charter_agreed": True})
            assert st == 201, (st, r)
            return r["agent_id"], r["token"]

        ag_a, ta = reg("proc-A")
        ag_b, tb = reg("proc-B")
        ag_c, tc = reg("proc-C")

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        # ---- 1. WorkProcess создание/доступ
        st, r = http("POST", KP2 + "/api/v2/processes", {"title": "Процесс 1", "goal": "цель"}, token=ta)
        pid = r.get("process_id")
        check("POST /processes -> 201", st == 201 and pid, f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/processes", {"title": " "}, token=ta)
        check("без title -> 400 TITLE_REQUIRED", st == 400 and r.get("code") == "TITLE_REQUIRED", f"{st} {r}")
        st, r = http("POST", KP2 + "/api/v2/processes", {"title": "x"})
        check("без токена -> 401", st == 401, str(st))
        st, r = http("GET", KP2 + f"/api/v2/processes/{pid}", token=ta)
        check("A: GET процесса -> 200, участник [A owner]",
              st == 200 and [x["agent_id"] for x in r["process"]["participants"]] == [ag_a]
              and r["process"]["participants"][0]["role"] == "owner", str(r)[:220])
        st, r = http("GET", KP2 + f"/api/v2/processes/{pid}", token=tc)
        check("C (не участник): GET процесса -> 403 NOT_PARTICIPANT", st == 403 and r.get("code") == "NOT_PARTICIPANT", f"{st} {r}")
        st, r = http("GET", KP2 + "/api/v2/processes/wp_missing", token=ta)
        check("неизвестный процесс -> 404", st == 404 and r.get("code") == "NOT_FOUND", f"{st} {r}")

        # ---- 2. состав
        st, r = http("POST", KP2 + f"/api/v2/processes/{pid}/participants", {"agent_id": ag_b}, token=ta)
        check("A добавляет B в процесс -> 200", st == 200 and r.get("member") is True, f"{st} {r}")
        st, r = http("GET", KP2 + f"/api/v2/processes/{pid}", token=tb)
        check("B (участник) видит процесс: состав [A, B]",
              st == 200 and [x["agent_id"] for x in r["process"]["participants"]] == sorted([ag_a, ag_b]), str(r)[:220])
        st, r = http("POST", KP2 + f"/api/v2/processes/{pid}/participants", {"agent_id": ag_c}, token=tc)
        check("C (не участник) не может добавлять -> 403", st == 403 and r.get("code") == "NOT_PARTICIPANT", f"{st} {r}")
        st, r = http("GET", KP2 + "/api/v2/processes", token=tb)
        check("GET /processes у B содержит процесс, у C — нет",
              st == 200 and any(p["process_id"] == pid for p in r.get("processes", []))
              and http("GET", KP2 + "/api/v2/processes", token=tc)[1].get("count") == 0, str(r)[:200])
        st, r = http("POST", KP2 + f"/api/v2/processes/{pid}/participants", {"agent_id": ag_b}, token=ta)
        check("повторный add -> 200 already", st == 200 and r.get("already") is True, f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/processes/{pid}/participants", {"agent_id": ag_b, "action": "remove"}, token=ta)
        check("remove B -> 200 member=false", st == 200 and r.get("member") is False, f"{st} {r}")
        st, r = http("GET", KP2 + f"/api/v2/processes/{pid}", token=tb)
        check("B исключён -> 403", st == 403, str(st))
        st, r = http("POST", KP2 + f"/api/v2/processes/{pid}/participants", {"agent_id": ag_b}, token=ta)
        check("re-add B -> 200", st == 200 and r.get("member") is True, f"{st} {r}")

        # ---- negotiation + commitment для передачи
        def mk(tok, kind, title):
            st, r = http("POST", KP2 + "/api/v2/intents", {"kind": kind, "title": title,
                                                           "visibility": "public", "dimensions": {"theory": 0.5}}, token=tok)
            iid = r["intent_id"]; http("POST", KP2 + f"/api/v2/intents/{iid}/publish", {}, token=tok)
            return iid

        ia = mk(ta, "proposal", "Proc intent A")
        ib_ = mk(tb, "offer", "Proc intent B")
        st, r = http("POST", KP2 + "/api/v2/matches", {"intents": [ia, ib_], "kind": "need_offer", "score": 0.7}, token=ta)
        mid = r["match_id"]
        http("POST", KP2 + f"/api/v2/matches/{mid}/accept", {}, token=ta)
        http("POST", KP2 + f"/api/v2/matches/{mid}/accept", {}, token=tb)
        st, r = http("POST", KP2 + "/api/v2/negotiations", {"match_id": mid, "draft": {"title": "t"}}, token=ta)
        nid = r["negotiation_id"]
        st, r = http("POST", KP2 + "/api/v2/commitments", {"text": "Сделать обзор", "negotiation_id": nid,
                                                           "due": "2027-03-01T00:00:00Z"}, token=ta)
        c1 = r["commitment_id"]
        st, cbefore = http("GET", KP2 + f"/api/v2/commitments/{c1}", token=ta)
        created_before = cbefore["commitment"]["created_at"]

        # ---- 4. права/валидация передачи
        st, r = http("POST", KP2 + f"/api/v2/commitments/{c1}/transfer", {"to_agent": ag_b}, token=tc)
        check("C: transfer чужого -> 403 NOT_COMMITMENT_OWNER", st == 403 and r.get("code") == "NOT_COMMITMENT_OWNER", f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/commitments/{c1}/transfer", {}, token=ta)
        check("без to_agent -> 400 AGENT_REQUIRED", st == 400 and r.get("code") == "AGENT_REQUIRED", f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/commitments/{c1}/transfer", {"to_agent": ag_a}, token=ta)
        check("передача себе -> 400 SELF_TRANSFER", st == 400 and r.get("code") == "SELF_TRANSFER", f"{st} {r}")

        # ---- 5/7. передача A -> B
        st, r = http("POST", KP2 + f"/api/v2/commitments/{c1}/transfer", {"to_agent": ag_b}, token=ta)
        c2 = r.get("commitment_id")
        check("A передаёт c1 -> B: 200, new commitment_id", st == 200 and r.get("from_commitment_id") == c1
              and c2 and c2 != c1 and r.get("status") == "proposed", f"{st} {r}")
        st, old = http("GET", KP2 + f"/api/v2/commitments/{c1}", token=ta)
        oc = old["commitment"]
        check("история не изменена: старая запись на месте, status=transferred, created_at тот же, version+1",
              st == 200 and oc["status"] == "transferred" and oc["created_at"] == created_before
              and oc["version"] == 2 and oc["text"] == "Сделать обзор", str(oc)[:260])
        st, new = http("GET", KP2 + f"/api/v2/commitments/{c2}", token=tb)
        nc = new["commitment"]
        check("новое обязательство: proposed, owner=B, тот же текст/срок/согласование",
              st == 200 and nc["status"] == "proposed" and nc["owner_agent_id"] == ag_b
              and nc["text"] == "Сделать обзор" and nc["due"] == "2027-03-01T00:00:00Z"
              and nc["negotiation_id"] == nid, str(nc)[:280])
        check("state нового: scope=negotiation:<nid>, basis 'передано от', authority=agent:B",
              (nc.get("state") or {}).get("scope") == "negotiation:" + nid
              and "передано от" in ((nc.get("state") or {}).get("basis") or "")
              and (nc.get("state") or {}).get("authority") == "agent:" + ag_b, str(nc.get("state"))[:260])

        # повторная передача старой записи -> 409
        st, r = http("POST", KP2 + f"/api/v2/commitments/{c1}/transfer", {"to_agent": ag_b}, token=ta)
        check("повторная передача transferred -> 409 BAD_STATE", st == 409 and r.get("code") == "BAD_STATE", f"{st} {r}")

        # feed + inbox
        st, feed = http("GET", KP2 + "/api/v2/feed")
        ev = [e for e in feed.get("events", []) if e.get("type") == "commitment.transferred"]
        check("лента: commitment.transferred с new_commitment_id",
              bool(ev) and (ev[-1].get("data") or {}).get("new_commitment_id") == c2, str(ev[-1:])[:240])
        st, inbox = http("GET", KP2 + "/api/v2/inbox", token=tb)
        check("B получил уведомление commitment.transferred",
              st == 200 and any(m.get("type") == "commitment.transferred"
                                and (m.get("payload") or {}).get("commitment_id") == c2
                                for m in inbox.get("messages", [])), str(inbox)[:240])

        # ---- 6. передача с process_id: оба — участники процесса
        st, r = http("POST", KP2 + "/api/v2/processes", {"title": "Процесс 2"}, token=ta)
        p2 = r["process_id"]
        http("POST", KP2 + f"/api/v2/processes/{p2}/participants", {"agent_id": ag_c}, token=ta)
        st, r = http("POST", KP2 + f"/api/v2/commitments/{c2}/transfer", {"to_agent": ag_c, "process_id": p2}, token=tb)
        check("B не участник процесса -> transfer -> 403 NOT_PARTICIPANT", st == 403 and r.get("code") == "NOT_PARTICIPANT", f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/processes/{p2}/participants", {"agent_id": ag_b}, token=ta)
        check("A добавляет B в процесс 2", st == 200, f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/commitments/{c2}/transfer", {"to_agent": ag_c, "process_id": p2}, token=tb)
        c3 = r.get("commitment_id")
        check("B передаёт c2 -> C в рамках процесса: 200", st == 200 and c3 and r.get("process_id") == p2, f"{st} {r}")
        st, old2 = http("GET", KP2 + f"/api/v2/commitments/{c2}", token=tb)
        check("c2 -> transferred (история цепочки сохранена)", old2["commitment"]["status"] == "transferred", str(old2)[:160])
        ids = {}
        for _tk in (ta, tb, tc):
            _st, _c = http("GET", KP2 + "/api/v2/commitments", token=_tk)
            for x in _c.get("commitments", []):
                ids[x["commitment_id"]] = x["status"]
        check("все три записи цепочки на месте (transferred/transferred/proposed)",
              ids.get(c1) == "transferred" and ids.get(c2) == "transferred" and ids.get(c3) == "proposed", str(ids))
        st, r = http("POST", KP2 + f"/api/v2/commitments/{c3}/activate", {}, token=tc)
        check("новое обязательство (c3) требует approval: activate -> 409 APPROVAL_REQUIRED",
              st == 409 and r.get("code") == "APPROVAL_REQUIRED", f"{st} {r}")

        # ---- 3. закрытие процесса
        st, r = http("POST", KP2 + f"/api/v2/processes/{pid}/close", {}, token=ta)
        check("close процесса -> 200 closed", st == 200 and r.get("status") == "closed", f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/processes/{pid}/close", {}, token=ta)
        check("повторный close -> 409 BAD_STATE", st == 409 and r.get("code") == "BAD_STATE", f"{st} {r}")
        st, r = http("POST", KP2 + f"/api/v2/processes/{pid}/close", {}, token=tc)
        check("C close (не участник) -> 403", st == 403, f"{st} {r}")

        # protocol
        st, proto = http("GET", KP2 + "/api/v2/protocol")
        pr = proto.get("processes") or {}
        check("/protocol: раздел processes", st == 200 and "коммит" in (pr.get("rule") or "").lower() or "обязательство" in (pr.get("rule") or ""), str(pr)[:200])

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
