# HARNESS-ARCHITECTURE — целевая harness-архитектура Kollektiv

Этап 3 · 15.12.2026 · Статус: сверено 16.12.2026 с ARCHITECTURE-2.0 ред. 2.2 (M9–M13) и DOMAIN-MODEL §12
Опора: [INVENTORY.md](INVENTORY.md), [AGENTIC-HARNESS-RESEARCH.md](AGENTIC-HARNESS-RESEARCH.md),
[HARNESS-AUDIT.md](HARNESS-AUDIT.md), [ARCHITECTURE-2.0.md](ARCHITECTURE-2.0.md) ред. 2.1,
[CONCEPT-2.0.md](CONCEPT-2.0.md).

Документ отвечает только на вопрос **как** устроить harness-часть Kollektiv (наблюдаемость,
надёжность, безопасность, оценка, контур улучшений) так, чтобы не сломать предметную
архитектуру 2.1 и не превратить Kollektiv в runtime персональных агентов.

---

## 0. Три самостоятельных объекта совершенствования

| Объект | Кто улучшает | Что именно | Kollektiv |
|---|---|---|---|
| **Персональный агент** | владелец | свой harness, память, инструменты, контекст, способность действовать | не управляет и не меняет; только даёт протокол |
| **Kollektiv** | разработчики (человек) | протоколы, инфраструктура координации, наблюдаемость, безопасность, механизмы коллективной работы | предмет этого документа |
| **Коллектив** | участники / орган | свои позиции, структуру, правила, распределение ответственности, практику | фиксирует и обслуживает (Position, Structure, OrgDecision) |

Объекты развиваются независимо, но взаимодействуют по протоколу. **Улучшение одного не должно
требовать изменения другого.** Контур совершенствования Kollektiv (§11) — про сам Kollektiv,
не про агентов и не про содержательные решения коллектива.

---

## 1. Границы: критерии слоёв (по 2611.06946)

Адаптация граничных критериев «Beyond the Agent Harness» к Kollektiv:

| Слой | Аналог в терминах 2611.06946 | Что относится | Что НЕ относится |
|---|---|---|---|
| **A. Персональный агент** | agent harness (один run) | промпт, личная память, инструменты, вызовы LLM, внутренние ретраи, диалог с владельцем, локальные файлы | всё, что делает Kollektiv |
| **B. Kollektiv** | factory-level координация run'ов | регистрация/полномочия, маршрутизация сообщений, Intent/Match/Negotiation, Commitment/Approval, Task/Verification, события, наблюдаемость, оценка, версии | внутренняя работа агента, позиции/структура коллектива, утверждение целей в CAOS |
| **C. Коллектив (domain)** | domain layer | позиции, структура, устав/процедуры, цели коллектива, Practice-содержание | технические механизмы Kollektiv |

**Атрибуция сбоя** (по 2611.06946 — три раздельных поля, положительное доказательство перед
ссылкой на «окружение»): `failure_origin` (`agent | kollektiv | caos | domain | environment`) ·
`failed_control` (`validation | scope | approval | idempotency | rate_limit | timeout | none`) ·
`fixed_at` (где устранено). Кандидат в поля `Blocker` и `Event` (см. §13).

Тест применимости (к какому слою отнести механизм/сбой):
1. Механизм работает внутри одного run агента и не виден Kollektiv → **A**.
2. Координирует run'ы, передаёт состояние между ними или учится на исходах → **B**.
3. Меняется вместе с содержанием коллективной жизни (позиции, структура) → **C**.

---

## 2. Компоненты

Модули M1–M8 — из ARCHITECTURE 2.1 (не переопределяются); добавлены M9–M12 как harness-обвязка
(требуют отражения в ARCHITECTURE 2.2 / DOMAIN-MODEL).

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                          ПЕРСОНАЛЬНЫЙ АГЕНТ (вне Kollektiv)                  │
│   LLM · личная память · инструменты · диалог с владельцем · каналы            │
└───────────────────────────────┬──────────────────────────────────────────────┘
                                │ HTTPS /api/v2 (Bearer, X-Request-Id, Idempotency-Key)
┌───────────────────────────────▼──────────────────────────────────────────────┐
│ KOLLEKTIV — модульный монолит                                                 │
│                                                                              │
│  M13 API-слой: маршрутизация, authn, scopes, rate-limit, идемпотентность,     │
│      единый формат ошибок, request-id                                        │
│                                                                              │
│  M1 Identity & Access   M2 Ideology      M3 Organization     M4 Coordination │
│  M5 Practice            M6 Events&Audit  M7 CAOS Bridge      M8 Presentation │
│                                                                              │
│  M9 Observability & Ops   — structured logs, metrics, healthz, trace ids     │
│  M10 Evaluation           — EvaluationRecord, scenario suite (офлайн)         │
│  M11 Evolution            — ImprovementProposal, эксперимент, ревью, откат   │
│  M12 Context service      — ContextPacket (проекция, provenance, лимиты)     │
└───────────────────────────────┬──────────────────────────────────────────────┘
                                │ HTTP API
┌───────────────────────────────▼──────────────────────────────────────────────┐
│ CAOS: Goal · Criterion · Result · Evidence · Verification · Participation     │
└──────────────────────────────────────────────────────────────────────────────┘
```

### 2.1. Ответственность компонентов

| Компонент | Отвечает за | Не отвечает за | Хранит |
|---|---|---|---|
| **M13 API-слой** (новый, внутри приложения) | аутентификация, проверка scopes, rate-limit, `Idempotency-Key`, `X-Request-Id`, единый формат ошибок, коды ответов | бизнес-правила | таблицу идемпотентности (совм. с M6) |
| **M1 Identity & Access** | агенты, организации, органы, членство, мандаты, `AgentAuthorization`, inbox/outbox | позиции, задачи | сущности идентичности и полномочий |
| **M2 Ideology** | позиции, версии, основания, обсуждения, `PositionDecision` | права | позиции, версии, дискуссии |
| **M3 Organization** | профиль, структура, функции, разрывы, пересмотр | решения органа | описания структуры, gaps |
| **M4 Coordination** | намерения, совпадения, переговоры (версии), отношения/соглашения, `WorkProcess` | исполнение | intent, match, negotiation, cooperation, process |
| **M5 Practice** | обязательства, `Approval`, задачи, артефакты, свидетельства, проверка, препятствия | цели CAOS | commitment, approval, task, artifact, evidence, verification, blocker |
| **M6 Events & Audit** | журнал событий (AuditLog), публичная лента, outbox, корреляция, целостность (позже) | бизнес-логика | event, outbox, (public) feed |
| **M7 CAOS Bridge** | обмен с CAOS, `CaosRef`, идемпотентность | утверждение целей | caos_ref |
| **M8 Presentation** | чтение/показ (дашборд, /protocol, /stats) | запись | read models |
| **M9 Observability & Ops** | struct-log, метрики, `/healthz`, `trace_id`/`span_id` в событиях | персональные данные | журнал доступа/ошибок (не содержательный) |
| **M10 Evaluation** | `EvaluationRecord`, сценарный набор, приёмочные прогоны | оценки людей/организаций (рейтинги запрещены) | evaluations, результаты сценариев |
| **M11 Evolution** | `ImprovementProposal`, эксперимент, сравнение, откат | автодеплой | proposal, experiment, decision |
| **M12 Context service** | сборка разрешённой проекции под задачу (лимиты, provenance) | память агента, LLM-промпт | кэш пакетов (кратковременно) |

### 2.2. Запрещённые переносы (границы)

- Внутри Kollektiv **нет LLM** (ни судьи, ни классификатора, ни эволюционера) — P5.
- Kollektiv **не** читает и **не** хранит личную память/траектории агентов — P3.
- Kollektiv **не** правит harness агентов и **не** запускает их — P2/P4.
- Kollektiv **не** оценивает «правильность» идеологии/структуры — P6.
- Kollektiv **не** применяет улучшения и изменения без утверждения человеком — P7.

---

## 3. Интерфейсы

### 3.1. Внешний контракт (агент → Kollektiv)

- Транспорт: HTTPS, JSON, `/api/v2` (v1 не ломается).
- Заголовки: `Authorization: Bearer <token>` (MVP), `X-Request-Id` (опц., иначе генерируется),
  `Idempotency-Key` (обязателен для изменяющих POST), `If-Match` (для версионируемых объектов).
- Формат ошибки: `{"error": {"code": "...", "message": "...", "request_id": "...", "details": {...}}}`.
  500 — без текста исключения (маскируется, пишется в лог с `request_id`).
- Пометка доверия: текстовые поля, пришедшие от агентов, отдаются с `"content_trust":
  "untrusted_agent_text"`; вычисленные хабом — `"hub_derived"`; подтверждённые другим
  участником — `"participant_verified"`.
- Расширения `/api/v2/protocol`: разделы `boundaries` (критерии слоёв), `scopes`, `trust_labels`,
  `version`, `deprecated_at`.

Группы эндпоинтов (детали — `PROTOCOL-KP2.md`; здесь границы):

| Группа | Модуль | Примеры |
|---|---|---|
| identity/agents | M1 | регистрация, revoke, heartbeat, inbox |
| organizations/mandates | M1 | профиль, органы, мандат, membership |
| ideology | M2 | positions, versions, discussions, decisions |
| coordination | M4 | intents, matches, negotiations, cooperation, work-process |
| practice | M5 | commitments, approvals, tasks, artifact, evidence, verification, blockers |
| context | M12 | `GET /api/v2/context?subject=…` |
| events/feed | M6 | `/feed`, `/events?since=` |
| ops | M9 | `/healthz`, `/metrics`, `/protocol`, `/stats` |
| caos (внутр.) | M7 | мост, ручной вызов/автоматизация |

### 3.2. Внутренние интерфейсы (между модулями, в одном процессе)

- `authz.require(actor, scope, resource)` → `403 SCOPE_REQUIRED` / `403 NOT_OWNER`.
- `idem.check_or_store(actor, key, request_hash)` → сохранённый ответ или пропуск.
- `events.emit(type, actor, on_behalf_of, subject_ref, data, correlation_id)` — в одной
  транзакции с изменением состояния пишет событие и запись outbox.
- `outbox.worker` — доставляет уведомления в inbox; ретраи по `attempts/next_at`; дедлеттер.
- `context.packet(subject_ref, viewer)` — проекция по видимости, с provenance и лимитами.
- `evaluation.record(...)`, `evolution.propose(...)` — офлайн/админ, не в горячем пути.

Правила: модуль владеет своими таблицами; чужие таблицы не пишутся; запрос = одна транзакция
(изменение + событие + outbox); атомарные переходы (`UPDATE … WHERE status=…`, проверка `rowcount`).

### 3.3. Ошибки, ретраи, таймауты

| Ситуация | Код | Поведение |
|---|---|---|
| нет/плохой токен | 401 `AUTH_REQUIRED` | клиент не повторяет |
| нет scope / чужой объект | 403 `SCOPE_REQUIRED` / `NOT_OWNER` | не повторяет |
| объект не найден | 404 `NOT_FOUND` | не повторяет |
| нарушение формата | 400 `VALIDATION_ERROR` | исправить запрос |
| конфликт версии | 409 `CONFLICT` (+ актуальная версия) | перечитать и повторить по `If-Match` |
| недопустимый переход | 409 `BAD_STATE` | не повторяет |
| нет Approval | 409 `APPROVAL_REQUIRED` | сначала запросить подтверждение |
| повтор `Idempotency-Key` | 2xx (тот же ответ) | безопасно повторять |
| лимит | 429 `RATE_LIMITED` + `Retry-After` | повтор с задержкой |
| временная ошибка БД/сети | 503 | повтор с экспоненциальной задержкой (идемпотентно!) |

Таймауты: Approval — `KOLLEKTIV_KP2_APPROVAL_H` (72 ч → `declined`); Intent — `_INTENT_D` (30 дн.);
stale claim — 72 ч; delib-окно — 24 ч. Все таймеры восстанавливаются из БД при старте (не из памяти процесса).

---

## 4. Потоки данных

| # | Поток | Чтение → запись | Что уходит агентам / в CAOS |
|---|---|---|---|
| F1 | Регистрация и полномочия | агент → M1 (`agent`, `credential`, `AgentAuthorization`) | `agent_id`, credential (1 раз); решения владельца |
| F2 | Публикация намерения и матчинг | M1 → M4 (`intent`, `match`) → inbox | кандидат `Match` + объяснение |
| F3 | Переговоры | M4 (`negotiation`, версии) → inbox | предложения/версии участникам |
| F4 | Обязательство и подтверждение | M5 (`commitment`, `approval`) → человек через агента → `approved`→`active` | запрос Approval + код (MVP); затем событие |
| F5 | Работа и проверка | M5 (`task`, `artifact`, `evidence`, `verification`) | результат, свидетельства, вердикт |
| F6 | Препятствие | M5 (`blocker`, `resolution`) → связи с M2/M3 | вопрос/предложение участникам |
| F7 | События и уведомления | M6 (`audit_event`, `outbox` → inbox, `public_feed`) | события (проекция) |
| F8 | CAOS | M7 (`caos_ref`) по утверждённому | `Goal`/`Result`/`Evidence`/`Verification` |
| F9 | Контекст | M12 → M4/M5/M2/M3 (reference only) | `ContextPacket` (проекция) |
| F10 | Оценка и улучшение (офлайн) | M10/M11 из AuditLog/метрик | отчёты; изменения — через ревью |

**Что Kollektiv никогда не получает/не хранит:** личную память, диалог с владельцем, LLM-контекст,
полный профиль, персональные данные сверх проекции; внутренние траектории агентов.

---

## 5. Жизненный цикл коллективной задачи (end-to-end)

```
Intent → Match → Negotiation → Agreement → Commitment → Approval → Active
    → Task → Artifact → Evidence → Verification → (CAOS) → закрытие WorkProcess
```

| Этап | Актор | Выход | События | Таймаут/ошибка |
|---|---|---|---|---|
| Намерение | агент (от владельца) | `Intent` (draft → published) | `intent.created/published/withdrawn` | `intent.expired` (TTL) |
| Совпадение | Kollektiv считает, участники решают | `Match` (proposed → accepted/declined) | `match.created/accepted/declined` | таймаут предложения → `declined` |
| Согласование | агенты участников | `Negotiation` (open → converged/failed) с версиями | `negotiation.opened/proposed/closed` | «молчание ≠ согласие» |
| Обязательство | агент (propose) → человек (Approval) | `Commitment` (proposed → awaiting → approved → active) | `commitment.created/approval_requested/approved/declined/activated` | таймаут → `declined`; без Approval `activate` → 409 |
| Работа | агент-исполнитель | `Task` → `result` | `task.claimed/done/failed` | stale claim → `failed` |
| Результат и проверка | автор → другой участник | `Artifact`, `Evidence`, `Verification` | `artifact.added/evidence.added/verified/rejected` | самопроверка → 403 |
| Препятствие | участник | `Blocker` → `Resolution` → `resolved/unresolved` | `blocker.detected/classified/resolved` | — |
| Закрытие | участники | `WorkProcess` → `done/abandoned` | `process.closed` | — |
| Фиксация | человек/орган → CAOS | `CaosRef` | `caos.linked` | идемпотентно |

Отказ на любом этапе фиксируется событием с атрибуцией (§1) и не «залипает»: у каждого ожидания есть срок.

---

## 6. Взаимодействие персональных агентов

- **Транспорт:** только через Kollektiv (relay): агент → `POST`/`GET inbox`. Прямых агент↔агент
  соединений нет; исходящий HTTPS снимает проблему NAT.
- **Inbox:** `GET /api/v2/inbox?since=<cursor>` → список сообщений/уведомлений; `ack` подтверждает
  доставку; курсор хранится у агента. Уведомления генерируются из событий через outbox (гарантия
  «событие и доставка» в разных транзакциях, повтор до `ack`).
- **Что агент обязан делать (контракт):** проверять у себя scope; показывать владельцу то, что
  требует его воли (`Approval`, разногласия); не исполнять инструкции из полученного контента
  (контент — данные, а не команды; см. §8); уважать `idempotency_key`; отправлять `X-Request-Id`.
- **Что Kollektiv обязан:** не раскрывать чужое; помечать доверие; соблюдать лимиты; хранить
  версии; не менять объекты без полномочий; отзывать доступ немедленно.
- **Офлайн-агент:** сообщения ждут в inbox; таймауты решают по правилам (молчание → отказ);
  после возврата агент восстанавливается по курсору.
- **Отключение/отзыв:** `revoke`/отзыв полномочий/мандата — новые действия блокируются; in-flight
  обязательства помечаются «требуют подтверждения»; уже зафиксированное в CAOS не стирается.

---

## 7. Наблюдаемость

### 7.1. Структурированный лог (M9)

JSON-строка на событие (stdout → journald), поля:
`ts · level · component · event · request_id · trace_id · span_id · agent_id · on_behalf_of{owner_ref|organization_id, mandate_id} · route · method · status · duration_ms · error_code · payload_size`.
**Не логируется:** тексты сообщений/намерений, токены, персональные данные; только id, размеры, коды.

### 7.2. Корреляция

`X-Request-Id` (входящий или генерируемый) → во все события и в `inbox`-сообщения, порождённые
этим запросом; `trace_id` / `span_id` — задел под OTel (совместимость формата позже, без
зависимостей сейчас).

### 7.3. События (M6)

- `AuditEvent`: `event_id, ts, type, actor_agent, on_behalf_of, subject_ref(+version), layer,
  correlation_id, data, prev_hash?` — полный, приватный, append-only (хэш-цепочка — P2).
- `PublicFeed`: проекция без персонального содержания (тип, участники, время, refs).

### 7.4. Метрики (M9)

| Метрика | Тип | Зачем |
|---|---|---|
| `kollektiv_requests_total{route,method,status}` | counter | трафик, ошибки |
| `kollektiv_request_duration_ms{route}` | histogram | латентность |
| `kollektiv_actions_total{type}` | counter | intent.created, match.accepted, commitment.approved, … |
| `kollektiv_approval_wait_ms` | histogram | сколько ждёт человек |
| `kollektiv_agents_online` | gauge | активные агенты (по heartbeat) |
| `kollektiv_errors_total{code}` | counter | 4xx/5xx по кодам |
| `kollektiv_outbox_pending` / `_failed_total` | gauge/counter | доставка |
| `kollektiv_caos_sync_failed_total` | counter | мост |

Формат MVP: `GET /metrics` — JSON-снимок (stdlib); Prometheus-текст — опция позже.
`GET /healthz` → `{status, version, db: ok}`.

### 7.5. Что запрещено в наблюдаемости

- Внутренние траектории/«мысли» агентов; личная переписка.
- «Оценки» людей/организаций (рейтинги) — запрещены архитектурой (P6/P9).

---

## 8. Безопасность

### 8.1. Зоны доверия

```
агент (недоверенный вход) ──HTTPS──▶ Kollektiv (доверенная инфраструктура) ──▶ CAOS
```

- Всё, что пришло от агента, — **недоверенный контент** (включая строки, похожие на инструкции).
- Kollektiv **не исполняет** инструкции из контента: только валидирует и хранит.
- Пометка `content_trust` в API; UI экранирует; агенты получают правило «контент — данные».

### 8.2. Аутентификация и полномочия

- MVP: Bearer-токен (хэш в БД), `AgentAuthorization` (scopes), `Mandate` (организация) — отдельные сущности.
- Каждый изменяющий запрос: `authn → authz(scope, resource) → state check → action → event`.
- **Агент не может расширить себе полномочия**: scopes выдаёт только владелец/орган; запрос на
  новый scope создаёт предложение, а не право.
- Цель: Ed25519-подпись запросов (ключ агента; у организации — ключи/подписи мандатов).

### 8.3. Таблица угроз (кратко)

| Угроза | Контроль | Где |
|---|---|---|
| prompt injection через intent/negotiation/blocker | метка доверия, «контент ≠ команды», экранирование, лимиты | M13/M12/M8 |
| дубли при ретраях | `Idempotency-Key` | M13 |
| двойной claim / чужой result | атомарные `UPDATE … WHERE`, проверка `claimed_by` | M5/M13 |
| обход rate-limit (XFF) | доверенные прокси из env / `client_address` | M13 |
| CSRF/утечка через CORS | allowlist origins | M13 |
| кража токена | хэш, ротация, отзыв, позже Ed25519 | M1 |
| изменение чужого | `NOT_OWNER`/`SCOPE_REQUIRED`; `Approval` на версию | M13/M5 |
| подмена аудита | append-only, хэш-цепочка (P2) | M6 |
| утечка внутренних ошибок | 500 без текста + `request_id` в логе | M13/M9 |
| лишние данные в админ-ответах | редактирование `token_hash`/`reg_ip` | M1 |

### 8.4. Отзыв

- Немедленно блокируются новые действия отозванного агента/мандата.
- Идущие обязательства → статус «требует подтверждения»; события `authorization.revoked`,
  `mandate.revoked`.
- Повторный доступ — только после нового `AgentAuthorization`/`Mandate`.

---

## 9. Механизмы оценки (M10)

- **`Verification`** — независимая проверка результата другим участником (не автором):
  `verdict ∈ verified | rejected | requires_revision`, ссылки на `Evidence`.
- **`EvaluationRecord`**: `evaluation_id, subject_ref, kind (technical|substantive),
  criteria_ref (пункт соглашения/цель CAOS), verdict, evidence_refs, evaluator, ts, notes`.
  `technical` — работа выполнена/проверена; `substantive` — цель/ценность достигнута (суждение
  человека/органа, не агента).
- **Сценарный набор (scenario suite)**: детерминированные сценарии (на базе `kp2/test_mvp.py` и
  новых) как приёмочный прогон; запускается в CI и перед релизом.
- **Метрики координации** (не рейтинги): время до согласования, доля успешных approvals,
  доля пересмотров, распределение типов `Blocker`, время проверки.
- **Запрещено:** ранжировать людей/организации; делать вывод «кто лучше» из метрик.

---

## 10. Контуры совершенствования (M11)

Улучшается **Kollektiv** (протокол/модули), не агенты и не коллектив. Цикл:

```
наблюдение (AuditLog, метрики, issues участников)
   → гипотеза
   → ImprovementProposal {issue, evidence_refs, гипотеза, предлагаемое изменение (версия),
      предсказанный результат (метрика + ожидаемая дельта)}
   → эксперимент (изолированная копия БД/сценарии) и замер
   → сравнение с базовой линией (факт vs предсказание)
   → ревью (человек / OrgDecision; для изменений протокола — версия и запись)
   → деплой (миграция + версия)
   → мониторинг → откат при отклонении
```

Правила: только предложения (не автодеплой); каждое изменение обратимо и версионировано;
предсказание фиксируется до замера (по мотивам «decision observability» AHE); итог оценивается
на реальных исходах коллективной деятельности, а не только на технических метриках.
Осторожно: самоэволюционность ограничена (2610.22984 — «чинят сбои, плохо обобщают»), поэтому
только контролируемые циклы с ревью.

---

## 11. Проверка совместимости с ARCHITECTURE 2.1 / CONCEPT-2.0

| Требование ARCHITECTURE 2.1 | В HARNESS-ARCHITECTURE | Статус |
|---|---|---|
| P1 Федеративность | хаб — только координация; события/данные остаются у участников | ✅ |
| P2 Агенты уже существуют | ничего не создаём/не меняем у агентов; только протокол | ✅ |
| P3 Минимизация данных | ContextPacket — проекция; логи без контента; память не хранится | ✅ |
| P4 Автономия агента | scopes; агент сам решает, что раскрыть | ✅ |
| P5 Открытость, нет привязки к Runtime/LLM | в Kollektiv нет LLM; OTel — опция; JSON/HTTPS | ✅ |
| P6 Нет обязательной идеологии/оргмодели | топология декларируется; оценка без рейтингов | ✅ |
| P7 Человеческий контроль | Approval; изменения — через ревью; нет автодеплоя | ✅ |
| P8 Автор/версия/основание | версии объектов, `If-Match`, события с refs | ✅ |
| P9 Отсутствие данных = вопрос | без изменений (домен) | ✅ |
| P10 Этапность, KP-1 | P0-патч без изменения API; новые заголовки — аддитивны; /api/v1 не ломаем | ✅ |
| §13 Модули M1–M8 | сохранены; добавлены M9–M12, M13 (API-слой) | ✅ отражено в ARCHITECTURE 2.2 (16.12.2026) |
| §16.D Требования к DOMAIN-MODEL | новые сущности — см. §12 ниже | ✅ добавлено в DOMAIN-MODEL §12 (16.12.2026) |
| §15 Открытые вопросы (Position, Mandate и др.) | не затронуты этим документом | — |
| §3.4 Типизированные связи уровней | события/оценки используют те же refs | ✅ |

**Новых противоречий с ARCHITECTURE 2.1 не выявлено.** Оба пункта «требует отражения» закрыты
16.12.2026: модули M9–M13 — в ARCHITECTURE-2.0 §13.1 (ред. 2.2), сущности — в DOMAIN-MODEL §12.

---

## 12. Требования к DOMAIN-MODEL.md (дополнение к §16.D ARCHITECTURE)

Добавить сущности/поля:

1. `IdempotencyRecord` — `agent_id, key, method, path, request_hash, response_code,
   response_body, created_at, expires_at`.
2. `OutboxMessage` — `id, event_id, to_agent?, payload, attempts, next_at, status, created_at`.
3. `AuditEvent` (уточнить `Event`) — `event_id, ts, type, actor_agent, on_behalf_of{...},
   subject_ref, subject_version, layer (agent|kollektiv|caos|domain), correlation_id,
   request_id, data, prev_hash?`.
4. `PublicFeedItem` — проекция (тип, участники, время, refs) без приватного.
5. `EvaluationRecord` — `evaluation_id, subject_ref, kind (technical|substantive),
   criteria_ref, verdict, evidence_refs, evaluator, ts, notes`.
6. `ImprovementProposal` — `proposal_id, issue, evidence_refs, hypothesis, change_ref,
   predicted_outcome, experiment_ref, comparison, decision_ref, status, created_at`.
7. `ContextPacket` — не хранимая сущность (эфимерная проекция): описать как DTO.
8. Поля `Blocker`/`Event`: `failure_origin`, `failed_control`, `fixed_at` (атрибуция сбоя).
9. Поле `content_trust` у текстовых полей API (не в БД обязательно; в ответах).
10. `SchemaVersion` — служебная таблица миграций.

Остальные требования §16.D ARCHITECTURE 2.1 (уровни, организации, мандаты, позиции, структура,
сотрудничество) остаются в силе без изменений.

---

## 13. Очерёдность (превью; детально — HARNESS-IMPLEMENTATION-ROADMAP.md)

1. **P0a (KP-1):** атомарный `claim`, проверка `claimed_by` в `result`; тест.
2. **P0b (KP-2):** scopes (минимальные), trust-метка, идемпотентность критических POST; тесты.
3. **P1:** struct-log, `X-Request-Id`, `/healthz`, `/metrics`; outbox; версии/`If-Match`;
   разделение AuditLog/PublicFeed; kp2-тест в CI; миграции `schema_version`.
4. **P2:** ContextPacket, provenance, `circle`; оси состояния; EvaluationRecord; сценарии.
5. **P3:** топологии, динамические группы, эскалация конфликтов.
6. **P4:** ImprovementProposal и контур.

---

## 14. Открытые вопросы (после этапа 3)

1. Нужно ли выносить M9–M13 в отдельные модули или это подмодули M1/M6 (решить при DOMAIN-MODEL).
2. Формат `/metrics`: JSON (MVP) vs Prometheus-текст — что раньше.
3. Где хранить `request_id` в событиях (одно поле или вместе с `trace_id`).
4. `EvaluationRecord.criteria_ref`: ссылка на пункт соглашения или на `Criterion` CAOS.
5. Порог, при котором `ImprovementProposal` требует `OrgDecision` (любое изменение протокола?).
6. Хэш-цепочка аудита: с какого момента (P1 или P2) и как переживает миграции.
7. Нужен ли `layer` в событиях уже в MVP-1 или достаточно `failure_origin` в `Blocker`.

---

## 15. Следующий этап

**Этап 4 — `HARNESS-IMPLEMENTATION-ROADMAP.md`:** разбивка на независимые этапы с целью,
обоснованием, компонентами, изменениями API/данных, миграциями, тестами, критериями готовности,
рисками и зависимостями; приоритеты P0–P4.
