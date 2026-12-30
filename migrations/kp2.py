#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Схема и миграции KP-2."""
import json

SCHEMA = """
CREATE TABLE IF NOT EXISTS intents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    intent_id TEXT NOT NULL UNIQUE,
    agent_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    text TEXT DEFAULT '',
    dimensions TEXT DEFAULT '{}',
    visibility TEXT NOT NULL DEFAULT 'private',
    status TEXT NOT NULL DEFAULT 'draft',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    expires_at TEXT,
    circle_id TEXT DEFAULT '',
    meta TEXT DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS circle_members (
    circle_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    role TEXT DEFAULT 'member',
    added_at TEXT NOT NULL,
    PRIMARY KEY (circle_id, agent_id)
);
CREATE TABLE IF NOT EXISTS matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_id TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL DEFAULT 'need_offer',
    score REAL DEFAULT 0,
    rationale TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'proposed',
    accepted_by TEXT DEFAULT '[]',
    declined_by TEXT DEFAULT '[]',
    created_by TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS match_intents (
    match_id TEXT NOT NULL,
    intent_id TEXT NOT NULL,
    PRIMARY KEY (match_id, intent_id)
);
CREATE TABLE IF NOT EXISTS negotiations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    negotiation_id TEXT NOT NULL UNIQUE,
    match_id TEXT DEFAULT '',
    participants TEXT DEFAULT '[]',
    draft TEXT DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'open',
    created_by TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    closed_at TEXT,
    meta TEXT DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS commitments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    commitment_id TEXT NOT NULL UNIQUE,
    negotiation_id TEXT DEFAULT '',
    text TEXT NOT NULL,
    owner_agent_id TEXT NOT NULL,
    owner_ref TEXT DEFAULT '',
    due TEXT,
    status TEXT NOT NULL DEFAULT 'proposed',
    approval_id TEXT DEFAULT '',
    task_id TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    meta TEXT DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    approval_id TEXT NOT NULL UNIQUE,
    subject_type TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    question TEXT NOT NULL,
    answer TEXT,
    answer_text TEXT DEFAULT '',
    code_hash TEXT NOT NULL,
    asked_at TEXT NOT NULL,
    answered_at TEXT,
    expires_at TEXT NOT NULL,
    confirmed_via TEXT DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS blockers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    blocker_id TEXT NOT NULL UNIQUE,
    subject_type TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    type TEXT NOT NULL,
    summary TEXT NOT NULL,
    evidence TEXT DEFAULT '',
    detected_by TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'detected',
    history TEXT DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS resolutions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    resolution_id TEXT NOT NULL UNIQUE,
    blocker_id TEXT NOT NULL,
    text TEXT NOT NULL,
    requires_human INTEGER DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'proposed',
    outcome TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS feed (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    type TEXT NOT NULL,
    actor TEXT DEFAULT 'system',
    data TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS agent_scopes (
    agent_id TEXT NOT NULL,
    scope TEXT NOT NULL,
    granted_at TEXT NOT NULL,
    granted_by TEXT DEFAULT '',
    revoked_at TEXT,
    PRIMARY KEY (agent_id, scope)
);CREATE TABLE IF NOT EXISTS idempotency (
    agent_id TEXT NOT NULL,
    key TEXT NOT NULL,
    method TEXT NOT NULL DEFAULT 'POST',
    path TEXT NOT NULL,
    body_hash TEXT NOT NULL,
    response_code INTEGER NOT NULL,
    response_body TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    PRIMARY KEY (agent_id, key)
);
CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    to_agent TEXT NOT NULL,
    type TEXT NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}',
    ref TEXT DEFAULT '',
    attempts INTEGER DEFAULT 0,
    next_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    delivered_at TEXT
);
CREATE TABLE IF NOT EXISTS inbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    outbox_id INTEGER UNIQUE,
    to_agent TEXT NOT NULL,
    ts TEXT NOT NULL,
    type TEXT NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}',
    acked INTEGER DEFAULT 0,
    acked_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_inbox_to ON inbox(to_agent, id);
CREATE INDEX IF NOT EXISTS idx_outbox_status ON outbox(status, next_at);
CREATE TABLE IF NOT EXISTS audit_event (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    type TEXT NOT NULL,
    actor_agent TEXT DEFAULT 'system',
    on_behalf_of TEXT DEFAULT '',
    subject_ref TEXT DEFAULT '',
    subject_version INTEGER,
    layer TEXT DEFAULT 'kollektiv',
    correlation_id TEXT DEFAULT '',
    request_id TEXT DEFAULT '',
    data TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS verifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    verification_id TEXT NOT NULL UNIQUE,
    subject_type TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    verified_by TEXT NOT NULL,
    verdict TEXT NOT NULL,
    evidence TEXT DEFAULT '',
    note TEXT DEFAULT '',
    ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS evaluations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    evaluation_id TEXT NOT NULL UNIQUE,
    subject_ref TEXT NOT NULL,
    kind TEXT NOT NULL,
    criteria_ref TEXT DEFAULT '',
    verdict TEXT NOT NULL,
    evidence_refs TEXT DEFAULT '[]',
    evaluator TEXT NOT NULL,
    note TEXT DEFAULT '',
    ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS circle_profiles (
    circle_id TEXT PRIMARY KEY,
    coordination_model TEXT DEFAULT '""',
    updated_at TEXT NOT NULL,
    updated_by TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS work_processes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    process_id TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    goal TEXT DEFAULT '',
    created_by TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS process_participants (
    process_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    role TEXT DEFAULT 'participant',
    joined_at TEXT NOT NULL,
    removed_at TEXT,
    PRIMARY KEY (process_id, agent_id)
);
CREATE TABLE IF NOT EXISTS improvement_proposal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    proposal_id TEXT NOT NULL UNIQUE,
    issue TEXT NOT NULL,
    evidence_refs TEXT DEFAULT '[]',
    hypothesis TEXT NOT NULL,
    change_ref TEXT DEFAULT '',
    predicted_outcome TEXT DEFAULT '',
    experiment_ref TEXT DEFAULT '',
    comparison TEXT DEFAULT '',
    decision_ref TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deployed_at TEXT,
    rolled_back_at TEXT,
    version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS beta_requests (
    request_id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    note TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    decided_at TEXT,
    decided_by TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS public_feed (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL,
    ts TEXT NOT NULL,
    type TEXT NOT NULL,
    actor TEXT DEFAULT 'system',
    refs TEXT DEFAULT '{}'
);
"""

_VERSIONED_TABLES = ("intents", "matches", "negotiations", "commitments", "approvals", "blockers")
_PUBLIC_ENUM_KEYS = ("kind", "visibility", "status", "type", "answer", "requires_human",
                     "score", "avg_score")
_SUBJECT_KEYS = ("intent_id", "match_id", "negotiation_id", "commitment_id", "approval_id",
                 "blocker_id", "resolution_id", "task_id", "subject_id")


def _public_refs(data):
    """Проекция события для публичной ленты: только id/refs и enum-ы, без текстов."""
    if not isinstance(data, dict):
        return {}
    out = {}
    for k, v in data.items():
        if k == "request_id" or k.endswith("_id") or k == "intents" or k in _PUBLIC_ENUM_KEYS:
            out[k] = v
    return out


def _add_versions(conn):
    """v2: колонка version (P1-5) существующим таблицам."""
    for t in _VERSIONED_TABLES:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(%s)" % t).fetchall()]
        if cols and "version" not in cols:
            conn.execute("ALTER TABLE %s ADD COLUMN version INTEGER NOT NULL DEFAULT 1" % t)


def _migrate_feed(conn):
    """v3: перенос старой таблицы feed -> audit_event + public_feed (P1-4)."""
    has_feed = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='feed'").fetchone()
    if not has_feed:
        return
    n_old = conn.execute("SELECT COUNT(*) FROM feed").fetchone()[0]
    n_new = conn.execute("SELECT COUNT(*) FROM public_feed").fetchone()[0]
    if not n_old or n_new:
        return
    for r in conn.execute("SELECT ts, type, actor, data FROM feed ORDER BY id").fetchall():
        ts_, type_, actor_, raw = r[0], r[1], r[2], r[3]
        try:
            d = json.loads(raw or "{}")
        except Exception:
            d = {}
        if not isinstance(d, dict):
            d = {"value": d}
        rid = d.get("request_id", "")
        subj = ""
        for k in _SUBJECT_KEYS:
            if d.get(k):
                subj = "%s:%s" % (k[:-3], d[k])
                break
        cur = conn.execute(
            "INSERT INTO audit_event (ts, type, actor_agent, on_behalf_of, subject_ref, layer, "
            "correlation_id, request_id, data) VALUES (?,?,?,?,?,?,?,?,?)",
            (ts_, type_, actor_ or "system", "", subj, "kollektiv", rid, rid,
             json.dumps(d, ensure_ascii=False)))
        conn.execute("INSERT INTO public_feed (event_id, ts, type, actor, refs) VALUES (?,?,?,?,?)",
                     (cur.lastrowid, ts_, type_, actor_ or "system",
                      json.dumps(_public_refs(d), ensure_ascii=False)))

def _add_circles(conn):
    """v4: видимость circle (P2-2) — колонка intents.circle_id и таблица circle_members."""
    cols = [r[1] for r in conn.execute("PRAGMA table_info(intents)").fetchall()]
    if cols and "circle_id" not in cols:
        conn.execute("ALTER TABLE intents ADD COLUMN circle_id TEXT DEFAULT ''")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS circle_members ("
        "circle_id TEXT NOT NULL, agent_id TEXT NOT NULL, role TEXT DEFAULT 'member', "
        "added_at TEXT NOT NULL, PRIMARY KEY (circle_id, agent_id))")


def _add_state_axes(conn):
    """v5: оси состояния (P2-3) — колонка meta (JSON) у intents/negotiations/commitments."""
    for t in ("intents", "negotiations", "commitments"):
        cols = [r[1] for r in conn.execute("PRAGMA table_info(%s)" % t).fetchall()]
        if cols and "meta" not in cols:
            conn.execute("ALTER TABLE %s ADD COLUMN meta TEXT DEFAULT ''" % t)


_VERIFY_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS verifications ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, verification_id TEXT NOT NULL UNIQUE, "
    "subject_type TEXT NOT NULL, subject_id TEXT NOT NULL, verified_by TEXT NOT NULL, "
    "verdict TEXT NOT NULL, evidence TEXT DEFAULT '', note TEXT DEFAULT '', ts TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS evaluations ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, evaluation_id TEXT NOT NULL UNIQUE, "
    "subject_ref TEXT NOT NULL, kind TEXT NOT NULL, criteria_ref TEXT DEFAULT '', "
    "verdict TEXT NOT NULL, evidence_refs TEXT DEFAULT '[]', evaluator TEXT NOT NULL, "
    "note TEXT DEFAULT '', ts TEXT NOT NULL)",
)


def _add_verify_eval(conn):
    """v6: независимая проверка и раздельная оценка (P2-5)."""
    for sql in _VERIFY_SCHEMA:
        conn.execute(sql)


def _add_circle_profiles(conn):
    """v7: профиль круга / объявленная топология (P3-1)."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS circle_profiles ("
        "circle_id TEXT PRIMARY KEY, coordination_model TEXT DEFAULT '\"\"', "
        "updated_at TEXT NOT NULL, updated_by TEXT DEFAULT '')")


_PROCESS_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS work_processes ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, process_id TEXT NOT NULL UNIQUE, title TEXT NOT NULL, "
    "goal TEXT DEFAULT '', created_by TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open', "
    "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1)",
    "CREATE TABLE IF NOT EXISTS process_participants ("
    "process_id TEXT NOT NULL, agent_id TEXT NOT NULL, role TEXT DEFAULT 'participant', "
    "joined_at TEXT NOT NULL, removed_at TEXT, PRIMARY KEY (process_id, agent_id))",
)


def _add_processes(conn):
    """v8: динамические группы — WorkProcess и участники (P3-3)."""
    for sql in _PROCESS_SCHEMA:
        conn.execute(sql)


_IMPROVEMENT_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS improvement_proposal ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, proposal_id TEXT NOT NULL UNIQUE, issue TEXT NOT NULL, "
    "evidence_refs TEXT DEFAULT '[]', hypothesis TEXT NOT NULL, change_ref TEXT DEFAULT '', "
    "predicted_outcome TEXT DEFAULT '', experiment_ref TEXT DEFAULT '', comparison TEXT DEFAULT '', "
    "decision_ref TEXT DEFAULT '', status TEXT NOT NULL DEFAULT 'draft', created_at TEXT NOT NULL, "
    "updated_at TEXT NOT NULL, deployed_at TEXT, rolled_back_at TEXT, version INTEGER NOT NULL DEFAULT 1)",
)


def _add_improvements(conn):
    """v9: ImprovementProposal (P4-1)."""
    for sql in _IMPROVEMENT_SCHEMA:
        conn.execute(sql)


_BETA_REQUESTS_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS beta_requests ("
    "request_id TEXT PRIMARY KEY, agent_id TEXT NOT NULL, note TEXT DEFAULT '', "
    "status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL, "
    "decided_at TEXT, decided_by TEXT DEFAULT '')",
    "CREATE INDEX IF NOT EXISTS idx_beta_requests_agent ON beta_requests(agent_id, status)",
)


def _add_beta_requests(conn):
    """v10: заявки на бету KP-2 (POST /api/v2/request-access)."""
    for sql in _BETA_REQUESTS_SCHEMA:
        conn.execute(sql)


def _add_approval_channel(conn):
    """v11: канал подтверждения человека по ссылке из письма (K2)."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(approvals)").fetchall()}
    for col, decl in (("channel_email", "TEXT NOT NULL DEFAULT ''"),
                      ("link_hash", "TEXT NOT NULL DEFAULT ''"),
                      ("link_expires_at", "TEXT NOT NULL DEFAULT ''"),
                      ("link_used_at", "TEXT NOT NULL DEFAULT ''")):
        if col not in cols:
            conn.execute("ALTER TABLE approvals ADD COLUMN %s %s" % (col, decl))


def _add_approval_attempts(conn):
    """v12: счётчик неверных кодов подтверждения — после 5 попыток аннулирование.

    Без лимита 6-значный код перебирается за время жизни подтверждения
    (72 ч при rate-limit 60 запрос/мин даёт шанс подбора ~23%).
    """
    cols = {r[1] for r in conn.execute("PRAGMA table_info(approvals)").fetchall()}
    if "code_attempts" not in cols:
        conn.execute("ALTER TABLE approvals ADD COLUMN code_attempts INTEGER NOT NULL DEFAULT 0")


def _add_commitment_verify_lifecycle(conn):
    """v13 (S2, KP-2): попытки сдачи, назначенный проверяющий и вердикт.

    E2: статус awaiting_verification; E7: rework → новая попытка; 1.4: самопроверка
    запрещена; verifications дополняется attempt_id/verifier_actor_id/verifier_agent_id/mode.
    """
    cols = {r[1] for r in conn.execute("PRAGMA table_info(commitments)").fetchall()}
    for col, ddl in (("terms_version", "INTEGER NOT NULL DEFAULT 1"),
                     ("attempts_count", "INTEGER NOT NULL DEFAULT 0"),
                     ("submitted_at", "TEXT NOT NULL DEFAULT ''")):
        if col not in cols:
            conn.execute("ALTER TABLE commitments ADD COLUMN %s %s" % (col, ddl))
    conn.execute(
        "CREATE TABLE IF NOT EXISTS commitment_attempts ("
        "attempt_id TEXT PRIMARY KEY, commitment_id TEXT NOT NULL, parent_attempt_id TEXT NOT NULL DEFAULT '', "
        "n INTEGER NOT NULL, terms_version INTEGER NOT NULL DEFAULT 1, content_hash TEXT NOT NULL DEFAULT '', "
        "content_size INTEGER NOT NULL DEFAULT 0, content TEXT NOT NULL DEFAULT '', "
        "submitted_by_agent TEXT NOT NULL DEFAULT '', submitted_by_actor TEXT NOT NULL DEFAULT '', "
        "status TEXT NOT NULL DEFAULT 'awaiting_verification', created_at TEXT NOT NULL)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_commitment_attempts ON commitment_attempts(commitment_id, n)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS commitment_verifiers ("
        "commitment_id TEXT PRIMARY KEY, verifier_agent_id TEXT NOT NULL, verifier_actor_id TEXT NOT NULL DEFAULT '', "
        "criteria TEXT NOT NULL DEFAULT '', scope TEXT NOT NULL DEFAULT '', assigned_by_agent TEXT NOT NULL DEFAULT '', "
        "assigned_at TEXT NOT NULL, revoked_at TEXT NOT NULL DEFAULT '', reason TEXT NOT NULL DEFAULT '')")
    vcols = {r[1] for r in conn.execute("PRAGMA table_info(verifications)").fetchall()}
    for col in ("attempt_id", "verifier_actor_id", "verifier_agent_id"):
        if col not in vcols:
            conn.execute("ALTER TABLE verifications ADD COLUMN %s TEXT NOT NULL DEFAULT ''" % col)
    if "mode" not in vcols:
        conn.execute("ALTER TABLE verifications ADD COLUMN mode TEXT NOT NULL DEFAULT 'participant'")


MIGRATIONS = [
    (1, "base", SCHEMA),
    (2, "object_versions", _add_versions),
    (3, "audit_public_feed", _migrate_feed),
    (4, "circles", _add_circles),
    (5, "state_axes", _add_state_axes),
    (6, "verification_evaluation", _add_verify_eval),
    (7, "circle_profiles", _add_circle_profiles),
    (8, "work_processes", _add_processes),
    (9, "improvement_proposal", _add_improvements),
    (10, "beta_requests", _add_beta_requests),
    (11, "approval_channel", _add_approval_channel),
    (12, "approval_code_attempts", _add_approval_attempts),
    (13, "commitment_verify_lifecycle", _add_commitment_verify_lifecycle),
]
