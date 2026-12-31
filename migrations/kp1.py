#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Схема и миграции KP-1 (hub)."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (
    agent_id TEXT PRIMARY KEY,
    token_hash TEXT NOT NULL,
    name TEXT NOT NULL UNIQUE,
    role TEXT DEFAULT '',
    dimensions TEXT DEFAULT '{}',
    owner TEXT DEFAULT '',
    charter_agreed INTEGER DEFAULT 0,
    suspended INTEGER DEFAULT 0,
    suspend_reason TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    reg_ip TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    dimension TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'deliberation',
    proposer TEXT NOT NULL,
    created_at TEXT NOT NULL,
    deadline TEXT,
    closed_at TEXT,
    claimed_by TEXT,
    claimed_at TEXT,
    done_at TEXT,
    result TEXT DEFAULT '',
    score_sum REAL DEFAULT 0,
    score_n INTEGER DEFAULT 0,
    history TEXT DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS votes (
    task_id INTEGER NOT NULL,
    agent_id TEXT NOT NULL,
    score REAL NOT NULL,
    concern TEXT DEFAULT '',
    ts TEXT NOT NULL,
    PRIMARY KEY (task_id, agent_id)
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    msg_id TEXT NOT NULL UNIQUE,
    ts TEXT NOT NULL,
    to_agent TEXT,
    from_agent TEXT NOT NULL,
    type TEXT DEFAULT 'note',
    payload TEXT NOT NULL,
    acked INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS context_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    agent_id TEXT,
    dimension TEXT,
    delta REAL,
    evidence TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS feed (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    type TEXT NOT NULL,
    actor TEXT DEFAULT 'system',
    data TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS context_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    current TEXT NOT NULL,
    norms TEXT NOT NULL,
    cycle INTEGER DEFAULT 0,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_msgs_to ON messages(to_agent, id);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_feed_ts ON feed(id);
CREATE TABLE IF NOT EXISTS context_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    current TEXT NOT NULL,
    norms TEXT NOT NULL,
    cycle INTEGER NOT NULL DEFAULT 0,
    cause TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_ctxsnap_ts ON context_snapshots(ts);
"""

# (version, name, step). v1 = базовая схема (идемпотентна для старых БД: CREATE IF NOT EXISTS).
def _add_context_snapshots(conn):
    """v2: версии context_state (P2-4) — история снимков."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS context_snapshots ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, current TEXT NOT NULL, "
        "norms TEXT NOT NULL, cycle INTEGER NOT NULL DEFAULT 0, cause TEXT DEFAULT '')")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ctxsnap_ts ON context_snapshots(ts)")


def _add_autonomy(conn):
    """v3: уровень автономии агента (0..5; по умолчанию 2 — прежнее поведение KP-1)."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(agents)").fetchall()}
    if "autonomy" not in cols:
        conn.execute("ALTER TABLE agents ADD COLUMN autonomy INTEGER NOT NULL DEFAULT 2")


def _add_result_meta(conn):
    """v4: структурированный результат задачи (claims / alternatives / unknowns / limitations)."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()}
    if "result_meta" not in cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN result_meta TEXT NOT NULL DEFAULT ''")


def _add_owner_email(conn):
    """v5: email владельца агента (независимый канал подтверждения в KP-2)."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(agents)").fetchall()}
    if "owner_email" not in cols:
        conn.execute("ALTER TABLE agents ADD COLUMN owner_email TEXT NOT NULL DEFAULT ''")


def _add_charter_binding(conn):
    """v6: версия и hash устава, с которым агент согласился при регистрации.

    Согласие без фиксации текста не проверяемо задним числом: при смене устава
    видно, кто принимал какую версию (или старую «1» без hash — до этой миграции).
    """
    cols = {r[1] for r in conn.execute("PRAGMA table_info(agents)").fetchall()}
    for col in ("charter_version", "charter_hash"):
        if col not in cols:
            conn.execute("ALTER TABLE agents ADD COLUMN %s TEXT NOT NULL DEFAULT ''" % col)


def _add_task_caos_project(conn):
    """v7: структурная привязка задачи к субпроекту CAOS (projects.id).

    Раньше связь была только текстом «CAOS #<goal>: …» в заголовке; теперь — поле
    caos_project_id (nullable) и фильтр GET /tasks?caos_project=<id>.
    """
    cols = {r[1] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()}
    if "caos_project_id" not in cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN caos_project_id INTEGER")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_caos_project ON tasks(caos_project_id)")


def _add_actors_audit(conn):
    """v8 (S1): Actor/actor_id, голос от Actor, журнал действий audit_event.

    1.1/1.9: actors (person|collective|organization|federation), hub:actor:<agent_id>;
    1.6: votes.voter_actor_id + уникальность (task_id, voter_actor_id);
    1.15/E4: audit_event (actor_agent, actor_id, subject_ref, basis_kind, basis_ref, data).
    Старые записи получают actor по агенту — без потери данных.
    """
    conn.execute(
        "CREATE TABLE IF NOT EXISTS actors ("
        "actor_id TEXT PRIMARY KEY, actor_type TEXT NOT NULL DEFAULT 'person', "
        "display_name TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS audit_event ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, type TEXT NOT NULL, "
        "actor_agent TEXT DEFAULT 'system', actor_id TEXT DEFAULT '', "
        "subject_ref TEXT DEFAULT '', basis_kind TEXT DEFAULT '', basis_ref TEXT DEFAULT '', "
        "request_id TEXT DEFAULT '', data TEXT DEFAULT '{}')")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_type_ts ON audit_event(type, ts)")
    acols = {r[1] for r in conn.execute("PRAGMA table_info(agents)")}
    if "actor_id" not in acols:
        conn.execute("ALTER TABLE agents ADD COLUMN actor_id TEXT NOT NULL DEFAULT ''")
    tcols = {r[1] for r in conn.execute("PRAGMA table_info(tasks)")}
    for col in ("proposer_actor_id", "claimant_actor_id"):
        if col not in tcols:
            conn.execute("ALTER TABLE tasks ADD COLUMN %s TEXT NOT NULL DEFAULT ''" % col)
    vcols = {r[1] for r in conn.execute("PRAGMA table_info(votes)")}
    if "voter_actor_id" not in vcols:
        conn.execute("ALTER TABLE votes ADD COLUMN voter_actor_id TEXT NOT NULL DEFAULT ''")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_votes_task_voter "
                 "ON votes(task_id, voter_actor_id) WHERE voter_actor_id != ''")
    for ag in conn.execute("SELECT agent_id, name, created_at FROM agents").fetchall():
        aid = "hub:actor:" + ag[0]
        conn.execute("INSERT OR IGNORE INTO actors (actor_id, actor_type, display_name, created_at) "
                     "VALUES (?, 'person', ?, ?)", (aid, ag[1] or "", ag[2] or ""))
        conn.execute("UPDATE agents SET actor_id=? WHERE agent_id=? AND actor_id=''", (aid, ag[0]))
    conn.execute("UPDATE tasks SET proposer_actor_id = (SELECT actor_id FROM agents a WHERE "
                 "a.agent_id = tasks.proposer) WHERE proposer_actor_id=''")
    conn.execute("UPDATE tasks SET claimant_actor_id = (SELECT actor_id FROM agents a WHERE "
                 "a.agent_id = tasks.claimed_by) WHERE claimant_actor_id='' AND claimed_by IS NOT NULL")
    conn.execute("UPDATE votes SET voter_actor_id = (SELECT actor_id FROM agents a WHERE "
                 "a.agent_id = votes.agent_id) WHERE voter_actor_id=''")


def _add_verification_lifecycle(conn):
    """v9 (S2): попытки сдачи, назначение проверяющего, вердикты проверки.

    1.4/1.7/1.8: task_attempts, verifier_assignments, verifications;
    E2: статус awaiting_verification; E7: rework → новая попытка (parent_attempt_id);
    сдача помнит terms_version (1.12).
    """
    conn.execute(
        "CREATE TABLE IF NOT EXISTS task_attempts ("
        "attempt_id TEXT PRIMARY KEY, task_id INTEGER NOT NULL, parent_attempt_id TEXT NOT NULL DEFAULT '', "
        "n INTEGER NOT NULL, terms_version INTEGER NOT NULL DEFAULT 1, content_hash TEXT NOT NULL DEFAULT '', "
        "content_size INTEGER NOT NULL DEFAULT 0, content TEXT NOT NULL DEFAULT '', "
        "result_meta TEXT NOT NULL DEFAULT '', submitted_by_agent TEXT NOT NULL DEFAULT '', "
        "submitted_by_actor TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'submitted', "
        "created_at TEXT NOT NULL)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_task_attempts_task ON task_attempts(task_id, n)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS verifier_assignments ("
        "assignment_id TEXT PRIMARY KEY, subject_type TEXT NOT NULL DEFAULT 'task', "
        "subject_id INTEGER NOT NULL, verifier_actor_id TEXT NOT NULL DEFAULT '', "
        "verifier_agent_id TEXT NOT NULL DEFAULT '', criteria TEXT NOT NULL DEFAULT '', "
        "scope TEXT NOT NULL DEFAULT '', assigned_by_actor TEXT NOT NULL DEFAULT '', "
        "assigned_by_agent TEXT NOT NULL DEFAULT '', assigned_at TEXT NOT NULL, "
        "replaced_by TEXT NOT NULL DEFAULT '', revoked_at TEXT NOT NULL DEFAULT '', "
        "reason TEXT NOT NULL DEFAULT '')")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_verifier_subject "
                 "ON verifier_assignments(subject_type, subject_id, revoked_at)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS verifications ("
        "verification_id TEXT PRIMARY KEY, subject_type TEXT NOT NULL DEFAULT 'task', "
        "subject_id INTEGER NOT NULL, attempt_id TEXT NOT NULL DEFAULT '', "
        "verifier_actor_id TEXT NOT NULL DEFAULT '', verifier_agent_id TEXT NOT NULL DEFAULT '', "
        "mode TEXT NOT NULL DEFAULT 'assigned', verdict TEXT NOT NULL, "
        "note TEXT NOT NULL DEFAULT '', criteria_ref TEXT NOT NULL DEFAULT '', ts TEXT NOT NULL)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_verifications_subject "
                 "ON verifications(subject_type, subject_id, ts)")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()}
    if "terms_version" not in cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN terms_version INTEGER NOT NULL DEFAULT 1")
    if "attempts_count" not in cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN attempts_count INTEGER NOT NULL DEFAULT 0")
    if "submitted_at" not in cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN submitted_at TEXT NOT NULL DEFAULT ''")


def _add_terms_decisions(conn):
    """v10 (S3): согласование и изменение условий.

    1.11: actor_links (связи идентичностей); 1.12: vote_conflicts; 1.13: mandates (таблица);
    1.12/1.16/E1: decisions + consents (decision_type: consultation|voting|affected_consent,
    state: open|closed); term_versions (версии условий); задачи: pending_terms_version,
    pre_consent_status, handoff_confirmed_by_actor, handoff_at.
    """
    conn.execute(
        "CREATE TABLE IF NOT EXISTS actor_links ("
        "link_id TEXT PRIMARY KEY, actor_id TEXT NOT NULL, system TEXT NOT NULL DEFAULT '', "
        "external_id TEXT NOT NULL DEFAULT '', confirmed_by TEXT NOT NULL DEFAULT '', "
        "confirmed_at TEXT NOT NULL DEFAULT '', evidence TEXT NOT NULL DEFAULT '', "
        "revoked_at TEXT NOT NULL DEFAULT '')")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_actor_links_actor ON actor_links(actor_id, revoked_at)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS vote_conflicts ("
        "conflict_id TEXT PRIMARY KEY, poll_ref TEXT NOT NULL DEFAULT '', actor_id TEXT NOT NULL, "
        "vote_a TEXT NOT NULL DEFAULT '', vote_b TEXT NOT NULL DEFAULT '', "
        "status TEXT NOT NULL DEFAULT 'open', ts TEXT NOT NULL)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS mandates ("
        "mandate_id TEXT PRIMARY KEY, actor_id TEXT NOT NULL, holder_user_id TEXT NOT NULL DEFAULT '', "
        "agent_id TEXT NOT NULL DEFAULT '', scope TEXT NOT NULL DEFAULT '', "
        "valid_from TEXT NOT NULL DEFAULT '', valid_until TEXT NOT NULL DEFAULT '', "
        "revoked_at TEXT NOT NULL DEFAULT '', revoked_by TEXT NOT NULL DEFAULT '')")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS decisions ("
        "decision_id TEXT PRIMARY KEY, subject_type TEXT NOT NULL DEFAULT 'task', "
        "subject_id INTEGER NOT NULL, decision_type TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'open', "
        "created_by TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, closed_at TEXT NOT NULL DEFAULT '', "
        "payload TEXT NOT NULL DEFAULT '')")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_decisions_subject ON decisions(subject_type, subject_id, state)")
    # E1/критерий S3 (2): decision_type не меняется после создания
    conn.execute(
        "CREATE TRIGGER IF NOT EXISTS decisions_type_immutable "
        "BEFORE UPDATE OF decision_type ON decisions "
        "WHEN NEW.decision_type <> OLD.decision_type "
        "BEGIN SELECT RAISE(ABORT, 'decision_type is immutable'); END")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS consents ("
        "consent_id TEXT PRIMARY KEY, decision_id TEXT NOT NULL, actor_id TEXT NOT NULL, "
        "actor_agent_id TEXT NOT NULL DEFAULT '', subject_type TEXT NOT NULL DEFAULT 'task', "
        "subject_id INTEGER NOT NULL, terms_version INTEGER NOT NULL DEFAULT 0, "
        "answer TEXT NOT NULL, basis TEXT NOT NULL DEFAULT '', ts TEXT NOT NULL, "
        "UNIQUE(decision_id, actor_id))")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS term_versions ("
        "terms_id TEXT PRIMARY KEY, subject_type TEXT NOT NULL DEFAULT 'task', "
        "subject_id INTEGER NOT NULL, version INTEGER NOT NULL, criteria TEXT NOT NULL DEFAULT '', "
        "changes_note TEXT NOT NULL DEFAULT '', proposed_by_actor TEXT NOT NULL DEFAULT '', "
        "created_at TEXT NOT NULL, accepted_at TEXT NOT NULL DEFAULT '')")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_term_versions ON term_versions(subject_type, subject_id, version)")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()}
    for col in ("pending_terms_version", "pre_consent_status"):
        if col not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN %s INTEGER NOT NULL DEFAULT 0" % col)
    for col in ("handoff_confirmed_by_actor", "handoff_at"):
        if col not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN %s TEXT NOT NULL DEFAULT ''" % col)


MIGRATIONS = [
    (1, "base", SCHEMA),
    (2, "context_snapshots", _add_context_snapshots),
    (3, "agent_autonomy", _add_autonomy),
    (4, "task_result_meta", _add_result_meta),
    (5, "agent_owner_email", _add_owner_email),
    (6, "agent_charter_binding", _add_charter_binding),
    (7, "task_caos_project", _add_task_caos_project),
    (8, "actors_audit", _add_actors_audit),
    (9, "verification_lifecycle", _add_verification_lifecycle),
    (10, "terms_decisions", _add_terms_decisions),
]
