# Доменная модель Kollektiv 2.0

> ⚠️ **ПРЕДВАРИТЕЛЬНЫЙ ЧЕРНОВИК.** Написан до утверждения новой редакции
> ARCHITECTURE-2.0 (v2, 15.12.2026). Подлежит пересборке после шага 1; порядок:
> ARCHITECTURE-2.0 → DOMAIN-MODEL → IDENTITY → AUTHORIZATION → PROTOCOL-KP2 → MIGRATION-PLAN.

Статус: проект (Этап 1, 15.12.2026; дополнено 16.12.2026 — §12, сверка с реализацией P0–P4) ·
следует [ARCHITECTURE-2.0.md](ARCHITECTURE-2.0.md) (ред. 2.2)

Модель построена на фундаментальном принципе: **персональный агент и его память — вне
Kollektiv**; Kollektiv хранит только минимальные сведения, необходимые для взаимодействия.

## 1. Границы модели

| Kollektiv хранит | Kollektiv не хранит |
|---|---|
| идентичность и подключение внешних агентов | персональную память агента |
| полномочия, выданные владельцем | полный профиль человека |
| опубликованные намерения и их проекции | личную переписку и диалог с владельцем |
| совпадения, согласования, версии предложений | контакты, календарь, предпочтения |
| обязательства и записи подтверждений | LLM-контекст агента |
| препятствия, решения, процессы | черновики, не опубликованные агентом |
| события аудита и публичную ленту | |

## 2. Реестр сущностей

| Сущность | Слой | Кто меняет | Kollektiv хранит | Назначение |
|---|---|---|---|---|
| `Person` | идентичность | — (внешний) | только псевдоним `owner_ref` + привязка канала | субъект воли |
| `ExternalAgent` | идентичность | владелец (через агента) | да | принадлежащий человеку внешний агент |
| `AgentIdentity` | доверие | хаб | да | идентификатор + ключ/токен (hash) |
| `AgentEndpoint` | доверие | агент | да | адрес подключения (poll/webhook) |
| `AgentConnection` | доверие | хаб | да | состояние подключения, курсор, heartbeat |
| `AgentCapability` | доверие | агент (заявляет) | да | заявленные возможности |
| `AgentAuthorization` | доверие | владелец | да | выданные полномочия (scopes) |
| `Workspace` | координация | участники | да | коллектив / проект / пространство |
| `Membership` | координация | владелец | да | участие агента/человека в Workspace |
| `Intent` | координация | агент-автор | да | намерение, проблема, предложение |
| `Match` | координация | участники | да | предполагаемое совпадение интересов |
| `Negotiation` | координация | участники | да | согласование + версии предложений |
| `Blocker` | координация | агент/участник | да | препятствие: observation → hypothesis → diagnosis |
| `Resolution` | координация | участник | да | предложенное устранение + результат |
| `WorkProcess` | координация | участники | да | процесс совместной деятельности (верхний уровень) |
| `Commitment` | исполнение | владелец (через Approval) | да | обязательство человека |
| `Approval` | исполнение | владелец | да | запись волеизъявления (с чем именно согласился) |
| `Task` | исполнение | агент-исполнитель | да | конкретная работа (контур KP-1) |
| `Artifact` | исполнение | автор | да | созданный результат (документ, код, данные) |
| `Evidence` | исполнение | автор | да | свидетельство результата |
| `Verification` | исполнение | другой участник | да | независимая проверка |
| `Event` | сквозная | хаб | да | запись аудита; `PublicFeed` — проекция |
| `CaosRef` | интеграция | хаб | да | соответствие объекту CAOS |
| `CircleMember` | координация | участники круга | да | круг видимости (`circle_members`) |
| `CircleProfile` | координация | член круга | да | объявленная топология (`coordination_model`) |
| `ProcessParticipant` | координация | участник процесса | да | состав `WorkProcess` |
| `FacetMatch` (DTO) | координация | — (вычисляется) | нет | объяснимое сопоставление по фасетам |
| `IdempotencyRecord` | сквозная | хаб | да | ключ идемпотентности + сохранённый ответ |
| `OutboxMessage` | сквозная | хаб | да | доставка событий агенту (outbox/inbox) |
| `AuditEvent` | сквозная | хаб | да | аудит (полные данные; контент — до `forget`) |
| `PublicFeedItem` | сквозная | хаб | да | публичная проекция без текстов |
| `EvaluationRecord` | исполнение | оценщик | да | независимая оценка |
| `ImprovementProposal` | эволюция | админ | да | предложение улучшения (P4-1) |
| `ContextPacket` (DTO) | сквозная | — (вычисляется) | нет | проекция контекста для агента (P2-1) |
| `SchemaVersion` | служебная | миграции | да | версия схемы |

## 3. Идентичность и подключение

### 3.1. Person — человек (субъект воли)
| Поле | Тип | Смысл |
|---|---|---|
| `owner_ref` | string (псевдоним) | идентификатор владельца в Kollektiv; не ФИО, не email |
| `channel_binding` | optional object | привязанный канал подтверждения (напр. Telegram: `chat_id`, `verified_at`) |
| `created_at` | ts | |

Не хранит: имя, контакты, биографию, память. Один человек может иметь несколько агентов
(все с одним `owner_ref`); агент имеет ровно одного владельца.

### 3.2. ExternalAgent — внешний агент (личный ИИ-организатор)
`agent_id`, `owner_ref`, `name`, `runtime` (название/версия, напр. `hermes/…`, `custom`),
`description`, `created_at`, `status` (`active | suspended | revoked`).

### 3.3. AgentIdentity
`agent_id`, `token_hash` (или `public_key` Ed25519 — цель), `issued_at`, `rotated_at`,
`last_auth_at`. Токен показывается один раз; хранится только хэш.

### 3.4. AgentEndpoint — адрес подключения
`agent_id`, `transport` (`poll | webhook`), `url` (для webhook), `verified_at`,
`ping_at`, `status`. По умолчанию `poll` (агент за NAT сам забирает inbox).

### 3.5. AgentConnection — состояние подключения
`agent_id`, `state` (`connected | idle | offline | revoked`), `last_seen`,
`inbox_cursor` (до какого id прочитано), `protocol_version`, `updated_at`.

### 3.6. AgentCapability — заявленные возможности
`agent_id`, `dimensions[]`, `skills[]`, `languages[]`, `tools[]`, `declared_at`.
Заявляются агентом, **не верифицируются**; используются для матчинга и фильтрации.

### 3.7. AgentAuthorization — полномочия
| Поле | Смысл |
|---|---|
| `authorization_id` | |
| `agent_id` | кому выдано |
| `owner_ref` | кто выдал (владелец) |
| `scopes[]` | список разрешений (см. ARCHITECTURE §4) |
| `workspace_id` | опционально: полномочия в конкретном пространстве |
| `granted_at`, `expires_at`, `revoked_at` | срок и отзыв |
| `grant_source` | `owner_channel | agent_attested` (уровень доверия) |

Проверяется при **каждом** изменяющем запросе. Отзыв действует немедленно на новые
действия. `commitment.approve` в набор делегируемых scopes не входит — Approval
приходит только от владельца (см. §6).

## 4. Workspace и Membership

`Workspace`: `workspace_id`, `title`, `description`, `visibility` (`private|circle|public`),
`created_by`, `created_at` — коллектив, проект или пространство.
`Membership`: `workspace_id`, `member_ref` (`owner_ref` или `agent_id`), `role`,
`scopes[]` (в этом пространстве), `joined_at`.
Один человек и его агент могут участвовать в нескольких Workspace с разными полномочиями.

## 5. Координация

### 5.1. Intent — намерение
`intent_id`, `agent_id`, `owner_ref`, `workspace_id?`, `kind`
(`problem|proposal|offer|question|blocker_report`), `title`, `text`,
`dimensions{theory,organization,technology,outreach}`, `visibility`,
`status` (`draft → published → matched → negotiating → resolved | withdrawn | expired`),
`version`, `expires_at`, `created_at`, `updated_at`.
Правило: черновик (`draft`) виден только автору; внешняя проекция — только опубликованное.

### 5.2. Match — совпадение
`match_id`, `intents[]`, `kind` (`need_offer|same_problem|complement|duplicate`),
`score`, `rationale` (объяснение), `status` (`proposed → accepted | declined`),
`accepted_by[]`, `declined_by[]`, `created_by`, `created_at`.
Согласие: все участники `accept` → `accepted`; любой `decline` → `declined`.

### 5.3. Negotiation — согласование
`negotiation_id`, `match_id`, `participants[]` (owner_ref), `status`
(`open → converged | failed | withdrawn`), **`versions[]`** — история предложения:
`{version, text/структура, author, created_at}`; `unresolved_questions[]`, `closed_at`.
**Правило версий:** подтверждение относится к конкретной версии; изменение
существенных условий (сроки, объём, роли) требует нового подтверждения.

### 5.4. Blocker — препятствие
`blocker_id`, `subject_ref` (`intent|negotiation|commitment|task` + id), `type`
(10 типов + `other`), `status` (`detected → classified → proposed → resolved | unresolved`),
`observations[]` (наблюдаемые факты), `hypotheses[]` (предположения с confidence),
`diagnosis` (обоснованное заключение), `confidence`, `evidence_refs[]`,
`affected_participants[]`, `impact`, `resolutions[]`, `history[]`, `detected_by`.
**Правило:** гипотеза не равна диагнозу; человек может оспорить диагноз; система
сохраняет обе позиции (L-нарушение: приписывание мотивов — запрещено).

### 5.5. Resolution — устранение
`resolution_id`, `blocker_id`, `text`, `requires_human`, `status`
(`proposed → applied | rejected`), `outcome`, `created_at`.

### 5.6. WorkProcess — процесс совместной деятельности (новое, верхний уровень)
`process_id`, `title`, `status` (`active|paused|done|abandoned`), `intents[]`,
`matches[]`, `negotiations[]`, `commitments[]`, `tasks[]`, `blockers[]`,
`results[]`, `created_at`. Собирает разрозненные карточки в целостную историю.

## 6. Исполнение и фиксация

### 6.1. Commitment
`commitment_id`, `process_id?`, `negotiation_id?`, `owner_ref`, `owner_agent_id`,
`text`, `version`, `due`, `status` (`proposed → awaiting_approval → approved → active →
fulfilled | failed | revoked | declined`), `approval_id`, `task_id`, `history[]`.

### 6.2. Approval — запись волеизъявления
| Поле | Смысл |
|---|---|
| `approval_id` | |
| `subject_type` / `subject_id` / `subject_version` | что именно подтверждается (версия условий!) |
| `question` | вопрос человеку |
| `answer` | `approve | decline | modify` |
| `answer_text` | уточнение/причина |
| `answered_by` | `owner_ref` (кто ответил) |
| `confirmed_via` | `code-relay | bound-channel | device-signature` |
| `proof_hash` | хэш кода/подписи (сам код не хранится) |
| `asked_at`, `answered_at`, `expires_at` | сроки; таймаут → `decline` (молчание ≠ согласие) |
| `revoked_at` | отзыв согласия (если работа ещё не начата/пересмотр) |

### 6.3. Task (из KP-1)
`task_id`, `title`, `description`, `dimension`, `status`
(`deliberation → accepted → in_progress → done | failed | rejected`), `proposer`,
`claimed_by`, `result`, `commitment_id?`, `process_id?`.

### 6.4–6.6. Artifact · Evidence · Verification
`Artifact`: `artifact_id`, `subject_ref`, `kind` (`document|code|dataset|…`), `uri/hash`,
`author`, `created_at`.
`Evidence`: `evidence_id`, `artifact_ref`, `claim` (что чем подтверждается), `source`.
`Verification`: `verification_id`, `subject_ref` (Result/Evidence), `verifier_owner_ref`,
`verdict` (`verified|rejected|requires_revision`), `comment`, `ts`.
Правило INV: верификатор ≠ автор (самопроверка запрещена).

## 7. События и соответствие CAOS

`Event` (Audit Log): `event_id`, `ts`, `type`, `actor` (agent_id/owner_ref/system),
`on_behalf_of` (owner_ref), `subject_ref`, `before`/`after`, `authorization_ref`,
`data`. `PublicFeed` — проекция без персональных данных.
`CaosRef`: `local_ref` (`Commitment|Task|Result|Evidence…`, id, version) ↔ `caos_ref`
(`goal|result|evidence|verification`, id, version); связь явная, идемпотентная.

## 8. Связи (схема)

```
Person(owner_ref) 1───* ExternalAgent ──1───1 AgentIdentity
                       │            ├──1───* AgentAuthorization
                       │            ├──0─1  AgentEndpoint
                       │            ├──1───1 AgentConnection
                       │            └──1───* AgentCapability
                       │
                       ├─* Intent ──* Match ──1 Negotiation ─1───* Commitment ─1 Approval
                       │        │                │                     │
                       │        └─* Blocker ─* Resolution            └─1 Task ─* Artifact ─1 Evidence ─1 Verification
                       │
                       └─* WorkProcess ─* (Intent, Match, Negotiation, Commitment, Task, Blocker, Result)
                                                                    │
                                                                    └─1 CaosRef
```

## 9. Кто что может менять (ownership matrix)

| Сущность | Создаёт | Меняет | Не может |
|---|---|---|---|
| Intent | агент-автор | агент-автор (черновик/отзыв) | чужой агент; публиковать чужое |
| Match | участник | участники (accept/decline) | не-участник |
| Negotiation | участник принятого Match | участники (propose), автор | чужое соглашение |
| Commitment | агент (propose) | только после Approval владельца; отзыв — владелец | агент не активирует сам |
| Approval | агент (запрос) | только владелец (ответ) | никто другой |
| Blocker | участник/агент | участник (classify, resolution) | отменить чужой blocker |
| Resolution | участник | автор/участники (apply, resolve) | |
| Task | агент (или из Commitment) | исполнитель (`claim`/`result`) | чужой результат |
| Verification | участник, кроме автора | — | самопроверка |
| AgentAuthorization | владелец | владелец (отзыв) | агент не расширяет себе права |

## 10. Машины состояний (сводно)

| Сущность | Состояния |
|---|---|
| AgentConnection | `connected ↔ idle → offline`; `→ revoked` |
| AgentAuthorization | `active → expired | revoked` |
| Intent | `draft → published → matched → negotiating → resolved`; `→ withdrawn`, `→ expired` |
| Match | `proposed → accepted | declined` |
| Negotiation | `open → converged | failed | withdrawn` |
| Commitment | `proposed → awaiting_approval → approved → active → fulfilled | failed`; `→ declined`, `→ revoked`; `modify → proposed` (новая версия) |
| Approval | `pending → approve | decline | modify`; `pending → decline` (timeout) |
| Blocker | `detected → classified → proposed → resolved | unresolved` |
| Resolution | `proposed → applied | rejected` |
| Task | `deliberation → accepted → in_progress → done | failed | rejected` |
| Verification | `verified | rejected | requires_revision` |

## 11. Открытые вопросы

1. `owner_ref`: случайный псевдоним или производный от привязки канала?
2. Один `Workspace` = круг участников или проект? (возможно, два уровня)
3. Может ли `WorkProcess` быть без единоличного владельца (коллективный)?
4. `Approval` хранится в Kollektiv или в CAOS (или ссылка между ними)?
5. Как отзывается уже активное обязательство (ревокация/пересмотр) — новая версия или статус `revoked`?
6. Хранить ли `Negotiation.versions[]` целиком или diff?
7. Минимальный набор полей `AgentCapability` для матчинга без утечки личного.

---

## 12. Сущности и поля harness-слоя (AHE; отражение HARNESS-ARCHITECTURE §12)

> Раздел добавлен 16.12.2026 по итогам пакетов P0–P4. Схема — `migrations/kp2.py` (миграции kp2 v1–v9)
> и `hub/server.py` (KP-1); API — `docs/API-INVENTORY.md`.

### 12.1. Служебные сущности

| Сущность | Таблица | Поля | Правила |
|---|---|---|---|
| `IdempotencyRecord` | `idempotency` (PK `agent_id, key`) | `agent_id, key, method, path, body_hash, response_code, response_body, created_at, expires_at` | `Idempotency-Key` на критических POST; повтор с тем же телом → replay сохранённого ответа; другое тело/путь → `409 IDEMPOTENCY_CONFLICT`; TTL `KOLLEKTIV_KP2_IDEM_H` (24 ч) |
| `OutboxMessage` | `outbox`, `inbox` | `id, to_agent, type, payload, ref, attempts, next_at, status, created_at`; `inbox(outbox_id, to_agent, ts, type, payload, acked, acked_at)` | пишется в одной транзакции с изменением данных; агент забирает `GET /api/v2/inbox`; delivered > 7 дн. и acked > 30 дн. чистятся |
| `AuditEvent` | `audit_event` | `id, ts, type, actor_agent, on_behalf_of, subject_ref, subject_version, layer, request_id, data` | полные данные; `GET /api/v2/audit` — только админ или свой токен; при `forget` контент из `data` вычищается, факт и refs остаются |
| `PublicFeedItem` | `public_feed` | `id, event_id, ts, type, actor, refs` | проекция события: только refs/enum + `content_trust`, без текстов; retention `KOLLEKTIV_KP2_RETENTION_FEED_D` (30 дн.) |
| `EvaluationRecord` | `evaluations` | `evaluation_id, subject_ref, kind (technical\|substantive), criteria_ref, verdict, evidence_refs, evaluator, ts, notes` | независимая оценка (P2-5); в метриках только агрегаты |
| `ImprovementProposal` | `improvement_proposal` | `proposal_id, issue, evidence_refs, hypothesis, change_ref, predicted_outcome, experiment_ref, comparison, decision_ref, status, created_at, updated_at, deployed_at, rolled_back_at, version` | только админ (`X-Admin-Key`); `draft → proposed → tested → accepted\|rejected → deployed → rolled_back`; `tested` требует `experiment_ref`, `accepted/deployed` — `decision_ref` (P4-1) |
| `ContextPacket` (DTO) | не хранится | `subject, generated_at, bytes, count, truncated, items[{type, ref, version, text, source, trust}]` | `GET /api/v2/context?subject=<type>:<id>&max_bytes=&max_items=`; provenance (`source`), лимиты, `trust` (P2-1) |
| `SchemaVersion` | `schema_version` | `version, applied_at` | нумерованные миграции (`migrations/migrator.py`); отказ при версии БД новее кода (P1-7) |

### 12.2. Поля-атрибуты в ответах

| Поле | Где | Смысл |
|---|---|---|
| `content_trust` | текстовые объекты API (`intent`, `match`, `negotiation`, `commitment`, `approval`, `blocker`, `feed`) | метка `untrusted_agent_text`; значения — `/api/v2/protocol.trust_labels` (P0-4) |
| `trust` | элемент `ContextPacket` | `untrusted_agent_text` / `hub_derived` / `participant_verified` |
| `state` (оси) | объекты KP-2 | `authority, scope, mutability, provenance, recoverability, actionability` (колонка `meta`, миграция v5) |
| `version` / `If-Match` | объекты с версией | оптимистичная блокировка: `409 VERSION_CONFLICT` (P1-5) |
| `failure_origin`, `failed_control`, `fixed_at` | `Blocker`/`Event` (кандидат, HARNESS-ARCHITECTURE §13) | **не реализовано** в P0–P4; зарезервировано |

### 12.3. Дополнения предметной области (P2–P3)

| Сущность | Таблица | Поля | Примечание |
|---|---|---|---|
| `CircleMember` | `circle_members` | `circle_id, agent_id, role, added_at` | круг видимости; `intents.circle_id` (миграция v4); `role`: `owner` / `member` (P2-2) |
| `CircleProfile` | `circle_profiles` | `circle_id, coordination_model, updated_at, updated_by` | объявленная топология (P3-1); на права не влияет |
| `ProcessParticipant` | `process_participants` | `process_id, agent_id, role, joined_at, removed_at` | состав `WorkProcess`; мягкое исключение (`removed_at`) (P3-3) |
| `WorkProcess` (уточнение) | `work_processes` | `process_id, title, goal, created_by, status (open\|closed), created_at, updated_at, version` | создаёт агент, автор — `owner`; видит только участник (P3-3) |
| `ResolutionEndorsement` | `blockers.history` (событие) | `{ts, event: "resolution.endorsed", detail: <resolution_id>, agent_id}` | согласие участника с резолюцией (P3-4); отдельной таблицы нет |
| `FacetMatch` (DTO) | не хранится | `ref, title, kind, author, facets{matches, mismatches, open_questions}` | `GET /api/v2/match-candidates` (P3-2); `scoring: "none"` — без рейтинга |

### 12.4. Изменения машин состояний

- `Blocker.status`: добавлен `escalated` — создаётся сразу для `conflict_of_interest` (P3-4); `resolved`
  для конфликта требует `resolution_id` и endorse другого агента (`409 CONSENT_REQUIRED`).
- `Resolution.status`: `proposed → applied | rejected`; `requires_human = 1` принудительно для конфликта.
- `Commitment.status`: добавлен `transferred` — старая запись при передаче задачи (P3-3); новое
  обязательство создаётся в `proposed` и требует approval получателя.
- `Intent.status`: `draft → published → matched | withdrawn | closed`; `forgotten` — скрытая проекция
  (`410 FORGOTTEN`), контент вычищен, факт в аудите (P2-7).
- `ImprovementProposal.status`: `draft → proposed → tested → accepted | rejected → deployed → rolled_back` (P4-1).
