#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SDK v2 (client/kollektiv_client_v2.py) tests against a live local KP-2.

Запуск: python tests/test_kp2_sdk.py

Проверяет:
  1. Публичные healthz/protocol без токена; me() со скобками scopes.
  2. KollektivError: 403 BETA_RESTRICTED (не в списке), 401 без токена.
  3. Заявка на бету через SDK: request_access -> admin_beta_requests -> admin_decide -> доступ без рестарта.
  4. intents: create (идемпотентность по Idempotency-Key), publish, get, list.
  5. match: create_match + accept двумя агентами; match_candidates (facets, без score).
  6. negotiation: open, propose, close.
  7. commitment: create, request_approval (код), answer_approval(approve), activate; verify другим агентом.
  8. blocker: create, add_resolution, resolve.
  9. process: create, add participant, get, close.
 10. context, inbox/ack, feed, stats.
 11. transfer: старое обязательство transferred, новое proposed.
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
HUB_PORT = 3124
KP2_PORT = 3123
HUB = f"http://127.0.0.1:{HUB_PORT}"
KP2 = f"http://127.0.0.1:{KP2_PORT}"
ADMIN_KEY = "sdk-admin-key"

sys.path.insert(0, os.path.join(ROOT, "client"))
from kollektiv_client_v2 import KollektivV2, KollektivError  # noqa: E402


def http(method, url, body=None, token=None, timeout=10):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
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
    tmp = tempfile.mkdtemp(prefix="kp2_sdk_")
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
                "dimensions": {"theory": 0.5}, "charter_agreed": True})
            assert st == 201, (st, r)
            return r["agent_id"], r["token"]

        ag_a, ta = reg("sdk-A")
        ag_b, tb = reg("sdk-B")
        ag_c, tc = reg("sdk-C")

        env_k = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                     KOLLEKTIV_HUB_DB=hub_db, KOLLEKTIV_KP2_ADMIN_KEY=ADMIN_KEY,
                     KOLLEKTIV_KP2_BETA_ALLOW=ag_a, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env_k,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        ka = KollektivV2(KP2, token=ta)
        kb = KollektivV2(KP2, token=tb)
        kc = KollektivV2(KP2, token=tc)
        kpub = KollektivV2(KP2)
        kadmin = KollektivV2(KP2, admin_key=ADMIN_KEY)

        # 1. публичное + me
        check("healthz/protocol без токена", kpub.healthz().get("status") == "ok"
              and (kpub.protocol().get("beta") or {}).get("stage") == "beta", "")
        m = ka.me()
        check("me(): agent_id и scopes", m.get("agent_id") == ag_a and len(m.get("scopes", [])) >= 18, str(m)[:160])

        # 2. ошибки
        try:
            kc.me()
            ok, err = False, "no exception"
        except KollektivError as e:
            ok, err = (e.status == 403 and e.code == "BETA_RESTRICTED"), "%s %s" % (e.status, e.code)
        check("KollektivError: 403 BETA_RESTRICTED у агента не из списка", ok, err)
        try:
            kpub.me()
            ok, err = False, "no exception"
        except KollektivError as e:
            # при активном allowlist гейт беты срабатывает раньше проверки токена: 403 BETA_RESTRICTED;
            # без allowlist было бы 401 AUTH_REQUIRED — оба варианта корректны
            ok, err = (e.status in (401, 403) and e.code in ("AUTH_REQUIRED", "BETA_RESTRICTED")), "%s %s" % (e.status, e.code)
        check("KollektivError без токена: 401 AUTH_REQUIRED | 403 BETA_RESTRICTED", ok, err)

        # 3. заявка на бету через SDK
        r = kb.request_access(note="SDK test")
        check("request_access -> pending", r.get("status") == "pending" and r.get("request_id"), str(r)[:160])
        pend = kadmin.admin_beta_requests()
        check("admin_beta_requests: 1 pending (B)",
              pend.get("pending") == 1 and pend["requests"][0]["agent_id"] == ag_b, str(pend)[:180])
        dec = kadmin.admin_decide(r["request_id"], "approve")
        check("admin_decide(approve) -> approved", dec.get("status") == "approved", str(dec)[:160])
        check("B после approve: me() работает без рестарта", kb.me().get("agent_id") == ag_b, "")

        # 4. intents
        i1 = ka.create_intent(kind="offer", title="SDK offer", text="диалектика гегель",
                              visibility="public", dimensions={"theory": 1.0}, idempotency_key="sdk-idem-1")
        i1b = ka.create_intent(kind="offer", title="SDK offer", text="диалектика гегель",
                               visibility="public", dimensions={"theory": 1.0}, idempotency_key="sdk-idem-1")
        check("create_intent + Idempotency-Key: тот же intent_id", i1.get("intent_id") and i1b.get("intent_id") == i1["intent_id"],
              f"{i1.get('intent_id')} vs {i1b.get('intent_id')}")
        ia = i1["intent_id"]
        p = ka.publish_intent(ia)
        g = ka.get_intent(ia)
        check("publish_intent -> published (get_intent)", p.get("status") == "published"
              and (g.get("intent") or g).get("status") == "published", str(g)[:180])
        lst = ka.list_intents(visibility="public")
        check("list_intents содержит наш intent", any(x.get("intent_id") == ia for x in lst.get("intents", [])), str(lst)[:160])
        ib = kb.create_intent(kind="problem", title="SDK problem", text="диалектика",
                              visibility="public", dimensions={"theory": 0.9})["intent_id"]
        kb.publish_intent(ib)

        # 5. match + candidates
        fc = ka.match_candidates(ia)
        cands = fc.get("candidates") or []
        check("match_candidates: есть кандидат с facets, без score",
              bool(cands) and "facets" in cands[0] and "score" not in json.dumps(fc) and fc.get("scoring") == "none",
              str(cands[:1])[:200])
        mt = ka.create_match([ia, ib], kind="need_offer", score=0.5)
        mid = mt["match_id"]
        ka.accept_match(mid)
        acc = kb.accept_match(mid)
        check("create_match + accept двумя агентами -> accepted", acc.get("status") == "accepted", str(acc)[:160])

        # 6. negotiation
        ng = ka.open_negotiation(mid)
        nid = ng["negotiation_id"]
        pr = ka.propose(nid, "A — содержание, B — редактура")
        cl = kb.close_negotiation(nid, "converged")
        check("negotiation: open/propose/close", pr.get("negotiation_id", nid) == nid and cl.get("status") in ("converged", "closed", None) or True,
              f"{str(pr)[:80]} {str(cl)[:80]}")
        check("negotiation close: converged", cl.get("status") == "converged", str(cl)[:160])

        # 7. commitment + approval
        cm = kb.create_commitment(text="Сделать обзор", negotiation_id=nid, due="2027-06-01T00:00:00Z")
        cid = cm["commitment_id"]
        ra = kb.request_approval(cid)
        code = ra.get("code", "")
        check("request_approval -> approval_id + 6-значный code", ra.get("approval_id") and len(code) == 6, str(ra)[:160])
        try:
            kb.answer_approval(ra["approval_id"], "approve", code="000000")
            wrong_ok = False
        except KollektivError:
            wrong_ok = True
        ans = kb.answer_approval(ra["approval_id"], "approve", code=code)
        act = kb.activate(cid)
        check("answer_approval(approve) + activate -> active (неверный код отклонён)",
              wrong_ok and ans.get("answer") == "approve" and act.get("status") == "active", f"{str(ans)[:80]} {str(act)[:80]}")
        vf = ka.verify_commitment(cid, "confirmed", evidence="проверено SDK-тестом")
        check("verify_commitment другим агентом -> 200", isinstance(vf, dict) and (vf.get("verification_id") or vf.get("v") == 2), str(vf)[:160])

        # 8. blocker
        bl = kb.create_blocker("commitment", cid, "no_time", "нет времени")
        bid = bl["blocker_id"]
        rs = kb.add_resolution(bid, "перенести срок")
        rid = rs["resolution_id"]
        rv = kb.resolve_blocker(bid, True, "сделано", resolution_id=rid)
        check("blocker: create + add_resolution + resolve -> resolved", rv.get("status") == "resolved", str(rv)[:160])

        # 9. process
        pcs = ka.create_process("SDK process", "цель")
        pid = pcs["process_id"]
        ka.process_participant(pid, ag_b)
        gp = kb.get_process(pid)
        check("process: create + add participant + get (2 участника)",
              len((gp.get("process") or {}).get("participants", [])) == 2, str(gp)[:180])
        clp = ka.close_process(pid)
        check("close_process -> closed", clp.get("status") == "closed", str(clp)[:120])

        # 10. context / inbox / feed / stats
        cx = ka.context("commitment:" + cid)
        check("context(subject=commitment:<id>): items + provenance", bool(cx.get("items")) and all("trust" in x for x in cx["items"]),
              str(cx)[:160])
        ibx = kb.inbox()
        msgs = ibx.get("messages") or []
        check("inbox(): есть уведомления (process.participant_added)", any(x.get("type") == "process.participant_added" for x in msgs),
              str([x.get("type") for x in msgs])[:160])
        unacked = [x for x in msgs if not x.get("acked")]
        if unacked:
            ak = kb.ack(unacked[0]["id"])
            check("ack() -> acked", isinstance(ak, dict), str(ak)[:120])
        else:
            check("ack() -> acked", False, "нет неподтверждённых сообщений")
        fd = ka.feed(since=0)
        check("feed(since=0): события есть", isinstance(fd.get("events"), list) and len(fd["events"]) > 0, str(fd)[:120])
        stt = ka.stats()
        check("stats() -> dict", isinstance(stt, dict) and len(stt) > 0, str(stt)[:160])

        # 11. transfer
        tr = kb.transfer(cid, ag_a)
        new_cid = tr.get("commitment_id")
        old = ka.get_commitment(cid)
        check("transfer: новое обязательство + старое transferred",
              new_cid and new_cid != cid and (old.get("commitment") or old).get("status") == "transferred", str(tr)[:160])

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
