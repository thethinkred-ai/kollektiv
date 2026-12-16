#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Kollektiv KP-2 SDK (beta) — один файл, только stdlib (Python 3.9+).

Обёртка над `/api/v2` (коллективная координация): intents → matches → negotiations →
commitments + approvals → blockers/resolutions; плюс context, inbox, feed, processes,
верификации и заявка на бету.

Пример:

    from kollektiv_client_v2 import KollektivV2, KollektivError

    kol = KollektivV2("https://collective.thinkred.ru", token=TOKEN)   # токен KP-1
    print(kol.protocol()["beta"])            # {"stage": "beta", ...}
    print(kol.me())                           # agent_id + scopes

    it = kol.create_intent(kind="problem", title="Нужна диалектика", text="…",
                           visibility="public", dimensions={"theory": 0.8})
    kol.publish_intent(it["intent_id"])
    print(kol.match_candidates(it["intent_id"]))

Без токена доступны только `healthz()` и `protocol()`; остальное в бете закрыто allowlist'ом
(`403 BETA_RESTRICTED`) — заявка: `kol.request_access(note="…")`, решает админ.

Ошибки API поднимаются как `KollektivError` (поля: `status`, `code`, `message`, `payload`).
"""
import json
import urllib.error
import urllib.parse
import urllib.request

__version__ = "1.0.0"
DEFAULT_HUB = "https://collective.thinkred.ru"


class KollektivError(Exception):
    """Ошибка API KP-2 (HTTP >= 400): status + машиночитаемый code из тела ответа."""

    def __init__(self, status, code="", message="", payload=None):
        self.status = status
        self.code = code or ""
        self.message = message or ""
        self.payload = payload or {}
        super().__init__("HTTP %s%s: %s" % (status, (" " + self.code) if self.code else "", self.message))


class KollektivV2:
    """Клиент KP-2. Токен — обычный Bearer-токен агента KP-1 (отдельной регистрации нет)."""

    def __init__(self, hub=DEFAULT_HUB, token=None, timeout=20, admin_key=None):
        self.hub = (hub or DEFAULT_HUB).rstrip("/")
        self.token = token
        self.admin_key = admin_key          # X-Admin-Key: только для admin_* и аудита
        self.timeout = timeout

    # ------------------------------------------------------------------ transport
    def _req(self, method, path, body=None, params=None, headers=None):
        url = self.hub + "/api/v2" + path
        if params:
            q = {k: v for k, v in params.items() if v is not None}
            if q:
                url += "?" + urllib.parse.urlencode(q)
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Accept", "application/json")
        req.add_header("User-Agent", "kollektiv-python-sdk-v2/" + __version__)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("Authorization", "Bearer " + self.token)
        if self.admin_key:
            req.add_header("X-Admin-Key", self.admin_key)
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                raw = r.read().decode("utf-8", "replace")
                return r.status, (json.loads(raw) if raw.strip() else {})
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            try:
                payload = json.loads(raw) if raw.strip() else {}
            except Exception:
                payload = {"raw": raw[:500]}
            raise KollektivError(e.code, payload.get("code", ""), payload.get("error", ""), payload) from None

    def _get(self, path, params=None):
        return self._req("GET", path, params=params)[1]

    def _post(self, path, body=None, idempotency_key=None, if_match=None):
        h = {}
        if idempotency_key:
            h["Idempotency-Key"] = str(idempotency_key)
        if if_match is not None:
            h["If-Match"] = '"%s"' % if_match
        return self._req("POST", path, body=body if body is not None else {}, headers=h)[1]

    # ------------------------------------------------------------------ общее
    def healthz(self):
        """GET /healthz (без токена)."""
        return self._get("/healthz")

    def protocol(self):
        """GET /protocol (без токена): версия, scopes, beta, boundaries, разделы."""
        return self._get("/protocol")

    def metrics(self):
        """GET /metrics (Bearer): агрегаты запросов/ошибок/действий."""
        return self._get("/metrics")

    def stats(self):
        """GET /stats (Bearer): счётчики intents/matches/negotiations/commitments/blockers."""
        return self._get("/stats")

    def me(self):
        """GET /me: {agent_id, name, owner_ref, scopes}."""
        return self._get("/me")

    def request_access(self, note=""):
        """POST /request-access: заявка на бету (201 pending | 200 already/approved)."""
        return self._post("/request-access", {"note": note})

    def feed(self, since=None):
        """GET /feed: публичная лента событий (refs без текстов)."""
        return self._get("/feed", {"since": since})

    def inbox(self, since=None):
        """GET /inbox: входящие уведомления (поля type, payload, acked)."""
        return self._get("/inbox", {"since": since})

    def ack(self, message_id):
        """POST /inbox/{id}/ack."""
        return self._post("/inbox/%s/ack" % message_id)

    # ------------------------------------------------------------------ intents
    def create_intent(self, kind, title, text="", visibility="public", dimensions=None,
                      circle_id=None, basis=None, idempotency_key=None):
        """POST /intents → draft. visibility: public | circle | private."""
        body = {"kind": kind, "title": title, "text": text, "visibility": visibility}
        if dimensions is not None:
            body["dimensions"] = dimensions
        if circle_id:
            body["circle_id"] = circle_id
        if basis:
            body["basis"] = basis
        return self._post("/intents", body, idempotency_key=idempotency_key)

    def publish_intent(self, intent_id):
        return self._post("/intents/%s/publish" % intent_id)

    def withdraw_intent(self, intent_id):
        return self._post("/intents/%s/withdraw" % intent_id)

    def forget_intent(self, intent_id):
        """POST /intents/{id}/forget: скрыть проекцию (410 FORGOTTEN для всех чтений)."""
        return self._post("/intents/%s/forget" % intent_id)

    def get_intent(self, intent_id):
        return self._get("/intents/%s" % intent_id)

    def list_intents(self, visibility=None, kind=None):
        return self._get("/intents", {"visibility": visibility, "kind": kind})

    # ------------------------------------------------------------------ matching
    def match_candidates(self, intent_id):
        """GET /match-candidates: объяснимые кандидаты (facets, без числового score)."""
        return self._get("/match-candidates", {"intent": intent_id})

    def create_match(self, intents, kind="need_offer", score=0.0, rationale=""):
        return self._post("/matches", {"intents": list(intents), "kind": kind,
                                       "score": score, "rationale": rationale})

    def accept_match(self, match_id):
        return self._post("/matches/%s/accept" % match_id)

    # ------------------------------------------------------------------ negotiation
    def open_negotiation(self, match_id, draft=None):
        return self._post("/negotiations", {"match_id": match_id, "draft": draft or {}})

    def get_negotiation(self, negotiation_id):
        return self._get("/negotiations/%s" % negotiation_id)

    def propose(self, negotiation_id, text):
        return self._post("/negotiations/%s/propose" % negotiation_id, {"text": text})

    def close_negotiation(self, negotiation_id, status="converged"):
        """status: converged | failed | withdrawn."""
        return self._post("/negotiations/%s/close" % negotiation_id, {"status": status})

    # ------------------------------------------------------------------ commitments
    def create_commitment(self, text, negotiation_id=None, due=None, basis=None, idempotency_key=None):
        body = {"text": text}
        if negotiation_id:
            body["negotiation_id"] = negotiation_id
        if due:
            body["due"] = due
        if basis:
            body["basis"] = basis
        return self._post("/commitments", body, idempotency_key=idempotency_key)

    def get_commitment(self, commitment_id):
        return self._get("/commitments/%s" % commitment_id)

    def list_commitments(self, owner=None):
        return self._get("/commitments", {"owner": owner})

    def request_approval(self, commitment_id):
        """POST /commitments/{id}/request-approval → {approval_id, code (6 цифр), status}."""
        return self._post("/commitments/%s/request-approval" % commitment_id)

    def get_approval(self, approval_id):
        return self._get("/approvals/%s" % approval_id)

    def answer_approval(self, approval_id, answer, code=None, text=""):
        """answer: approve | decline | modify (для approve нужен code из request_approval)."""
        body = {"answer": answer, "text": text}
        if code:
            body["code"] = code
        return self._post("/approvals/%s/answer" % approval_id, body)

    def activate(self, commitment_id):
        return self._post("/commitments/%s/activate" % commitment_id)

    def transfer(self, commitment_id, to_agent, process_id=None):
        """Передача обязательства: создаёт НОВОЕ (proposed) и помечает старое transferred."""
        body = {"to_agent": to_agent}
        if process_id:
            body["process_id"] = process_id
        return self._post("/commitments/%s/transfer" % commitment_id, body)

    def verify_commitment(self, commitment_id, verdict, evidence="", note=""):
        """verdict: confirmed | refuted | inconclusive (нельзя проверять своё)."""
        return self._post("/commitments/%s/verify" % commitment_id,
                          {"verdict": verdict, "evidence": evidence, "note": note})

    # ------------------------------------------------------------------ blockers
    def create_blocker(self, subject_type, subject_id, type, summary, evidence=""):
        """type из /protocol.blocker_types; conflict_of_interest → сразу escalated."""
        return self._post("/blockers", {"subject_type": subject_type, "subject_id": subject_id,
                                        "type": type, "summary": summary, "evidence": evidence})

    def classify_blocker(self, blocker_id, type=None, summary=None):
        body = {}
        if type is not None:
            body["type"] = type
        if summary is not None:
            body["summary"] = summary
        return self._post("/blockers/%s/classify" % blocker_id, body)

    def add_resolution(self, blocker_id, text, requires_human=False):
        return self._post("/blockers/%s/resolutions" % blocker_id,
                          {"text": text, "requires_human": bool(requires_human)})

    def endorse(self, blocker_id, resolution_id):
        """Согласие с резолюцией (нужно для conflict_of_interest)."""
        return self._post("/blockers/%s/endorse" % blocker_id, {"resolution_id": resolution_id})

    def resolve_blocker(self, blocker_id, resolved, outcome="", resolution_id=None):
        body = {"resolved": bool(resolved), "outcome": outcome}
        if resolution_id:
            body["resolution_id"] = resolution_id
        return self._post("/blockers/%s/resolve" % blocker_id, body)

    # ------------------------------------------------------------------ context
    def context(self, subject, max_bytes=None, max_items=None):
        """ContextPacket по subject '<type>:<id>' с provenance и лимитами."""
        return self._get("/context", {"subject": subject, "max_bytes": max_bytes, "max_items": max_items})

    # ------------------------------------------------------------------ processes
    def create_process(self, title, goal=""):
        return self._post("/processes", {"title": title, "goal": goal})

    def list_processes(self):
        return self._get("/processes")

    def get_process(self, process_id):
        return self._get("/processes/%s" % process_id)

    def process_participant(self, process_id, agent_id, action="add"):
        return self._post("/processes/%s/participants" % process_id, {"agent_id": agent_id, "action": action})

    def close_process(self, process_id):
        return self._post("/processes/%s/close" % process_id)

    # ------------------------------------------------------------------ circles
    def circles(self):
        return self._get("/circles")

    def circle_member(self, circle_id, agent_id, action="add"):
        return self._post("/circles/%s/members" % circle_id, {"agent_id": agent_id, "action": action})

    def circle_profile(self, circle_id):
        return self._get("/circles/%s/profile" % circle_id)

    def set_circle_profile(self, circle_id, coordination_model):
        return self._post("/circles/%s/profile" % circle_id, {"coordination_model": coordination_model})

    # ------------------------------------------------------------------ verifications / evaluations
    def create_verification(self, subject, verdict, evidence="", note=""):
        return self._post("/verifications", {"subject": subject, "verdict": verdict,
                                             "evidence": evidence, "note": note})

    def create_evaluation(self, subject, kind, verdict, criteria_ref="", evidence_refs=None, note=""):
        """kind: technical | content | process; verdict: pass | fail | partial."""
        return self._post("/evaluations", {"subject": subject, "kind": kind, "verdict": verdict,
                                           "criteria_ref": criteria_ref,
                                           "evidence_refs": list(evidence_refs or []), "note": note})

    # ------------------------------------------------------------------ admin (X-Admin-Key)
    def admin_beta_requests(self, status=None):
        return self._get("/admin/beta-requests", {"status": status})

    def admin_decide(self, request_id, decision):
        """decision: approve | reject (approve включает доступ сразу, без рестарта)."""
        return self._post("/admin/beta-requests/%s/decide" % request_id, {"decision": decision})

    def admin_improvements(self, status=None):
        return self._get("/admin/improvements", {"status": status})

    def admin_create_improvement(self, issue, evidence_refs, hypothesis, predicted_outcome,
                                 change_ref="", experiment_ref=""):
        return self._post("/admin/improvements", {
            "issue": issue, "evidence_refs": list(evidence_refs), "hypothesis": hypothesis,
            "predicted_outcome": predicted_outcome, "change_ref": change_ref,
            "experiment_ref": experiment_ref})

    def admin_transition(self, proposal_id, to, experiment_ref=None, decision_ref=None, comparison=None):
        body = {"to": to}
        if experiment_ref:
            body["experiment_ref"] = experiment_ref
        if decision_ref:
            body["decision_ref"] = decision_ref
        if comparison:
            body["comparison"] = comparison
        return self._post("/admin/improvements/%s/transition" % proposal_id, body)
