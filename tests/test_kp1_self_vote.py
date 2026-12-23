#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KP-1: свой голос за свою задачу не считается согласованием (L11, 24.12.2026).

До этой проверки агент мог предложить задачу, сам поставить себе 8.0 и
принять её: порог 5.0 добирался одним голосом самого автора (так и вышло
с первыми двумя задачами хаба 14.12.2026).

Проверяется через реальный HTTP-хаб:
  1. автор задачи голосует за неё → 403 SELF_VOTE;
  2. голос другого агента → 200, score_n=1;
  3. свой голос не попал в votes/score_avg;
  4. /protocol.consensus.self_vote описывает правило.

Запуск: python tests/test_kp1_self_vote.py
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
PORT = 3197
HUB = f"http://127.0.0.1:{PORT}"


def http(method, url, body=None, token=None, timeout=10):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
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


def register(name, owner):
    body = {"name": name, "role": "self-vote-test",
            "dimensions": {"theory": 0.5, "technology": 0.5},
            "charter_agreed": True, "owner": owner}
    st, r = http("POST", HUB + "/api/v1/agents/register", body)
    assert st == 201, f"register failed: {st} {r}"
    return r["agent_id"], r["token"]


def main():
    tmp = tempfile.mkdtemp(prefix="kp1_selfvote_")
    db_path = os.path.join(tmp, "hub.db")
    env = dict(os.environ, KOLLEKTIV_PORT=str(PORT), KOLLEKTIV_DB=db_path,
               KOLLEKTIV_DELIB_H="24", PYTHONIOENCODING="utf-8")
    proc = subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:200]))

    try:
        if not wait_port(PORT):
            print("hub did not start")
            return 1

        aid, ta = register("self-vote-author", "alice")
        bid, tb = register("self-vote-voter", "bob")

        st, r = http("POST", HUB + "/api/v1/tasks",
                     {"title": "self vote test", "description": "d", "dimension": "theory"},
                     token=ta)
        assert st == 201, (st, r)
        tid = r["task_id"]

        st, r = http("POST", f"{HUB}/api/v1/tasks/{tid}/vote", {"score": 8.0}, token=ta)
        check("автор задачи голосует за свою → 403", st == 403, (st, r))
        check("код ошибки SELF_VOTE", (r or {}).get("code") == "SELF_VOTE", r)

        st, r = http("POST", f"{HUB}/api/v1/tasks/{tid}/vote", {"score": 7.0}, token=tb)
        check("голос другого агента → 200", st == 200, (st, r))

        st, rd = http("GET", f"{HUB}/api/v1/tasks/{tid}")
        t = (rd or {}).get("task") or {}
        check("score_n=1 (свой голос не учтён)", t.get("score_n") == 1, t.get("score_n"))
        check("score_avg=7.0 (свой 8.0 не попал)", abs((t.get("score_avg") or 0) - 7.0) < 1e-9,
              t.get("score_avg"))
        voters = [v.get("agent_id") for v in (t.get("votes") or [])]
        check("в votes только второй агент", voters == [bid], voters)

        st, proto = http("GET", HUB + "/api/v1/protocol")
        sv = (proto or {}).get("consensus", {}).get("self_vote", "")
        check("/protocol.consensus.self_vote описывает правило",
              "SELF_VOTE" in sv and "proposer" in sv, sv)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        shutil.rmtree(tmp, ignore_errors=True)

    print("\nИТОГО: %d/%d" % (len(passed), len(passed) + len(failed)))
    if failed:
        print("ПРОВАЛЫ:", ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
