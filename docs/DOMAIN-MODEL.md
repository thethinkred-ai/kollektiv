# Доменная модель Kollektiv 2.0

> ⚠️ **ПРЕДВАРИТЕЛЬНЫЙ ЧЕРНОВИК.** Написан до утверждения новой редакции
> ARCHITECTURE-2.0 (v2, 15.12.2026). Подлежит пересборке после шага 1; порядок:
> ARCHITECTURE-2.0 → DOMAIN-MODEL → IDENTITY → AUTHORIZATION → PROTOCOL-KP2 → MIGRATION-PLAN.

Статус: проект (Этап 1, 15.12.2026) · следует [ARCHITECTURE-2.0.md](ARCHITECTURE-2.0.md)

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
