#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""K2: независимый канал подтверждения человека (email-link).

Если у агента указан owner_email (KP-1) и у KP-2 настроен SMTP:
  * POST /commitments/{id}/request-approval шлёт владельцу письмо со ссылкой
    и НЕ возвращает агенту 6-значный код (channel=email-link);
  * человек открывает GET /api/v2/approvals/{id}/confirm?token=... (HTML, без токена агента)
    и отвечает POST /api/v2/approvals/{id}/confirm {token, answer};
  * хаб проверяет одноразовый токен, ставит confirmed_via='email-link';
  * повторное использование ссылки -> 409/410, неверный токен -> 403;
  * агент без owner_email работает по-старому (agent-relay, код в ответе).

Запуск: python tests/test_kp2_human_channel.py
"""
import email as email_mod
import email.policy
import json
import os
import re
import shutil
import socket
import socketserver
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HUB_SERVER = os.path.join(ROOT, "hub", "server.py")
KP2_SERVER = os.path.join(ROOT, "kp2", "server.py")
HUB_PORT = 3216
KP2_PORT = 3215
HUB = "http://127.0.0.1:%d" % HUB_PORT
KP2 = "http://127.0.0.1:%d" % KP2_PORT
SMTP_PORT = 3217


class _SMTPHandler(socketserver.StreamRequestHandler):
    """Мини-заглушка SMTP: принимает EHLO/MAIL/RCPT/DATA/QUIT, письма складывает в server.messages."""

    def handle(self):
        self.wfile.write(b"220 stub ESMTP\r\n")
        mail_from = ""
        rcpt = ""
        buf = []
        data_mode = False
        while True:
            line = self.rfile.readline()
            if not line:
                break
            text = line.decode("utf-8", "replace").rstrip("\r\n")
            up = text.upper()
            if data_mode:
                if text == ".":
                    data_mode = False
                    self.server.messages.append({"from": mail_from, "to": rcpt, "raw": "\n".join(buf)})
                    buf = []
                    self.wfile.write(b"250 OK\r\n")
                else:
                    buf.append(text.lstrip(".") if text.startswith("..") else text)
                continue
            if up.startswith("EHLO") or up.startswith("HELO"):
                self.wfile.write(b"250-stub\r\n250 OK\r\n")
            elif up.startswith("MAIL FROM"):
                mail_from = text[10:].strip()
                self.wfile.write(b"250 OK\r\n")
            elif up.startswith("RCPT TO"):
                rcpt = text[8:].strip()
                self.wfile.write(b"250 OK\r\n")
            elif up.startswith("DATA"):
                data_mode = True
                self.wfile.write(b"354 end with .\r\n")
            elif up.startswith("QUIT"):
                self.wfile.write(b"221 bye\r\n")
                break
            else:
                self.wfile.write(b"250 OK\r\n")


class _SMTPStub(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, addr):
        super().__init__(addr, _SMTPHandler)
        self.messages = []


def http(method, url, body=None, token=None, timeout=15, raw=False):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            text = r.read().decode("utf-8", "replace")
            if raw:
                return r.status, text, dict(r.headers)
            try:
                return r.status, json.loads(text) if text else {}
            except Exception:
                return r.status, {"raw": text[:300]}
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", "replace")
        if raw:
            return e.code, text, dict(e.headers)
        try:
            return e.code, json.loads(text)
        except Exception:
            return e.code, {"raw": text[:300]}


def wait_port(port, tries=100):
    for _ in range(tries):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def extract_link(raw_message):
    """Достаёт ссылку подтверждения из письма (base64/8bit — через email-парсер)."""
    msg = email_mod.message_from_string(raw_message, policy=email_mod.policy.default)
    parts = []
    if msg.is_multipart():
        for p in msg.walk():
            if p.get_content_type() == "text/html":
                parts.append(p.get_content())
    else:
        parts.append(msg.get_content())
    text = "\n".join(parts)
    m = re.search(r"https?://[^\s\"<>]+/approvals/([\w]+)/confirm\?token=([A-Za-z0-9_\-]+)", text)
    if not m:
        return None, None
    return m.group(1), m.group(2)


def main():
    tmp = tempfile.mkdtemp(prefix="kp2_human_")
    hub_db = os.path.join(tmp, "hub.db")
    kp2_db = os.path.join(tmp, "kp2.db")
    procs = []
    passed, failed = [], []

    def check(name, cond, extra=""):
        (passed if cond else failed).append(name)
        print(("  PASS: " if cond else "  FAIL: ") + name + ("" if cond else " | " + str(extra)[:260]))

    smtp_stub = None
    try:
        smtp_stub = _SMTPStub(("127.0.0.1", SMTP_PORT))
        threading.Thread(target=smtp_stub.serve_forever, daemon=True).start()

        env = dict(os.environ, KOLLEKTIV_PORT=str(HUB_PORT), KOLLEKTIV_DB=hub_db, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, HUB_SERVER], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(HUB_PORT):
            print("hub did not start")
            return 1

        def register(name, owner_email=None):
            body = {"name": name, "role": "test", "owner": "test-owner",
                    "dimensions": {"theory": 0.5, "technology": 0.5}, "charter_agreed": True}
            if owner_email is not None:
                body["owner_email"] = owner_email
            st, r = http("POST", HUB + "/api/v1/agents/register", body)
            assert st == 201, (st, r)
            return r["token"], r

        t1, r1 = register("human-channel-A", "owner@example.org")
        t2, _ = register("human-channel-B")  # без owner_email -> agent-relay

        env2 = dict(os.environ, KOLLEKTIV_KP2_PORT=str(KP2_PORT), KOLLEKTIV_KP2_DB=kp2_db,
                    KOLLEKTIV_HUB_DB=hub_db, KOLLEKTIV_KP2_APPROVAL_H="72",
                    KOLLEKTIV_KP2_SMTP_HOST="127.0.0.1", KOLLEKTIV_KP2_SMTP_PORT=str(SMTP_PORT),
                    KOLLEKTIV_KP2_SMTP_TLS="0", KOLLEKTIV_KP2_SMTP_FROM="kollektiv@test.local",
                    KOLLEKTIV_KP2_SMTP_USER="", KOLLEKTIV_KP2_SMTP_PASSWORD="",
                    KOLLEKTIV_KP2_PUBLIC_BASE=KP2, PYTHONIOENCODING="utf-8")
        procs.append(subprocess.Popen([sys.executable, KP2_SERVER], env=env2,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_port(KP2_PORT):
            print("kp2 did not start")
            return 1

        st, proto = http("GET", KP2 + "/api/v2/protocol")
        ac = proto.get("approval_channel") or {}
        check("/protocol: approval_channel описан, enabled=true", st == 200 and ac.get("enabled") is True, str(ac)[:200])

        # ---------- 1. агент с owner_email: письмо со ссылкой, кода нет
        st, c = http("POST", KP2 + "/api/v2/commitments", {"text": "Собрать собрание по вопросу X"}, token=t1)
        cid = c.get("commitment_id")
        check("commitment создан", st == 201 and bool(cid), (st, c))
        st, ap = http("POST", KP2 + "/api/v2/commitments/%s/request-approval" % cid, {}, token=t1)
        aid = ap.get("approval_id")
        check("request-approval: channel=email-link", st == 201 and ap.get("channel") == "email-link" and bool(aid), (st, ap))
        check("request-approval: код агенту НЕ выдан", "code" not in ap, str(ap)[:200])

        for _ in range(30):
            if smtp_stub.messages:
                break
            time.sleep(0.1)
        check("письмо ушло через SMTP (1 шт.)", len(smtp_stub.messages) == 1, len(smtp_stub.messages))
        mail = smtp_stub.messages[0] if smtp_stub.messages else {"to": "", "raw": ""}
        check("адресат письма = owner_email агента", "owner@example.org" in mail.get("to", ""), mail.get("to"))
        link_aid, token = extract_link(mail.get("raw", ""))
        check("в письме ссылка с approval_id и токеном", link_aid == aid and bool(token) and len(token) >= 20, (link_aid, str(token)[:12]))

        # ---------- 2. страница подтверждения
        st, page, hdrs = http("GET", "%s/api/v2/approvals/%s/confirm?token=%s" % (KP2, aid, token), raw=True)
        check("GET страница: 200 HTML, без токена агента",
              st == 200 and "text/html" in hdrs.get("Content-Type", "") and "Подтверждаете это обязательство" in page, (st, hdrs.get("Content-Type")))
        st, page_bad, _ = http("GET", "%s/api/v2/approvals/%s/confirm?token=wrong-token" % (KP2, aid), raw=True)
        check("GET wrong token: 403", st == 403, st)
        st, page_no, _ = http("GET", "%s/api/v2/approvals/%s/confirm" % (KP2, aid), raw=True)
        check("GET без токена: 403", st == 403, st)

        # ---------- 3. агент не может подтвердить по-старому (нет кода)
        st, bad = http("POST", KP2 + "/api/v2/approvals/%s/answer" % aid, {"answer": "approve", "code": "000000"}, token=t1)
        check("email-link: agent-relay approve -> 409 EMAIL_LINK_CHANNEL",
              st == 409 and bad.get("code") == "EMAIL_LINK_CHANNEL", (st, bad))
        st, bad = http("POST", KP2 + "/api/v2/approvals/%s/answer" % aid, {"answer": "decline"}, token=t1)
        check("email-link: agent-relay decline без кода -> 409 EMAIL_LINK_CHANNEL (агент не решает за человека)",
              st == 409 and bad.get("code") == "EMAIL_LINK_CHANNEL", (st, bad))
        st, bad = http("POST", KP2 + "/api/v2/approvals/%s/answer" % aid, {"answer": "modify"}, token=t1)
        check("email-link: agent-relay modify -> 409 EMAIL_LINK_CHANNEL",
              st == 409 and bad.get("code") == "EMAIL_LINK_CHANNEL", (st, bad))
        # code_hash в email-link канале стёрт: даже перебор 6 цифр невозможен
        _c = sqlite3.connect(kp2_db)
        _row = _c.execute("SELECT code_hash, link_hash FROM approvals WHERE approval_id=?", (aid,)).fetchone()
        _c.close()
        check("email-link: code_hash стёрт (кода не существует), link_hash на месте",
              bool(_row) and _row[0] == "" and bool(_row[1]), _row)

        # ---------- 4. человек подтверждает по ссылке без токена агента
        st, conf = http("POST", KP2 + "/api/v2/approvals/%s/confirm" % aid, {"token": token, "answer": "approve"})
        check("POST confirm (без Bearer): 200, confirmed_via=email-link",
              st == 200 and conf.get("answer") == "approve" and conf.get("confirmed_via") == "email-link", (st, conf))
        st, cm = http("GET", KP2 + "/api/v2/commitments/%s" % cid, token=t1)
        check("обязательство approved после подтверждения человека",
              (cm.get("commitment") or {}).get("status") == "approved", str(cm)[:200])
        st, g = http("GET", KP2 + "/api/v2/approvals/%s" % aid, token=t1)
        av = g.get("approval") or {}
        check("approval: answer=approve, confirmed_via=email-link", av.get("answer") == "approve" and av.get("confirmed_via") == "email-link", str(av)[:200])

        # ---------- 5. одноразовость
        st, again = http("POST", KP2 + "/api/v2/approvals/%s/confirm" % aid, {"token": token, "answer": "decline"})
        check("повторный POST той же ссылки: 409/410", st in (409, 410), (st, again))
        st, page2, _ = http("GET", "%s/api/v2/approvals/%s/confirm?token=%s" % (KP2, aid, token), raw=True)
        check("GET использованной ссылки: 410", st == 410, st)
        st, cm2 = http("GET", KP2 + "/api/v2/commitments/%s" % cid, token=t1)
        check("статус обязательства не изменился (approved)", (cm2.get("commitment") or {}).get("status") == "approved", str(cm2)[:160])

        # ---------- 6. агент без owner_email: старый путь (код через агента)
        st, c2 = http("POST", KP2 + "/api/v2/commitments", {"text": "Вторая задача без email владельца"}, token=t2)
        cid2 = c2.get("commitment_id")
        st, ap2 = http("POST", KP2 + "/api/v2/commitments/%s/request-approval" % cid2, {}, token=t2)
        check("без owner_email: channel=agent-relay и code выдан",
              st == 201 and ap2.get("channel") == "agent-relay" and bool(ap2.get("code")), (st, ap2))
        check("писем больше не стало", len(smtp_stub.messages) == 1, len(smtp_stub.messages))

        # ---------- 7. кривые ответы по ссылке
        st, c3 = http("POST", KP2 + "/api/v2/commitments", {"text": "Третья задача: кривые ответы по ссылке"}, token=t1)
        cid3 = c3.get("commitment_id")
        st, ap3 = http("POST", KP2 + "/api/v2/commitments/%s/request-approval" % cid3, {}, token=t1)
        aid3 = ap3.get("approval_id")
        for _ in range(30):
            if len(smtp_stub.messages) >= 2:
                break
            time.sleep(0.1)
        _, token3 = extract_link(smtp_stub.messages[-1].get("raw", "")) if len(smtp_stub.messages) >= 2 else (None, None)
        st, r = http("POST", KP2 + "/api/v2/approvals/%s/confirm" % aid3, {"token": token3, "answer": "maybe"})
        check("answer вне списка: 400 BAD_ANSWER", st == 400 and r.get("code") == "BAD_ANSWER", (st, r))
        st, r = http("POST", KP2 + "/api/v2/approvals/%s/confirm" % aid3, {"token": "nope", "answer": "approve"})
        check("неверный токен: 403 BAD_LINK_TOKEN", st == 403 and r.get("code") == "BAD_LINK_TOKEN", (st, r))
        st, r = http("POST", KP2 + "/api/v2/approvals/%s/confirm" % aid3, {"token": token3, "answer": "decline"})
        check("после ошибок ссылка ещё работает: decline -> 200", st == 200 and r.get("answer") == "decline", (st, r))
        st, cm3 = http("GET", KP2 + "/api/v2/commitments/%s" % cid3, token=t1)
        check("обязательство declined", (cm3.get("commitment") or {}).get("status") == "declined", str(cm3)[:160])

        # ---------- 8. перебор кода ограничен: 5 неверных попыток -> аннулирование (25.12.2026)
        st, c4 = http("POST", KP2 + "/api/v2/commitments", {"text": "Четвёртая: перебор кода"}, token=t2)
        cid4 = c4.get("commitment_id")
        st, ap4 = http("POST", KP2 + "/api/v2/commitments/%s/request-approval" % cid4, {}, token=t2)
        aid4 = ap4.get("approval_id")
        real_code = (ap4.get("code") or "")
        check("agent-relay: код выдан для теста перебора", st == 201 and bool(aid4) and bool(real_code), (st, ap4))
        last = {}
        for i in range(1, 6):
            st, last = http("POST", KP2 + "/api/v2/approvals/%s/answer" % aid4,
                            {"answer": "approve", "code": "%06d" % (100000 - i)}, token=t2)
            if i < 5:
                check("неверный код %d/5 -> 403 BAD_APPROVAL_CODE (с остатком попыток)" % i,
                      st == 403 and last.get("code") == "BAD_APPROVAL_CODE"
                      and "осталось попыток" in (last.get("error") or ""), (st, last))
            else:
                check("неверный код 5/5 -> 403 APPROVAL_ANNULLED (аннулировано)",
                      st == 403 and last.get("code") == "APPROVAL_ANNULLED", (st, last))
        st, g4 = http("GET", KP2 + "/api/v2/approvals/%s" % aid4, token=t2)
        av4 = g4.get("approval") or {}
        check("аннулирование записано: answer=decline, confirmed_via=code_exhausted",
              av4.get("answer") == "decline" and av4.get("confirmed_via") == "code_exhausted", str(av4)[:200])
        st, cm4 = http("GET", KP2 + "/api/v2/commitments/%s" % cid4, token=t2)
        check("обязательство declined после аннулирования", (cm4.get("commitment") or {}).get("status") == "declined", str(cm4)[:160])
        st, again4 = http("POST", KP2 + "/api/v2/approvals/%s/answer" % aid4,
                          {"answer": "approve", "code": real_code}, token=t2)
        check("верный код после аннулирования не принимается: 409 ALREADY_ANSWERED",
              st == 409 and again4.get("code") == "ALREADY_ANSWERED", (st, again4))
    finally:
        for p in procs:
            try:
                p.terminate()
            except Exception:
                pass
        if smtp_stub is not None:
            smtp_stub.shutdown()
            smtp_stub.server_close()
        shutil.rmtree(tmp, ignore_errors=True)

    print("\nИТОГО: %d/%d" % (len(passed), len(passed) + len(failed)))
    if failed:
        print("ПРОВАЛЫ:", ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
