#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Клиент CAOS API (только stdlib).

Сессия — cookie (как в браузере): POST /api/v1/auth/login выдаёт httpOnly-cookie.
Базовый URL: https://api-caos.thinkred.ru (или env CAOS_API).

Использование:
    from caos_client import CaosClient, CaosError
    c = CaosClient()
    c.login("user@example.com", "...")   # пароль не логируется
    print(c.me()["display_name"])
    goals = c.goals()
"""
import http.cookiejar
import json
import os
import urllib.error
import urllib.request

DEFAULT_BASE = "https://api-caos.thinkred.ru"


class CaosError(Exception):
    def __init__(self, status, payload):
        self.status = status
        self.payload = payload
        msg = payload.get("detail") if isinstance(payload, dict) else str(payload)[:300]
        code = payload.get("code") if isinstance(payload, dict) else None
        super().__init__("CAOS HTTP %s%s: %s" % (status, (" [" + code + "]") if code else "", msg))


class CaosClient:
    def __init__(self, base=None, timeout=25.0):
        self.base = (base or os.environ.get("CAOS_API") or DEFAULT_BASE).rstrip("/")
        self.api = self.base + "/api/v1"
        self.timeout = timeout
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.user = None

    # ------------------------------------------------------------ HTTP
    def _request(self, method, path, data=None):
        url = self.api + path
        body = json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else None
        req = urllib.request.Request(url, data=body, method=method)
        req.add_header("Accept", "application/json")
        req.add_header("User-Agent", "kollektiv-caos-bridge/1.0")
        if body is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with self.opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            try:
                payload = json.loads(raw)
            except Exception:
                payload = raw
            raise CaosError(e.code, payload) from None

    # ------------------------------------------------------------ auth
    def login(self, email, password):
        res = self._request("POST", "/auth/login", {"email": email, "password": password})
        self.user = (res or {}).get("user")
        return res

    def me(self):
        return self._request("GET", "/auth/me")

    def health(self):
        req = urllib.request.Request(self.base + "/health",
                                     headers={"User-Agent": "kollektiv-caos-bridge/1.0"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    # ------------------------------------------------------------ goals
    def goals(self):
        return self._request("GET", "/goals") or []

    def goal(self, goal_id):
        for g in self.goals():
            if int(g.get("id")) == int(goal_id):
                return g
        return None

    def criteria(self, goal_id):
        return self._request("GET", "/goals/%d/criteria" % int(goal_id)) or []

    # ------------------------------------------------------------ results
    def results(self, goal_id):
        return self._request("GET", "/goals/%d/results" % int(goal_id)) or []

    def report_result(self, goal_id, description, expected_state="", actual_state="", task_id=None):
        body = {"description": description[:5000]}
        if expected_state:
            body["expected_state"] = expected_state[:2000]
        if actual_state:
            body["actual_state"] = actual_state[:2000]
        if task_id is not None:
            body["task_id"] = int(task_id)
        return self._request("POST", "/goals/%d/results" % int(goal_id), body)

    def attach_evidence(self, result_id, content, evidence_type="document", source=""):
        return self._request("POST", "/results/%d/evidence" % int(result_id), {
            "evidence_type": evidence_type,
            "content": content[:5000],
            "source": source[:500],
        })

    def verify_result(self, result_id, status, rationale):
        return self._request("POST", "/results/%d/verify" % int(result_id),
                             {"status": status, "rationale": rationale[:2000]})

    def evidence(self, result_id):
        return self._request("GET", "/results/%d/evidence" % int(result_id)) or []

    # ------------------------------------------------------------ ai / misc
    def ai_suggestions(self):
        return self._request("GET", "/ai/suggestions") or []

    def resolve_suggestion(self, suggestion_id, status, reason=""):
        return self._request("POST", "/ai/suggestions/%d/resolve" % int(suggestion_id),
                             {"status": status, "reason": reason[:2000]})

    def participations(self, goal_id):
        return self._request("GET", "/goals/%d/participations" % int(goal_id)) or []
