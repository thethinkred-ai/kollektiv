#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-2 facet matching tests (AHE P3-2).

Запуск: python tests/test_kp2_facets.py

Проверяет:
  1. GET /api/v2/match-candidates?intent=<id>: 401 без токена, 400 без intent, 404 неизвестный, 403 на закрытый.
  2. Кандидаты объяснимы: matches / mismatches / open_questions по фасетам kind/dimension/topic.
  3. Случаи: полное совпадение; расхождение измерений; открытый вопрос (нет измерений / нет общих тем).
  4. Запрет скалярной оценки: в ответе нет числовых score/rank/rating/similarity; scoring == "none".
  5. Приватные intent не попадают в кандидаты; порядок по ref (без рейтинга).
  6. /protocol: раздел matching.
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
HUB_PORT = 3144
KP2_PORT = 3143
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


def walk_keys(obj, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.add(k)
            walk_keys(v, out)
    elif isinstance(obj, list):
        for v in obj:
            walk_keys(v, out)


def main():
    tmp = tempfile.mkdtemp(prefix="kp2_facets_")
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

        ag_a, ta = reg("fac-A")
        ag_b, tb = reg("fac-B")
        ag_c, tc = reg("fac-C")

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start"); return 1

        def mk(tok, kind, title, text, dims, visibility="public"):
            st, r = http("POST", KP2 + "/api/v2/intents", {"kind": kind, "title": title, "text": text,
                                                           "visibility": visibility, "dimensions": dims}, token=tok)
            assert st == 201, (st, r)
            iid = r["intent_id"]
            http("POST", KP2 + f"/api/v2/intents/{iid}/publish", {}, token=tok)
            return iid

        ia = mk(ta, "problem", "Диалектика Гегеля", "нужна диалектика гегель", {"theory": 1.0})
        ib = mk(tb, "offer", "Диалектика Гегеля", "диалектика гегель ленин", {"theory": 1.0})
        ic = mk(tc, "offer", "Код на Python", "python flask api", {"technology": 1.0})
        ib2 = mk(tb, "problem", "Без весов", "галоп", {})
        ib_priv = mk(tb, "offer", "Приватное", "диалектика гегель", {"theory": 1.0}, visibility="private")

        # errors
        st, r = http("GET", KP2 + f"/api/v2/match-candidates?intent={ia}")
        check("без токена -> 401", st == 401, str(st))
        st, r = http("GET", KP2 + "/api/v2/match-candidates", token=ta)
        check("без intent -> 400 INTENT_REQUIRED", st == 400 and r.get("code") == "INTENT_REQUIRED", f"{st} {r}")
        st, r = http("GET", KP2 + "/api/v2/match-candidates?intent=in_missing", token=ta)
        check("неизвестный intent -> 404", st == 404 and r.get("code") == "NOT_FOUND", f"{st} {r}")
        st, r = http("GET", KP2 + f"/api/v2/match-candidates?intent={ib_priv}", token=ta)
        check("чужой private intent -> 403 VISIBILITY_VIOLATION", st == 403 and r.get("code") == "VISIBILITY_VIOLATION", f"{st} {r}")

        # main query
        st, r = http("GET", KP2 + f"/api/v2/match-candidates?intent={ia}", token=ta)
        cands = r.get("candidates", [])
        by_ref = {c["ref"]: c for c in cands}
        check("кандидаты получены (3), приватный исключён",
              st == 200 and r.get("count") == 3 and ("intent:" + ib_priv) not in by_ref
              and set(by_ref) == {"intent:" + ib, "intent:" + ic, "intent:" + ib2}, str(list(by_ref))[:220])
        check("порядок по ref (без рейтинга)",
              [c["ref"] for c in cands] == sorted(c["ref"] for c in cands), str([c["ref"] for c in cands])[:200])

        # full match candidate (ib)
        f = by_ref["intent:" + ib]["facets"]
        fm = {x["facet"] for x in f["matches"]}
        check("полное совпадение: matches kind/dimension/topic, mismatches и open пусты",
              fm == {"kind", "dimension", "topic"} and f["mismatches"] == [] and f["open_questions"] == [], str(f)[:260])
        check("причина совпадения объяснена (need_offer, общие измерения, общие темы)",
              all(x["ok"] is True and x["reason"] for x in f["matches"]), str(f["matches"])[:220])

        # mismatch candidate (ic)
        f = by_ref["intent:" + ic]["facets"]
        check("расхождение: dimension в mismatches (ok=false)",
              any(x["facet"] == "dimension" and x["ok"] is False for x in f["mismatches"]), str(f["mismatches"])[:200])
        check("расхождение: kind совпал, topic — открытый вопрос",
              any(x["facet"] == "kind" for x in f["matches"])
              and any(x["facet"] == "topic" for x in f["open_questions"]), str(f)[:240])

        # open questions candidate (ib2: нет измерений)
        f = by_ref["intent:" + ib2]["facets"]
        check("открытый вопрос: dimension в open_questions (нет измерений)",
              any(x["facet"] == "dimension" for x in f["open_questions"]), str(f["open_questions"])[:220])
        check("ib2: kind совпал как peer (problem↔problem)",
              any(x["facet"] == "kind" for x in f["matches"]), str(f["matches"])[:200])

        # no scalar score anywhere
        keys = set(); walk_keys(r, keys)
        bad = keys & {"score", "rank", "rating", "similarity", "confidence", "weight", "points"}
        check("запрет скалярной оценки: нет score/rank/rating/similarity и т.п.", not bad, str(bad))
        check("scoring=none в ответе", r.get("scoring") == "none", str(r.get("scoring")))

        # protocol
        st, proto = http("GET", KP2 + "/api/v2/protocol")
        m = proto.get("matching") or {}
        check("/protocol: раздел matching", st == 200 and "match-candidates" in (m.get("endpoint") or "")
              and m.get("facets") == ["kind", "dimension", "topic"], str(m)[:200])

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
