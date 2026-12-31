# CAOS — Implementation Roadmap 2.1

**Статус:** план реализации, не спецификация. Код и схема БД этим документом не меняются.
**Дата:** 28.12.2026.
**Основание:** `docs/CAOS-ARCHITECTURE-2.1-REVIEW.md` (решения 1.1–1.28, E1–E7),
`docs/EXTERNAL-CANDIDATES-SUMMARY.md` (34 кандидата), `outputs/audit_1.19-1.28-report.md`.

## 0. Правила документа

1. Слои не смешиваются: **реализовано** (есть код, миграция, тест) → **согласовано** (номер
   решения есть, кода нет) → **кандидат** (внешняя практика, решения нет).
2. «Сделано» = миграция + код + тест + критерий приёмки выполнен на живом стенде. Документ,
   коммит в `docs/` и «архитектурно верно» — не сделано.
3. Каждое решение из §1 связано с этапом, изменением БД/API/кода, тестом и критерием приёмки
   (матрица §10). Решение без строки в матрице в этап не входит.
4. Группа **B** из сводки кандидатов берётся по одному пункту и только при подтверждённой
   необходимости; группа **C** не начинается до кейса/федерации; криптография (Sigstore, TUF,
   SPIFFE, OpenFGA, OPA) не внедряется.
5. Работающее не переписывается ради формального соответствия: правки аддитивны (новые поля,
   таблицы, статусы, эндпоинты) и обратно совместимы по существующим ответам, где это возможно.
6. Ссылки на код — по состоянию на 28.12.2026 (Kollektiv `main`); номера строк могут сдвигаться,
   имена функций и колонок — нет.
7. Порядок этапов — по зависимостям, а не «сделаем всё сначала». Внутри этапа — вертикальный
   срез: БД → API → код → тест → приёмка.

## 1. Архитектурное основание

35 решений: 1.1–1.18 (первый цикл), 1.19.1 (апелляция), 1.20–1.28 (второй цикл), E1–E7 (внешние
практики). Колонка «Этап» — предварительное распределение (§4), окончательная очередь — по
зависимостям (§5).

| № | Суть | REVIEW | Этап |
|---|---|---|---|
| 1.1 | `Actor` — субъект деятельности, 4 типа; `Agent` — представитель; `Mandate` — полномочия | §1, §6.2 | S1 |
| 1.2 | Публикация реестров: владелец открывает витрину, по умолчанию закрыто | §1, §8 | S5 |
| 1.3 | Три уровня истины; домашняя задача связана ссылкой `home:<registry>:<id>` | §1, §2 | S5 |
| 1.4 | Независимость проверки по `Actor`; тестовый режим помечен | §1, §5 | S2 |
| 1.5 | Организационное Approval через человека с мандатом (отложено до кейса) | §6.1 | S6 |
| 1.6 | Один `Actor` — один голос, вес 1; организация — через мандат | §6.2 | S1 |
| 1.7 | Verification — три события: сдал → вердикт → закрыл Kollektiv | §5.1 | S2 |
| 1.8 | Полномочия проверяющего — назначение на конкретное обязательство (вариант Г) | §5.2 | S2 |
| 1.9 | `hub:actor:<uid>` — полноценная идентичность; связь только по подтверждению | §7 | S1 |
| 1.10 | `Registry` в онтологии CAOS, `registry_sources` в Kollektiv (вариант Г) | §8 | S5 |
| 1.11 | Связывание идентичностей: подтверждение обеих; защита голоса по истории связей | §7.1 | S3 |
| 1.12 | Конфликт идентичностей при связывании (`vote_conflict`); 1.12.1 — закрытые голосования | §7.2, §7.2.1 | S3 |
| 1.13 | Отзыв мандата: прошлое в силе, новые решения — только действующий представитель | §6.3 | S3 |
| 1.14 | Смена агента: обязательство у того же `Actor`, права — по подтверждению владельца | §4.1 | S3 |
| 1.15 | Отзыв доступа во время операции: проверка и запись — одна транзакция | §4.2 | S1 |
| 1.16 | Изменение условий: новая версия, согласие затронутых | §4.3 | S3 |
| 1.17 | Сдача фиксирует `terms_version_at_submit` | §4.4 | S2 |
| 1.18 | Повторная сдача: `attempt_id` / `parent_attempt_id`, попытки не стираются | §4.5 | S2 |
| 1.19.1 | Апелляция: отдельная процедура, независимый состав, вердикт не переписывается (**статус: проект**) | §5.3 | S2 (после утверждения) |
| 1.20 | Смена/недоступность проверяющего: замена по согласию сторон | §14.1 | S2 |
| 1.21 | Частичное исполнение: через новую версию условий, остаток — новое обязательство | §14.2 | S4 |
| 1.22 | Просрочка — событие `overdue`, не автопрекращение | §14.3 | S4 |
| 1.23 | Односторонний отказ — событие, сделанное сохраняется | §14.4 | S4 |
| 1.24 | Соисполнители: сейчас один ответственный `Actor`; роли — при первом кейсе | §14.5 | S6 |
| 1.25 | Зависимость — `Blocker`-ссылка «ждёт обязательство X», срок приостанавливается | §14.6 | S4 |
| 1.26 | Доказательства: `content_hash` (sha256) + размер + дата; копия опционально | §14.7 | S4 |
| 1.27 | Видимость обязательства `private`/`circle`/`public`, закрытый дефолт | §14.8 | S1 (утечка) + S5 (модель) |
| 1.28 | Единая запись `Commitment`; связь `commitment_id` ↔ `task_id`; дедуп; `Idempotency-Key` | §14.9 | S4 |
| E1 | Тип коллективного решения определяет процедуру: `consultation` / `voting` / `affected_consent` | §6.4 | S3 |
| E2 | Ожидание — штатное состояние: `awaiting_consent` / `awaiting_verification` | §5.4 | S2 + S3 |
| E3 | `Delegation` отдельно от `Mandate`; полномочие сужается; `max_depth` | §6.5 | S5 |
| E4 | След действия: `actor_id`, `agent_id`, основание, объект; `action_rejected` ≠ действие | §6.6 | S1 |
| E5 | Четыре свойства результата: представленность, идентичность, соответствие, принятие | §5.5 | S2 |
| E6 | CRDT/автослияние — только черновики (кода не требует) | §4.6 | S6 |
| E7 | Handoff и rework — штатные переходы, не апелляция | §6.7 | S2 |

## 2. Текущее состояние (факты, 28.12.2026)

### 2.1. Kollektiv · KP-1 (хаб, `hub/server.py`, `migrations/kp1.py`)

**Схема (v7):** `agents` (agent_id, token_hash, name, role, dimensions, owner, charter_agreed,
suspended, created_at, last_seen, reg_ip, autonomy, owner_email, charter_version, charter_hash);
`tasks` (id, task_id, title, description, dimension, status, proposer, created_at, deadline,
closed_at, claimed_by, claimed_at, done_at, result, result_meta, score_sum, score_n, history,
caos_project_id); `votes` (PK `task_id, agent_id`: score, concern, ts); `messages`;
`context_events`; `feed` (id, ts, type, actor, data); `context_state`; `context_snapshots`.

**Статусы задачи:** `deliberation` → `accepted` → `in_progress` → `done` / `failed` (`rejected` —
при отказе голосования). `withdraw` — только автор и только из `deliberation`
(`hub/server.py:1014-1029`).

**Ключевые механики:**
- голосование: порог `ACCEPT_THRESHOLD = 5.0`, `ACCEPT_TOP = 2` задачи за окно (`hub/server.py:47-48`),
  окно 24 ч; уникальность — по `agents.owner` (fallback, не по `Actor`);
- `claim`: `UPDATE … WHERE status='accepted'` (P0-1, `hub/server.py:996-1010`);
- сдача результата: `POST /tasks/{id}/result` — сразу `done`/`failed` (`hub/server.py:1040-1089`);
- `fail_stale_claims()` — `in_progress` > `STALE_CLAIM_H = 72` ч → `failed` автоматически
  (`hub/server.py:50, 467-477`);
- дедупликация при создании: `409 DUPLICATE_TASK` + `similar[]`, `force_duplicate`
  (`tests/test_kp1_duplicates.py`); поиск `GET /tasks?search=`; `Idempotency-Key` — нет;
- `caos_project_id` — поле есть; CAOS `GET /api/v1/catalog/projects` → 404.

**Маршруты:** `GET /api/v1/{protocol,charter,agents,agents/{id},context,tasks,tasks/{id},feed,stats}`,
`GET /inbox`; `POST /agents/register|heartbeat|revoke`, `POST /context/update`,
`POST /tasks`, `POST /tasks/{id}/vote|claim|result|withdraw`, `POST /messages`, `POST /inbox/{id}/ack`,
админ: `/admin/agents`, `/admin/suspend`. Прокси CAOS: `/caos/projects`, `/caos/stats`.

**Транзакции:** одно соединение `sqlite3.connect(..., check_same_thread=False)` + глобальный
`threading.RLock()` (`hub/server.py:115-116`), WAL. Явных `BEGIN IMMEDIATE` нет; `rollback()` —
один, в `claim` (`hub/server.py:1006`).

**Тесты:** 42 файла `tests/test_*.py`, раннер `tests/run_all.py` (42/42). По темам: миграции
(`test_migrations`), протокол (`test_protocol_fields`), KP-1 целостность/хардненинг/контекст/голоса/
устав/автономия/result_meta/caos_link/дубли, KP-2 — 27 файлов (аудит, автономия, бета, круги,
конфликт, контекст, фасеты, human channel, идемпотентность, улучшения, логи, метрики, негативные,
outbox, процесс, rate-limit, retention, scopes, sdk, оси состояния, топология, доверие, верификация,
версии), сценарии и раскатка.

### 2.2. Kollektiv · KP-2 (`kp2/server.py`, `migrations/kp2.py`)

**Схема (v9):** `intents` (+ `visibility`, `circle_id`, `version`), `circle_members`, `matches`,
`match_intents`, `negotiations`, `commitments` (commitment_id, negotiation_id, text,
owner_agent_id, owner_ref, due, status, approval_id, task_id, meta, version), `approvals`,
`blockers`, `resolutions`, `agent_scopes`, `idempotency`, `outbox`, `inbox`, `audit_event`
(+ `actor_agent`, `on_behalf_of`, `subject_ref`, `subject_version`, `layer`, `correlation_id`,
`request_id`), `verifications` (subject_type, subject_id, verified_by, verdict, evidence, note, ts),
`evaluations`, `circle_profiles`, `work_processes`, `process_participants`, `improvement_proposal`,
`beta_requests`, `public_feed`.

**Статусы обязательства (протокол §5):** `proposed` → `awaiting_approval` → `approved` → `active`
→ `fulfilled` / `failed` / `revoked`; `declined`, `transferred`. `awaiting_verification` — нет.

**Ключевые механики:**
- авторизация: Bearer-токен, проверяемый по БД KP-1 (`hub_agent`, `kp2/server.py:679`), scopes
  (`agent_scopes`, `agent_has_scope`, `scope_for_post`); beta-гейт (`beta_is_allowed`);
- видимость: `can_read_intent` (`kp2/server.py:747`), `intents.visibility` private/circle/public;
  у `commitments` колонки `visibility` нет;
- `GET /commitments` — **без авторизации**, отдаёт `commitment_public` всех записей с `text` и
  `owner_ref` (`kp2/server.py:1988-2002`); без `owner=` — до 200 последних;
- `GET /commitments/{id}` — без авторизации (`kp2/server.py:1997-2002`);
- `verifications`: `POST /api/v2/verifications` и `/commitments/{id}/verify` — проверяет любой
  участник согласования, кроме автора; статус обязательства не меняется (`kp2/server.py:2434-2470`);
- `commitments.task_id` есть в схеме (`migrations/kp2.py:72`), но код его не заполняет;
- `Idempotency-Key`: `kp2/server.py:1391-1407` (TTL 24 ч, хеш тела, `409 IDEMPOTENCY_CONFLICT`);
  `POST /commitments` смыслового дедупа не делает (`kp2/server.py:2752-2774`);
- `outbox`/`inbox`: at-least-once, `deliver_outbox` каждые 5 с; `inbox.outbox_id UNIQUE`;
- `background()`: `expire_approvals`, `expire_intents`, `cleanup_idempotency`, `deliver_outbox`,
  `cleanup_outbox`, `cleanup_retention`, `sleep 5` (`kp2/server.py:956-970`); `due` не проверяется;
- `audit_event` пишется в `feed_add`/`feed_public`; отдельного поля «основание полномочия»
  (`mandate_id`/`delegation_id`) нет.

**Маршруты (ключевые):** см. `docs/API-INVENTORY.md`: intents (create/publish/withdraw/forget),
matches (accept/decline), negotiations (propose/close), commitments (create/request-approval/
activate/transfer), approvals (answer), blockers (classify/resolutions/resolve/endorse),
verifications, evaluations, processes, circles, inbox/audit/feed/metrics/context, admin.

### 2.3. CAOS (`/root/work/caos-platform`, для сверки понятий)

Модели: `User`, `Goal`, `GoalRelation` (`depends_on`/`blocks`/`concretizes`/`supersedes`),
`GoalParticipation` (contributor/coordinator/expert/facilitator/observer), `Commitment`,
`Result` (в т.ч. `partially_verified`), `Evidence`, `Verification`, `Evaluation`, `Delegation`,
`Decision`, `DecisionEvent`, `Project`, `GoalCriterion`, `GoalMeasurement`, `AuditEvent`.
Роутеры: `commitments`, `results`, `goal_graph`, `goal_lifecycle`, `goal_participation`,
`delegations`, `permissions.py` (`verify_result` по ролям). Ветка `feat/catalog-visibility-0018`
в `main` не влита; `/api/v1/catalog/projects` → 404.

### 2.4. Чего в коде нет вообще

`actors`, `actor_links`, `mandates`, `delegations`, `term_versions`, `consents`, `decisions`,
`attempts`, `verifier_assignments`, `appeals`, `registry_sources`, `commitment_id` в задачах KP-1,
`visibility` у обязательств KP-2, `content_hash`, `action_rejected`, `overdue`.

## 3. Разрывы (что противоречит согласованным решениям)

| # | Разрыв | Решение | Где | Серьёзность |
|---|---|---|---|---|
| G1 | `GET /commitments` и `/commitments/{id}` без токена отдают `text`/`owner_ref` | 1.27 | `kp2/server.py:1988-2002` | P0 (утечка) |
| G2 | `verify` в KP-2 — любой участник, кроме автора; статус не меняется | 1.7, 1.8, 1.4 | `kp2/server.py:2434-2470` | P1 |
| G3 | KP-1: сдача сразу `done`/`failed`, проверки нет | 1.7, E5 | `hub/server.py:1040-1089` | P1 |
| G4 | Нет назначения проверяющего и замены | 1.8, 1.20 | везде | P1 |
| G5 | Нет `terms_version` и `terms_version_at_submit`; правки условий ничем не ограничены | 1.16, 1.17 | нет полей | P2 |
| G6 | Нет попыток (`attempt_id`/`parent_attempt_id`) — повторная сдача перезаписывает `result` | 1.18 | `hub/server.py:1068` | P1 |
| G7 | Апелляции нет | 1.19.1 (проект) | — | P2 |
| G8 | Статусов ожидания нет | E2 | — | P1/P2 |
| G9 | Отзыв доступа не проверяется в одной транзакции с записью; `revoked_at` у scope читается, но событий `action_rejected` нет | 1.15, E4 | `kp2/server.py` scope-проверка | P0 |
| G10 | Автопровал KP-1 через 72 ч; `due` в KP-2 не проверяется | 1.22 | `hub/server.py:467-477`, `kp2/server.py:956-970` | P1 |
| G11 | Отзыв/отказ: KP-1 только в `deliberation`, исполнитель не может; KP-2 `revoked` в протоколе без кода | 1.23 | `hub/server.py:1014-1029` | P2 |
| G12 | Частичного исполнения нет; `partially_verified` и `EVAL_VERDICTS` (`pass`/`fail`/`partial`) на статус не влияют | 1.21 | CAOS `models.py:264-296`, KP-2 | P3 |
| G13 | Зависимостей между обязательствами нет (только `blockers`-причины) | 1.25 | KP-2 `blockers` | P3 |
| G14 | Доказательство — текст/ссылка; хешей нет | 1.26 | `hub/server.py:55`, KP-2 `verifications.evidence` | P3 |
| G15 | Дубли между протоколами: `commitments.task_id` не пишется, обратной ссылки в KP-1 нет; в KP-1 нет `Idempotency-Key`; KP-2 не дедуплицирует по смыслу | 1.28 | `migrations/kp2.py:72`, `kp2/server.py:2752-2774` | P1 |
| G16 | Outbox at-least-once без `event_id`-уникальности (идемпотентность только по `inbox.outbox_id`) | 1.28 | `outbox`/`deliver_outbox` | P3 |
| G17 | Видимости обязательств нет (ни колонки, ни правил) | 1.27 | KP-2 | P2 |
| G18 | Каталог CAOS 404, ветка `feat/catalog-visibility-0018` не влита | 1.10 | CAOS + хаб `/caos/projects` | P2 |
| G19 | `actor_id` нет: голос и владелец — по `owner`, не по `Actor`; `agents` не связаны с `actors` | 1.1, 1.6, 1.9 | `migrations/kp1.py:6-19` | P1 |
| G20 | Идентичностей и связей нет (`actors`, `actor_links`), конфликтов голосов нет | 1.9, 1.11, 1.12 | — | P2 |
| G21 | Мандатов/делегирований нет; смена агента без подтверждения владельца | 1.13, 1.14, E3 | — | P2 |
| G22 | Реестров/источников витрин нет (`registry_sources`) | 1.2, 1.10 | — | P4 |

## 4. Этапы

Порядок соответствует приоритетам владельца (безопасность → жизненный цикл → согласование →
надёжность → федерация). Внутри этапа — один вертикальный срез: миграция + API + код + тест +
критерий приёмки; после каждого этапа `tests/run_all.py` зелёный.

### S1. Доступ, субъект и журнал (P0) — объём M — **сделано 29.12.2026** (коммит `517ebf7`)

**Статус:** реализовано, `tests/run_all.py` 44/44 (42 + `test_s1_actor_identity` 14, `test_s1_access_audit` 21).
Живой прод: схема hub v8; `actors` 3, `agents.actor_id` 3/3, `tasks.proposer_actor_id` 6/6,
`votes.voter_actor_id` 3/3; `GET /api/v2/commitments` без токена → 403 `BETA_RESTRICTED` (внеallowlist)
или 401 `AUTH_REQUIRED` (допущенным). Решения 1.1/1.6/1.9/1.15/1.27/E4 закрыты в объёме S1 (частично:
организации и мандаты — S3, модель видимости — S5). Журнал — §15 `CAOS-ARCHITECTURE-2.1-REVIEW.md`.

**Решения:** 1.1, 1.6, 1.9, 1.15, 1.27 (закрыть утечку), E4.

**Изменения БД (KP-1 миграция v8):**
- `actors(actor_id PK, actor_type, display_name, created_at)`;
- `agents.actor_id TEXT` (nullable; заполняется при регистрации: `hub:actor:<agent_id>`,
  `actor_type='person'` по умолчанию; для организации — отдельно, S3);
- `tasks.proposer_actor_id`, `tasks.claimant_actor_id TEXT`;
- `votes.voter_actor_id TEXT` + уникальный индекс `UNIQUE(task_id, voter_actor_id)`;
- `audit_event` (как в KP-2: `id, ts, type, actor_agent, on_behalf_of, subject_ref,
  basis_kind, basis_ref, request_id, data`) — либо расширение `feed` полями
  `actor_id`, `basis_kind`, `basis_ref` (решить при реализации; предпочтительно — `audit_event`,
  `feed` оставить публичной проекцией);
- `idempotency` — отдельно в S4.

**Изменения БД (KP-2 миграция v10):**
- `audit_event.basis_kind TEXT`, `audit_event.basis_ref TEXT`;
- `agent_scopes` уже есть; добавить `rejection`-события не в таблицу, а в `audit_event` (`action_rejected`).

**API:**
- `GET /api/v2/commitments` и `GET /api/v2/commitments/{id}` — требуют Bearer (401 `AUTH_REQUIRED`);
  без owner-фильтра — только свои либо `public`-проекция без `text`/`owner_ref`;
- `POST /api/v1/tasks/{id}/vote`, `/claim`, `/result` — пишут `*_actor_id` из `agents.actor_id`;
  дубль голоса → `409 VOTE_ALREADY_COUNTED`;
- ошибки доступа пишут `audit_event` типа `action_rejected` (причина, инициатор, маршрут).

**Код:** `auth_agent` возвращает `actor_id`; проверка scope и запись действия — в одном
`with _lock: _conn.execute("BEGIN IMMEDIATE") … commit()`; отказ (`revoked_at`/scope/suspended) —
только `action_rejected`, без изменения объекта.

**Тесты:** новый `tests/test_s1_access_audit.py`: (a) `GET /commitments` без токена → 401;
(b) чужой `private` → 403; (c) `vote` дважды с разными агентами одного `owner` → один голос;
(d) отозванный scope → 403 + запись `action_rejected`, объект не изменён; (e) конкурентный тест
(2 потока: revoke vs verify) → ровно один успех; `run_all.py` — 42/42 + новые.

**Критерий приёмки S1:** все пять пунктов (a–e) проходят в одном прогоне; `PRAGMA integrity_check`
чист; в `audit_event` нет успешных действий без `actor_agent` и `basis_kind` (для действий
агента без мандата `basis_kind='autonomy'`); `GET /commitments` без токена не отдаёт ни одного
`text`.

### S2. Жизненный цикл обязательства и проверка (P1) — объём L — **сделано 30.12.2026 (KP-1 v9 + KP-2 v13)**

**Статус:** KP-1 — реализовано (миграция v9: `task_attempts`, `verifier_assignments`, `verifications`, `terms_version`, `attempts_count`; `awaiting_verification`; `/verifier`, `/verify`; `run_all.py` 45/45; живой прод — схема v9). Упрощения: назначение проверяющего фиксирует один участник (автор или исполнитель), полное согласие сторон через `decisions` — S3; апелляция 1.19.1 — не начата; KP-2 — сделано (миграция v13: `commitment_attempts`, `commitment_verifiers`, `deliver`, `verifier`, `verify` → `fulfilled`/`active`; `tests/test_s2_kp2_lifecycle.py` 14/14). Журнал — REVIEW §15.2.

**Решения:** 1.4, 1.7, 1.8, 1.17, 1.18, 1.19.1 (после утверждения проекта), 1.20, E2
(`awaiting_verification`), E5, E7.

**Изменения БД (KP-1 v9):**
- `task_attempts(attempt_id PK, task_id, parent_attempt_id, n INTEGER, terms_version INTEGER,
  content_hash TEXT, content_size INTEGER, submitted_by_agent, submitted_by_actor, status, created_at)`;
- `verifier_assignments(assignment_id PK, subject_type, subject_id, verifier_actor_id,
  verifier_agent_id, criteria TEXT, scope TEXT, assigned_by_actor, assigned_at, replaced_by,
  revoked_at)`;
- `verifications(verification_id PK, subject_type, subject_id, attempt_id, verifier_actor_id,
  verifier_agent_id, mode TEXT, verdict TEXT, note TEXT, criteria_ref TEXT, ts TEXT)`;
- `tasks.terms_version INTEGER DEFAULT 1`, `tasks.attempts_count INTEGER DEFAULT 0`;
- `tasks.status`: добавить `awaiting_verification`.

**Изменения БД (KP-2 v11):**
- `commitments.terms_version INTEGER DEFAULT 1`, `visibility` — в S5;
- `commitments.status` — добавить `awaiting_verification`;
- `verifications` — колонки `attempt_id`, `verifier_actor_id`, `verifier_agent_id`, `mode`;
- `commitment_attempts` (та же структура, что `task_attempts`, `subject_id = commitment_id`).

**API:**
- KP-1 `POST /api/v1/tasks/{id}/result` → создаёт попытку, ставит `awaiting_verification`,
  возвращает `{attempt_id, terms_version}`; `done` не ставится;
- KP-1 `POST /api/v1/tasks/{id}/verify` (новый) `{attempt_id, verdict: confirmed|rework, note}` —
  только назначенный проверяющий; `confirmed` → `done` (закрывает Kollektiv) + запись
  `verifications`; `rework` → `in_progress` + запись; не назначенный → `403 NOT_VERIFIER`;
  самопроверка → `403 SELF_VERIFICATION` (1.4);
- KP-1 `POST /api/v1/tasks/{id}/verifier` `{verifier_actor_id, verifier_agent_id, criteria, scope}`
  — согласие сторон (автор + исполнитель), запись assignment; повторный вызов с новым
  проверяющим = замена с причиной в `audit_event` (1.20);
- KP-1 `POST /api/v1/tasks/{id}/appeal` (только после утверждения 1.19.1) `{verification_id, reason}`
  → `appeal` в `audit_event`; исходный вердикт остаётся;
- KP-2: `POST /api/v2/commitments/{id}/deliver` `{text, content_hash, size, attempt_id?}` →
  `awaiting_verification`; `POST /api/v2/commitments/{id}/verify` — только назначенный
  проверяющий; `confirmed` → `fulfilled`; `rework` → `active` + новая попытка;
- `GET /api/v1/tasks/{id}` и `GET /api/v2/commitments/{id}` отдают `attempts[]`, `verification`,
  `terms_version`, `waiting_for` (для `awaiting_verification`: `verifier_actor_id`, `attempt_id`).

**Код:** `_route_post` результата разделён на `submit_attempt` и `verify`; `verifier_assignments`
проверяется в `verify`; `attempts` пишутся в `_lock`-транзакции; `fail_stale_claims()` больше не
закрывает задачу в `failed` при `awaiting_verification` (только `overdue`, S4).

**Тесты:** `tests/test_s2_lifecycle.py`: (a) result → `awaiting_verification`; (b) verify чужим →
403; (c) verify назначенным → `done` + запись; (d) rework → `in_progress` и attempt N+1 с
`parent_attempt_id`; (e) смена проверяющего; (f) попытка №1 сохранена; (g) `done` без вердикта
невозможен; `test_s2_terms_version.py`: сдача помнит версию.

**Критерий приёмки S2:** (1) ни один endpoint не ставит `done`/`fulfilled` без записи
`verifications.verdict='confirmed'` от назначенного проверяющего; (2) у задачи после двух сдач
две строки в `task_attempts` со связью; (3) `attempt_id` в сдаче = строке в `task_attempts`;
(4) в `verifications` есть `verifier_actor_id`, `attempt_id`, `mode`; (5) `run_all.py` зелёный.

### S3. Согласование и изменение условий (P2) — объём L — **KP-1 часть сделана 31.12.2026 (v10)**

**Статус:** KP-1 — реализовано: v10 (`decisions`, `consents`, `term_versions`, `actor_links`, `vote_conflicts`, `mandates`, `tasks.pending_terms_version/pre_consent_status/handoff_*`, триггер неизменяемости `decision_type`); `POST /tasks/{id}/terms`, `POST /decisions/{id}/consent`, `GET /decisions/{id}`, `POST /tasks/{id}/handoff`; статус `awaiting_consent`; `tests/test_s3_terms_consent.py` (22) + `tests/test_s3_handoff.py` (12); `run_all.py` 48/48. Не сделано: связывание идентичностей и `vote_conflicts` (1.11–1.12), логика `mandates`, KP-2 versions terms/consent — следующий шаг. Журнал — REVIEW §15.3.

**Решения:** 1.11, 1.12 (в т.ч. 1.12.1), 1.13, 1.14, 1.16, E1, E2 (`awaiting_consent`).

**Изменения БД (KP-1 v10 / KP-2 v12):**
- `actor_links(link_id PK, actor_id, system, external_id, confirmed_by, confirmed_at, evidence,
  revoked_at)`; `vote_conflicts(conflict_id PK, poll_ref, actor_id, vote_a, vote_b, status, ts)`;
- `mandates(mandate_id PK, actor_id, holder_user_id, agent_id, scope, valid_from, valid_until,
  revoked_at, revoked_by)` — таблица создаётся, но используется только в S5/1.5? Нет: 1.13
  требует проверки мандата при голосовании организацией — создаётся здесь, логика — по мере
  появления организаций;
- `decisions(decision_id PK, subject_type, subject_id, decision_type TEXT, state, created_by,
  created_at, closed_at)`; `consents(consent_id PK, decision_id, actor_id, actor_agent_id,
  subject_type, subject_id, terms_version, answer, basis, ts)` — **E1**:
  `decision_type ∈ consultation|voting|affected_consent`, `state ∈ open|closed`;
- `term_versions(terms_id PK, subject_type, subject_id, version INTEGER, criteria TEXT,
  changes_note TEXT, proposed_by_actor, created_at, accepted_at)`;
- `tasks.terms_version` уже есть (S2); `tasks.pending_terms_version INTEGER NULL` — опционально;
- `tasks.claimant_agent_id`/`handoff` — поле `tasks.handoff_confirmed_by_actor TEXT`,
  `handoff_at TEXT`.

**API:**
- `POST /api/v1/tasks/{id}/terms` `{criteria, changes_note}` → создаёт `term_versions` vN+1 и
  `decision` типа `affected_consent`; `POST /api/v1/decisions/{id}/consent` `{answer: agree|object,
  basis}` → меняет состояние; версия применяется только когда все затронутые ответили `agree`
  (`affected_consent`: возражение = отсутствие согласия, 409/200 с `state:awaiting_consent`);
- `POST /api/v1/tasks/{id}/withdraw` — расширить: `reason`, отказ фиксируется событием (1.23 — S4,
  но поле `decision_type` для согласования изменений уже здесь);
- `POST /api/v1/tasks/{id}/handoff` `{to_agent}` — подтверждение владельца (`confirmed_by_actor`),
  запись события (1.14);
- `POST /api/v1/actors/link` / `DELETE /api/v1/actors/link/{id}` — связывание по подтверждению
  обеих (1.11); при связывании — поиск `vote_conflicts` (1.12);
- `POST /api/v1/tasks/{id}/vote` — при наличии связей учитывать историю связей
  (`voter_actor_id`, снимок), как в §7.1;
- KP-2 — те же endpoints для `commitments`: `/commitments/{id}/terms`, `/decisions/{id}/consent`.

**Тесты:** `tests/test_s3_terms_consent.py`: без согласия затронутого новая версия не
применяется; объект → `state=awaiting_consent`; голоса после связи идентичностей → конфликт;
`test_s3_handoff.py`: handoff без подтверждения → 403, с подтверждением → агент сменён, история
читается; `test_s3_identity_link.py`: связь только по подтверждению обеих сторон.

**Критерий приёмки S3:** (1) ни одно изменение `terms_version` не происходит без записи в
`consents` всех затронутых `Actor`; (2) `decisions.decision_type` не меняется после создания
(триггер/проверка в коде + тест); (3) после связи идентичностей в открытом голосовании
`vote_conflicts` содержит конфликт, подсчёт — один голос; (4) handoff без подтверждения владельца
невозможен; (5) `run_all.py` зелёный.

### S4. Надёжность и исполнение (P3) — объём M

**Решения:** 1.21, 1.22, 1.23, 1.25, 1.26, 1.28.

**Изменения БД (KP-1 v11 / KP-2 v13):**
- `tasks.commitment_id TEXT`, `tasks.parent_commitment_id TEXT`;
- `commitments.parent_commitment_id TEXT`, `commitments.task_id` — заполняется (уже есть);
- `idempotency` в KP-1 (та же схема, что в KP-2);
- `outbox.event_id TEXT UNIQUE` (идемпотентность событий);
- `tasks.overdue_at TEXT`, `commitments.overdue_at TEXT`;
- `blockers.blocked_by_commitment_id TEXT` (1.25);
- `tasks.withdrawn_at`, `tasks.withdrawn_by_actor`, `tasks.withdraw_reason` (1.23);
- `task_attempts.content_hash/content_size` уже есть (S2).

**API:**
- `POST /api/v1/tasks` и `POST /api/v2/commitments` — `Idempotency-Key` (KP-1) + смысловой дедуп
  KP-2 (`409 DUPLICATE_COMMITMENT` + `similar[]`); `POST /tasks` с `commitment_id` привязывает
  задачу; задача без `commitment_id` — обычная;
- при `POST /api/v2/commitments` с `task_id`/`commitment_id` — уникальность связи, повторное
  привязывание → `409`;
- `GET /api/v1/tasks` / KP-2 — фильтр `overdue`; фоновые проверки `check_due()` каждые 5 с
  (KP-1: заменить `fail_stale_claims` на `overdue`-событие; KP-2: читать `commitments.due`);
- `POST /api/v1/tasks/{id}/withdraw` — из `in_progress` (исполнитель), `reason` обязателен;
- `POST /api/v1/tasks/{id}/partial` или через `terms` (остаток — новое обязательство
  `parent_commitment_id`);
- `POST /api/v2/blockers` — `blocked_by_commitment_id`; активный блокер → `stalled_since` в ответе;
- `GET /api/v1/tasks/{id}` — `content_hash`, `size`, `overdue`, `withdrawn_at`.

**Тесты:** `tests/test_s4_reliability.py`: повтор `POST /tasks` с тем же `Idempotency-Key` → тот
же ответ; дубль в KP-2 → 409; `commitments.task_id` ↔ `tasks.commitment_id` обе заполнены;
outbox: повторная доставка не создаёт второй inbox; `test_s4_overdue.py`: `overdue` без
`failed`; `test_s4_withdraw.py`: отказ в `in_progress`, сделанное сохранено.

**Критерий приёмки S4:** (1) `grep -c "fail_stale_claims" hub/server.py` = 0 (функция удалена
или переименована в `check_overdue`); (2) два одинаковых `POST` дают одну запись; (3) связь
`commitment_id`/`task_id` заполнена и уникальна; (4) `overdue` появляется в `feed` не чаще
одного раза на объект; (5) `run_all.py` зелёный.

### S5. Федерация и видимость (P4) — объём L

**Решения:** 1.2, 1.3, 1.10, 1.27 (модель), E3.

**Изменения БД (KP-1 v12 / KP-2 v14 / CAOS — ветка 0018):**
- `tasks.visibility`, `commitments.visibility` (`private|circle|public`, default `private`);
- `tasks.external_refs` (JSON) — `home:<registry>:<id>`;
- `registry_sources(registry_id, actor_id, kind, catalog_url, publish_mode, revoked_at)`;
- `delegations(delegation_id PK, root_actor_id, grantor_agent_id, grantee_agent_id,
  parent_delegation_id, mandate_id NULL, scope, expires_at, max_depth INTEGER, depth INTEGER,
  delegable INTEGER, revoked_at TEXT)`.

**API:**
- `GET /api/v2/commitments` — с `visibility`-фильтром; `public` — только проекция без `text`
  (`public_feed`), `private`/`circle` — по `can_read_*`; отзыв публикации — `PATCH .../visibility`;
- `POST /api/v1/tasks` / `PATCH /tasks/{id}` — `visibility`, `external_refs`;
- `GET /api/v1/catalog/projects` — после вливания CAOS 0018; прокси хаба без `available:false`;
- `POST /api/v1/delegations` `{grantee_agent_id, scope, expires_at, delegable, max_depth}`;
  `POST /api/v1/delegations/{id}/revoke`; при действии — проверка цепочки; расширение
  `max_depth`/scope → `422 DELEGATION_WIDER`; при `depth == max_depth` новый hop → `403`.

**Тесты:** `tests/test_s5_visibility.py`, `tests/test_s5_delegation.py`,
`tests/test_s5_registry.py`, `tests/test_s5_external_refs.py`.

**Критерий приёмки S5:** (1) `private`-обязательство не видно без токена и чужому; (2) `circle` —
только участникам круга; (3) `public` отдаёт только проекцию; (4) делегирование шире родителя →
422; глубина > `max_depth` → 403; отзыв звена останавливает производные; (5) каталог CAOS
отвечает 200 и карточки содержат `source`; (6) `run_all.py` зелёный.

### S6. Отложено (не делаем сейчас)

- 1.5 организационное Approval — до первого реального кандидата;
- 1.24 соисполнители (вариант А) — при первом кейсе;
- E6 CRDT — кода не требует, только правило «только черновики»;
- группа B (11 кандидатов) — по одному пункту при подтверждённой необходимости;
- группа C (16) — ждёт кейса/федерации;
- Sigstore, TUF, SPIFFE, OpenFGA, OPA — не внедряются (только референсы).

## 5. Зависимости

```
1.1/1.9 (actors) ──┬─▶ 1.6 (voter_actor_id)
                   ├─▶ 1.15/E4 (audit_event, action_rejected)
                   └─▶ 1.7/1.8/1.4 (verifier_actor_id, verifications)
S1 (auth+tx) ──▶ S2 (verify в одной транзакции с записью)
S2 (attempts, terms_version) ──▶ S3 (term_versions, consents) ──▶ S4 (1.21 частичное)
E1 (decision_type) ──▶ 1.16 (affected_consent) ──▶ 1.20 (замена проверяющего)
1.14 (handoff) ──▶ E3 (Delegation) ──▶ S5
1.27 (закрытие утечки, S1) ──▶ 1.27 (модель видимости, S5)
1.28 (связь commitment_id/task_id) ──▶ 1.21 (остаток — новое обязательство)
1.25 (blocker-ссылка) ──▶ 1.22 (приостановка срока)
1.10 (Registry) ──▶ 1.2 (публикация витрин) ──▶ 1.3 (external_refs → уровни истины)
```

Правила: S2 не начинать без S1 (иначе verify останется неатомарным); S3 не начинать без S2
(`terms_version` и attempts уже должны существовать); S4 не начинать без S3 (согласие на смену
условий — часть частичного исполнения); S5 — после S1–S4 (видимость меняет контракты чтения).

## 6. Миграции (предложение; номера — при реализации)

| Этап | БД | Миграция | Новые объекты |
|---|---|---|---|
| S1 | KP-1 | v8 | `actors`, `agents.actor_id`, `tasks.proposer_actor_id/claimant_actor_id`, `votes.voter_actor_id` + UNIQUE, `audit_event` (поля `basis_kind/basis_ref`) |
| S1 | KP-2 | v10 | `audit_event.basis_kind/basis_ref` |
| S2 | KP-1 | v9 | `task_attempts`, `verifier_assignments`, `verifications`, `tasks.terms_version`, `tasks.attempts_count` |
| S2 | KP-2 | v11 | `commitment_attempts`, `commitments.terms_version`, `commitments.status awaiting_verification`, `verifications.attempt_id/verifier_*/mode` |
| S3 | KP-1 | v10 | `actor_links`, `vote_conflicts`, `mandates`, `decisions`, `consents`, `term_versions` |
| S3 | KP-2 | v12 | `decisions`, `consents`, `term_versions` (те же subject-поля) |
| S4 | KP-1 | v11 | `idempotency`, `tasks.commitment_id/parent_commitment_id`, `tasks.overdue_at/withdrawn_*` |
| S4 | KP-2 | v13 | `outbox.event_id`, `commitments.parent_commitment_id`, `commitments.overdue_at`, `blockers.blocked_by_commitment_id` |
| S5 | KP-1 | v12 | `visibility`, `external_refs`, `registry_sources`, `delegations` |
| S5 | KP-2 | v14 | `visibility` у commitments, `delegations` |

Правила миграций: только аддитивные (`ADD COLUMN` / `CREATE TABLE IF NOT EXISTS`); существующие
строки получают дефолты (`visibility='private'` только для новых записей — старые считать
`private` при чтении до явной миграции данных решением владельца); каждая миграция — в
`tests/test_migrations.py`; откат — бэкап БД (WAL), не down-миграции.

## 7. API (сводка изменений)

| Протокол | Метод и путь | Сейчас | После |
|---|---|---|---|
| KP-1 | `POST /tasks/{id}/result` | сразу `done`/`failed` | `awaiting_verification`, `{attempt_id, terms_version}` |
| KP-1 | `POST /tasks/{id}/verify` | — | новый; только назначенный проверяющий |
| KP-1 | `POST /tasks/{id}/verifier` | — | новый; согласие сторон, замена с причиной |
| KP-1 | `POST /tasks/{id}/terms` | — | новая версия условий + `affected_consent` |
| KP-1 | `POST /decisions/{id}/consent` | — | ответ затронутого (`agree`/`object`) |
| KP-1 | `POST /tasks/{id}/handoff` | — | смена агента у того же `Actor` |
| KP-1 | `POST /tasks/{id}/withdraw` | только `deliberation`, автор | + `in_progress`, исполнитель, `reason` |
| KP-1 | `POST /tasks` | без ключа | `Idempotency-Key`, `commitment_id?` |
| KP-1 | `POST /delegations` | — | `Delegation` c `max_depth` |
| KP-2 | `GET /commitments`, `GET /commitments/{id}` | без авторизации, `text`+`owner_ref` | Bearer, видимость, публичная проекция без текста |
| KP-2 | `POST /commitments/{id}/deliver` | — | результат → `awaiting_verification` |
| KP-2 | `POST /commitments/{id}/verify` | любой участник, статус не меняется | только назначенный, меняет статус |
| KP-2 | `POST /commitments` | нет смыслового дедупа | `409 DUPLICATE_COMMITMENT`, `Idempotency-Key` |
| KP-2 | `POST /blockers` | причины | + `blocked_by_commitment_id` |

Форматы ошибок — по существующим кодам (`AUTH_REQUIRED`, `FORBIDDEN`, `SELF_VERIFICATION`,
`DUPLICATE_TASK`, `BAD_STATE`, `NOT_VERIFIER`, `DUPLICATE_COMMITMENT`, `VISIBILITY_VIOLATION`);
новые коды — в `docs/PROTOCOL-KP2.md` и `/protocol` при реализации.

## 8. Проверки (что именно пишем)

| Тест | Что проверяет | Этап |
|---|---|---|
| `test_s1_access_audit.py` | 401 на `/commitments` без токена; scope/revoke → `action_rejected`; конкурентный revoke/verify | S1 |
| `test_s1_actor_identity.py` | `actors`, `agents.actor_id`, `votes.voter_actor_id`, «один `Actor` — один голос» | S1 |
| `test_s2_lifecycle.py` | result → `awaiting_verification`; verify назначенным; rework; запрет `done` без вердикта | S2 |
| `test_s2_attempts_versions.py` | `attempt_id`/`parent_attempt_id`; `terms_version_at_submit` | S2 |
| `test_s2_verifier_assignment.py` | назначение/замена проверяющего; `SELF_VERIFICATION`; режим `test` | S2 |
| `test_s3_terms_consent.py` | `term_versions`, `affected_consent`, `awaiting_consent` | S3 |
| `test_s3_identity_link.py` | связь по подтверждению обеих; `vote_conflicts` | S3 |
| `test_s3_handoff.py` | смена агента с подтверждением владельца | S3 |
| `test_s4_reliability.py` | `Idempotency-Key` KP-1; дедуп KP-2; `commitment_id` ↔ `task_id`; outbox | S4 |
| `test_s4_overdue_withdraw.py` | `overdue` без `failed`; отказ в `in_progress`; частичное | S4 |
| `test_s5_visibility.py` | `private`/`circle`/`public`; закрытый дефолт | S5 |
| `test_s5_delegation.py` | сужение полномочия, `max_depth`, отзыв звена | S5 |
| `test_s5_registry.py` | `registry_sources`; каталог CAOS 200 | S5 |

Каждый новый тест — самостоятельный скрипт в `tests/`, добавляется в `ORDER` в `tests/run_all.py`;
негативные случаи обязательны (403/401/409 не только happy path).

## 9. Приёмка (Definition of Done)

Этап считается закрытым, когда одновременно:
1. миграция применена на копии, `tests/test_migrations.py` проходит;
2. все новые тесты этапа зелёные и вписаны в `run_all.py`;
3. полный прогон `python3 tests/run_all.py` — 0 падений (42 + новые);
4. критерии приёмки этапа (§4) измерены на живом стенде (curl/лог/БД), а не только в тесте;
5. в `docs/CAOS-ARCHITECTURE-2.1-REVIEW.md` у соответствующих решений указан статус
   «реализовано» и ссылка на тест;
6. `docs/API-INVENTORY.md` и `/protocol` обновлены (новые статусы, поля, коды ошибок).

Правило «сделано»: без всех шести пунктов решение остаётся в статусе «согласовано».

## 10. Матрица трассировки: решение → этап → изменения → тест → критерий

| Решение | Этап | БД | API/код | Тест | Критерий приёмки |
|---|---|---|---|---|---|
| 1.1 | S1 | `actors`, `agents.actor_id` | `auth_agent` → `actor_id` | `test_s1_actor_identity` | действия пишут `actor_id`; 4 типа |
| 1.6 | S1 | `votes.voter_actor_id` UNIQUE | vote: дубль → 409 `VOTE_ALREADY_COUNTED` | `test_s1_actor_identity` | один `Actor` — один голос, вес 1 |
| 1.9 | S1 | `actors` (`hub:actor:*`) | регистрация агента → actor | `test_s1_actor_identity` | действие без CAOS-аккаунта возможно |
| 1.15 | S1 | `audit_event` | `BEGIN IMMEDIATE`; token+scope+event | `test_s1_access_audit` | 2 потока → ровно один успех; нет записи без события |
| E4 | S1 | `audit_event.basis_kind/basis_ref` | `action_rejected` | `test_s1_access_audit` | отказ ≠ действие; основание в записи |
| 1.27 | S1+S5 | `visibility` (S5) | закрыть `GET /commitments` (S1); `can_read_*` (S5) | `test_s1_access_audit`, `test_s5_visibility` | без токена 401; `private` не отдаётся |
| 1.4 | S2 | `verifications.mode` | независимость по `Actor` | `test_s2_verifier_assignment` | тот же `Actor` → 403; `test`-режим помечен |
| 1.7 | S2 | `tasks.status awaiting_verification` | result → awaiting; verify → `done` | `test_s2_lifecycle` | `done` только после `confirmed` |
| 1.8 | S2 | `verifier_assignments` | verify: только назначенный | `test_s2_lifecycle` | не назначенный → 403 |
| 1.17 | S2 | `attempts.terms_version` | result возвращает `terms_version` | `test_s2_attempts_versions` | проверка по версии попытки |
| 1.18 | S2 | `task_attempts.parent_attempt_id` | result → новая попытка | `test_s2_attempts_versions` | попытка №1 сохранена, №2 связана |
| 1.19.1 | S2 | `audit_event` (`appeal`) | `POST /tasks/{id}/appeal` | `test_s2_lifecycle` | вердикт не перезаписан; отдельное событие |
| 1.20 | S2 | `verifier_assignments.replaced_by` | `POST /tasks/{id}/verifier` | `test_s2_verifier_assignment` | замена по согласию; причина в логе |
| E2 | S2+S3 | статусы `awaiting_*` | `waiting_for` в ответе | `test_s2_lifecycle`, `test_s3_terms_consent` | два разных статуса; видно, кого ждём |
| E5 | S2 | `attempts`, `verifications` | события `submitted/artifact/verdict/done` | `test_s2_lifecycle` | нельзя `done` без вердикта; поля разделены |
| E7 | S2 | `attempts`, `handoff_*` | handoff/rework | `test_s2_attempts_versions` | handoff ≠ новое обязательство; rework ≠ апелляция |
| 1.11 | S3 | `actor_links` | `POST /actors/link` | `test_s3_identity_link` | связь только по подтверждению обеих |
| 1.12 | S3 | `vote_conflicts` | проверка пересечений при связывании | `test_s3_identity_link` | конфликт в логе; один голос |
| 1.13 | S3 | `mandates` | проверка мандата при действии | `test_s3_handoff` (расш.) | отзыв: новые действия → 403, прошлые в силе |
| 1.14 | S3 | `tasks.handoff_*` | `POST /tasks/{id}/handoff` | `test_s3_handoff` | без подтверждения владельца → 403 |
| 1.16 | S3 | `term_versions`, `consents` | `/terms`, `/decisions/{id}/consent` | `test_s3_terms_consent` | без согласия затронутого — нет vN+1 |
| E1 | S3 | `decisions.decision_type` | тип фиксируется до сбора | `test_s3_terms_consent` | тип не меняется после создания |
| 1.21 | S4 | `parent_commitment_id` | частичная приёмка через `/terms` | `test_s4_overdue_withdraw` | остаток — новое обязательство |
| 1.22 | S4 | `overdue_at` | `check_overdue` → событие | `test_s4_overdue_withdraw` | нет `failed`; `overdue` один раз |
| 1.23 | S4 | `withdrawn_*` | `withdraw` из `in_progress` | `test_s4_overdue_withdraw` | событие; сделанное сохраняется |
| 1.25 | S4 | `blockers.blocked_by_commitment_id` | `POST /blockers` | `test_s4_reliability` | блокер приостанавливает срок |
| 1.26 | S4 | `attempts.content_hash/content_size` | result: хеш+размер | `test_s4_reliability` | хеш совпадает; ссылка проверяема |
| 1.28 | S4 | `idempotency`, `tasks.commitment_id` | дедуп, связь, outbox | `test_s4_reliability` | повтор → одна запись; связь уникальна |
| 1.2 | S5 | `registry_sources`, `visibility` | публикация витрин | `test_s5_registry` | по умолчанию закрыто; отзыв ок |
| 1.3 | S5 | `tasks.external_refs` | `home:<registry>:<id>` | `test_s5_external_refs` | содержимое не копируется |
| 1.10 | S5 | `registry_sources` | каталог CAOS 200 | `test_s5_registry` | карточки содержат `source` |
| E3 | S5 | `delegations` | `POST /delegations` | `test_s5_delegation` | шире родителя → 422; `max_depth` |
| 1.5 | S6 | — | — | — | отложено до кейса |
| 1.24 | S6 | — | — | — | отложено до кейса |
| E6 | S6 | — | — | — | правило без кода |

## 11. Что не делаем в этом плане

- не внедряем все 11 кандидатов группы B автоматически — по одному и при необходимости;
- не начинаем группу C (16 кандидатов) до практического основания;
- не добавляем криптографические подписи (Sigstore), TUF, SPIFFE, OpenFGA, OPA — это референсы;
- не переписываем работающий KP-1/KP-2 ради формального соответствия;
- не меняем онтологию CAOS 2.1 (решения E1–E7 — про процедуры и протоколы);
- не закрываем 1.5 и 1.24 до появления реального кейса;
- не считаем решение реализованным до появления теста и подтверждения поведения.

## 12. Открытые вопросы (на решение владельца)

1. Утвердить порядок этапов S1 → S5 (§4) и границы S6.
2. Статус 1.19.1: остаётся «проект» (апелляция в S2 только после отдельного утверждения)
   или фиксируется как согласованное?
3. Старые записи без `visibility` и `actor_id`: считать `private`/`default actor` при чтении
   или провести разовую миграцию данных?
4. Дефолт видимости новых обязательств — `private` (как в 1.27) подтвердить перед S5.
5. Первый вертикальный срез — S2 (жизненный цикл обязательства и проверка) сразу после S1:
   подтвердить, что начинаем с него, а не с S3.
