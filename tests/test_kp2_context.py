#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 context packet tests (AHE P2-1).

Запуск: python tests/test_kp2_context.py

Проверяет:
  1. GET /api/v2/context: 401 без токена, 400 BAD_SUBJECT, 404 NOT_FOUND.
  2. Пакет по intent: subject первым, связи (match, negotiation, commitment, approval, blocker), provenance.
  3. Видимость: private-draft intent чужому -> 403; в пакете по match не появляется и текст не утекает; владелец видит.
  4. Лимиты: max_items -> truncated; max_bytes -> bytes <= max_bytes и truncated.
  5. /protocol содержит раздел context.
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
HUB_PORT = 3168
KP2_PORT = 3167
HUB = f"http://127.0.0.1:{HUB_PORT}"
KP2 = f"http://127.0.0.1:{KP2_PORT}"
SECRET = "SECRET-PRIV-TEXT"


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
    tmp = tempfile.mkdtemp(prefix="kp2_ctx_")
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

        ag_a, ta = reg("ctx-A")
        ag_b, tb = reg("ctx-B")
        ag_c, tc = reg("ctx-C")

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        # --- data
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "Ctx A", "text": "public text A",
                                                       "visibility": "public", "dimensions": {"theory": 0.5}}, token=ta)
        ia = r["intent_id"]; http("POST", KP2 + f"/api/v2/intents/{ia}/publish", {}, token=ta)
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "proposal", "title": "Ctx A priv", "text": SECRET,
                                                       "visibility": "private", "dimensions": {"theory": 0.5}}, token=ta)
        ipriv = r["intent_id"]
        st, r = http("POST", KP2 + "/api/v2/intents", {"kind": "offer", "title": "Ctx B", "text": "text B",
                                                       "visibility": "public", "dimensions": {"theory": 0.5}}, token=tb)
        ib = r["intent_id"]; http("POST", KP2 + f"/api/v2/intents/{ib}/publish", {}, token=tb)

        st, r = http("POST", KP2 + "/api/v2/matches", {"intents": [ia, ib], "kind": "need_offer",
                                                       "score": 0.8, "rationale": "ctx"}, token=ta)
        mid = r["match_id"]
        http("POST", KP2 + f"/api/v2/matches/{mid}/accept", {}, token=ta)
        http("POST", KP2 + f"/api/v2/matches/{mid}/accept", {}, token=tb)
        st, r = http("POST", KP2 + "/api/v2/negotiations", {"match_id": mid, "draft": {"title": "t"}}, token=ta)
        nid = r["negotiation_id"]
        http("POST", KP2 + f"/api/v2/negotiations/{nid}/propose", {"text": "вариант B"}, token=tb)
        st, r = http("POST", KP2 + "/api/v2/commitments", {"text": "Сделать отчёт", "negotiation_id": nid,
                                                           "due": "2027-01-01T00:00:00Z"}, token=ta)
        cid = r["commitment_id"]
        st, r = http("POST", KP2 + f"/api/v2/commitments/{cid}/request-approval", {}, token=ta)
        aid, code = r["approval_id"], r["code"]
        http("POST", KP2 + f"/api/v2/approvals/{aid}/answer", {"answer": "approve", "code": code}, token=tb)
        st, r = http("POST", KP2 + "/api/v2/blockers", {"subject_type": "commitment", "subject_id": cid,
                                                        "type": "no_time", "summary": "Нет времени"}, token=ta)
        bid = r["blocker_id"]
        # match с приватным intent (для проверки утечки)
        st, r = http("POST", KP2 + "/api/v2/matches", {"intents": [ipriv, ib], "kind": "need_offer",
                                                       "score": 0.5, "rationale": "priv-mix"}, token=ta)
        mid2 = r["match_id"]

        # 1. basics
        st, b = http("GET", KP2 + "/api/v2/context?subject=intent:" + ia)
        check("без токена -> 401", st == 401, f"{st} {b}")
        st, b = http("GET", KP2 + "/api/v2/context?subject=nocolon", token=ta)
        check("subject без ':' -> 400 BAD_SUBJECT", st == 400 and b.get("code") == "BAD_SUBJECT", f"{st} {b}")
        st, b = http("GET", KP2 + "/api/v2/context?subject=intent:in_missing", token=ta)
        check("неизвестный subject -> 404 NOT_FOUND", st == 404 and b.get("code") == "NOT_FOUND", f"{st} {b}")

        # 2. packet for intent (A)
        st, p = http("GET", KP2 + "/api/v2/context?subject=intent:" + ia, token=ta)
        items = p.get("items", [])
        refs = [i["ref"] for i in items]
        check("A: context(intent) -> 200, subject первым", st == 200 and refs and refs[0] == "intent:" + ia, str(refs)[:200])
        check("A: в пакете match/negotiation/commitment/approval/blocker",
              ("match:" + mid) in refs and ("negotiation:" + nid) in refs and ("commitment:" + cid) in refs
              and ("approval:" + aid) in refs and ("blocker:" + bid) in refs, str(refs)[:260])
        need = {"type", "ref", "version", "text", "source", "trust"}
        check("каждый item: type/ref/version/text/source/trust",
              bool(items) and all(need.issubset(set(i.keys())) for i in items), str(items[:1])[:200])
        check("trust=untrusted_agent_text, version — целое, source непустой",
              all(i["trust"] == "untrusted_agent_text" and isinstance(i["version"], int) and i["version"] >= 1 and i["source"] for i in items),
              str(items[:1])[:220])
        it_ia = next((i for i in items if i["ref"] == "intent:" + ia), None)
        check("provenance: intent version=2 (после publish), source=kp2.intents",
              it_ia is not None and it_ia["version"] == 2 and it_ia["source"] == "kp2.intents", str(it_ia)[:200])

        # 3. privacy
        st, b = http("GET", KP2 + "/api/v2/context?subject=intent:" + ipriv, token=tc)
        check("C: private intent -> 403 VISIBILITY_VIOLATION", st == 403 and b.get("code") == "VISIBILITY_VIOLATION", f"{st} {b}")
        st, p = http("GET", KP2 + "/api/v2/context?subject=intent:" + ia, token=tc)
        refs_c = [i["ref"] for i in p.get("items", [])]
        check("C: в пакете по public intent НЕТ private intent", ("intent:" + ipriv) not in refs_c, str(refs_c)[:220])
        check("C: текст private intent не утёк", SECRET not in json.dumps(p, ensure_ascii=False), "leak")
        st, p = http("GET", KP2 + "/api/v2/context?subject=match:" + mid2, token=tc)
        refs_c2 = [i["ref"] for i in p.get("items", [])]
        check("C: context(match с private) -> 200 без private intent и без утечки",
              st == 200 and ("intent:" + ipriv) not in refs_c2 and SECRET not in json.dumps(p, ensure_ascii=False),
              f"{st} {str(refs_c2)[:200]}")
        st, p = http("GET", KP2 + "/api/v2/context?subject=intent:" + ipriv, token=ta)
        check("A (владелец): private intent в пакете есть", st == 200 and any(i["ref"] == "intent:" + ipriv for i in p.get("items", [])),
              f"{st} {str(p)[:160]}")

        # 4. limits
        st, p = http("GET", KP2 + "/api/v2/context?subject=intent:" + ia + "&max_items=1", token=ta)
        check("max_items=1 -> count=1, truncated=true", st == 200 and p.get("count") == 1 and p.get("truncated") is True,
              f"{st} {p.get('count')} {p.get('truncated')}")
        st, p = http("GET", KP2 + "/api/v2/context?subject=intent:" + ia + "&max_bytes=400", token=ta)
        check("max_bytes=400 -> bytes <= 400 и truncated=true", st == 200 and p.get("bytes", 9999) <= 400 and p.get("truncated") is True,
              f"{st} bytes={p.get('bytes')} trunc={p.get('truncated')}")

        # 5. protocol
        st, proto = http("GET", KP2 + "/api/v2/protocol")
        ctx = proto.get("context") or {}
        check("/protocol: раздел context", st == 200 and "context" in proto and ctx.get("endpoint", "").startswith("GET /api/v2/context"),
              str(ctx)[:160])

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
