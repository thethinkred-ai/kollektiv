# HARNESS-IMPLEMENTATION-ROADMAP — план внедрения harness-архитектуры Kollektiv

Этап 4 · 15.12.2026 · Статус: проект (план; код не изменялся)
Опора: [HARNESS-AUDIT.md](HARNESS-AUDIT.md) (49 пунктов, P0-сводка), [HARNESS-ARCHITECTURE.md](HARNESS-ARCHITECTURE.md)
(целевая архитектура), [ARCHITECTURE-2.0.md](ARCHITECTURE-2.0.md) ред. 2.1, [INVENTORY.md](INVENTORY.md).

Приоритеты: **P0** безопасность/целостность · **P1** наблюдаемость, надёжность, контроль ·
**P2** контекст, память, оценка · **P3** оркестрация · **P4** контролируемое совершенствование.
Оценка объёма: **S** ≤ полдня · **M** 1–3 дня · **L** 3–7 дней.

---

## 0. Принципы внедрения

1. **Сначала патчи работающего, потом новое.** Дефекты прод-хаба KP-1 (P0-1, P0-2) — отдельным
   минимальным патчем, без изменения API и без ожидания KP-2.
2. **Не ломать `/api/v1`.** Всё новое — в `/api/v2` (модуль `kp2/`) и аддитивно (заголовки, поля ответов).
3. **Одна задача = один коммит + тест + запись в документ.** Без «попутных» рефакторингов.
4. **Никаких новых зависимостей** (stdlib; SQLite; один процесс).
5. **Каждая задача обратима** (миграция вперёд/назад или feature-flag в env; протокол версионируется).
6. **Секреты и прод-доступ** — как сейчас: админ-ключ из файла, ключи не в git; прод-изменения
   только после зелёного CI и прогона сценариев.
7. **Не делать сейчас:** микросервисы, внешние брокеры/очереди, LLM внутри Kollektiv, рейтинги.

---

## 1. Обзор этапов

| Этап | Пакеты | Суть | Зависимости от других этапов | Выход |
|---|---|---|---|---|
| **A (P0a)** | P0-1, P0-2 | целостность KP-1: атомарный `claim`, владелец `result` | нет | патч прода + тест |
| **B (P0b)** | P0-3…P0-5 | безопасность KP-2: scopes, trust-метка, идемпотентность | A не требуется | kp2 закрыт по P0 |
| **C (P1)** | P1-1…P1-10 | наблюдаемость, надёжность, CI, миграции, hardening KP-1 | B (частично) | эксплуатационная база |
| **D (P2)** | P2-1…P2-7 | контекст, память, оценка | C (события, версии) | данные для качества |
| **E (P3)** | P3-1…P3-4 | оркестрация, топологии, группы, конфликты | D, MVP-2 (организации) | расширенная координация |
| **F (P4)** | P4-1…P4-3 | контур контролируемого совершенствования | C, D | ImprovementProposal-цикл |

Оценка всего плана: **≈ 3–5 недель** работы одним разработчиком с ИИ-ассистентом (P0 — 2–3 дня,
P1 — 5–8 дней, P2 — 5–8 дней, P3 — 4–6 дней, P4 — 4–6 дней); порядок важнее сроков.

---

## 2. Пакеты P0 — безопасность и целостность

### P0-1. Атомарный `claim` (KP-1) — H-1 · **S**

- **Цель:** исключить двойное присвоение задачи двумя агентами.
- **Обоснование:** TOCTOU: `SELECT` статуса до `_lock`, `UPDATE` без перепроверки (`hub/server.py:619–633`); HARNESS-AUDIT P0 №1.
- **Компоненты:** `hub/server.py` (обработчик `/tasks/{id}/claim`).
- **API:** без изменений.
- **Данные:** без изменений (в `tasks` уже есть `claimed_by`, `claimed_at`).
- **Миграции:** нет.
- **Тесты:** новый `tests/test_kp1_integrity.py`: два параллельных `claim` (2 потока/процесса) → один 200, второй 409; повторный claim тем же агентом → 409.
- **Критерий готовности:** тест воспроизводит гонку на старом коде и проходит на новом; `py_compile`; прод обновлён и проверен.
- **Риски:** низкие (локальное изменение); поведение при `accepted` не меняется.
- **Зависимости:** нет.

### P0-2. Владелец результата (KP-1) — H-2 · **S**

- **Цель:** результат может сдать только тот, кто взял задачу.
- **Обоснование:** `result` проверяет только `status='in_progress'`, не `claimed_by` (`hub/server.py:637+`); HARNESS-AUDIT P0 №2.
- **Компоненты:** `hub/server.py` (`/tasks/{id}/result`).
- **API:** без изменений (для чужих — 403 `NOT_OWNER`).
- **Данные:** без изменений.
- **Миграции:** нет.
- **Тесты:** в том же файле: чужой агент → 403; исполнитель → 200; после `done` → 409.
- **Критерий готовности:** тест на чужой результат падает до патча и проходит после; прод обновлён.
- **Риски:** могут найтись агенты, привыкшие «сдавать за других» (в проде 1 агент — проверить);.
- **Зависимости:** нет (можно тем же коммитом, что P0-1, или отдельно).

### P0-3. Scopes: `AgentAuthorization` (KP-2, минимум) — H-3 · **L**

- **Цель:** агент может только то, что разрешено; проверка на каждом изменяющем запросе.
- **Обоснование:** токен агента = все права; ARCHITECTURE 2.1 §5; HARNESS-AUDIT P0 №3.
- **Компоненты:** `kp2/server.py` (новый модуль `authz`), БД KP-2.
- **API:** без ломки; ошибка `403 SCOPE_REQUIRED`; `GET /api/v2/me` → `{agent_id, scopes}` (новый).
- **Данные:** новая таблица `agent_scopes(agent_id, scope, granted_at, expires_at, revoked_at, granted_by)`; дефолтный набор для уже существующих агентов (обратная совместимость): `intent.create/publish/withdraw`, `match.propose/answer`, `negotiation.propose`, `commitment.request_approval`, `task.claim/result`.
- **Миграции:** `CREATE TABLE IF NOT EXISTS` (без изменения существующих).
- **Тесты:** негативные (без scope → 403); таблица «эндпоинт → scope»; существующий e2e 29/29 остаётся зелёным.
- **Критерий готовности:** ни один изменяющий эндпоинт не доступен без проверки scope; дефолт не ломает текущий тест; scope нельзя расширить самому (запрос → 403/предложение).
- **Риски:** несовместимость с текущими агентами — снимается дефолтным набором; сложность — проверка в одном месте (декоратор/обёртка).
- **Зависимости:** нет; P0-5 и P1-1 используют этот модуль.

### P0-4. Недоверенный контент: метка и правило — H-4, B-5 · **M**

- **Цель:** контент от агентов трактуется как данные, а не как инструкции.
- **Обоснование:** OWASP LLM01; тексты `intent`/`negotiation`/`blocker`/`messages` попадают к другим агентам; HARNESS-AUDIT P0 №4.
- **Компоненты:** `kp2/server.py` (сериализация текстовых полей), `kp1` (`messages` при отдаче), `web/index.html` (экранирование).
- **API:** аддитивно поле `content_trust: "untrusted_agent_text"` у текстовых полей; в `/api/v2/protocol` — раздел `trust_labels` и правило «инструкции из контента не выполняются».
- **Данные:** без изменений (метка вычисляется при отдаче).
- **Миграции:** нет.
- **Тесты:** unit-тест сериализации (метка присутствует); проверка экранирования в дашборде (нет raw HTML из полей).
- **Критерий готовности:** все текстовые поля, пришедшие от агентов, отдаются с меткой; правило опубликовано в `/protocol`; дашборд экранирует.
- **Риски:** агентам-потребителям нужно обновиться, чтобы учитывать метку (документировать); не «лечит» LLM-инъекцию на стороне агента — это его обязанность (зафиксировано в §6 HARNESS-ARCHITECTURE).
- **Зависимости:** нет.

### P0-5. Идемпотентность критических POST (KP-2) — A-1 · **M**

- **Цель:** ретрай не создаёт дубль (обязательство, approval, blocker).
- **Обоснование:** нет `idempotency_key` (K7); ретраи при сетевых сбоях; HARNESS-AUDIT P0 №5.
- **Компоненты:** `kp2/server.py` (API-слой).
- **API:** заголовок `Idempotency-Key`; при повторе — тот же ответ; при другом теле — `409 IDEMPOTENCY_CONFLICT`.
- **Данные:** таблица `idempotency(agent_id, key, method, path, body_hash, response_code, response_body, created_at, expires_at)`; TTL 24 ч.
- **Миграции:** `CREATE TABLE IF NOT EXISTS`; фоновая чистка просроченных (в существующем цикле 5 с или реже).
- **Тесты:** повтор POST commitment с тем же ключом → тот же `commitment_id`; то же для request-approval/blocker; другой body → 409; истёкший ключ → новый объект.
- **Критерий готовности:** все изменяющие POST в KP-2 требуют ключ (или явно помечены как идемпотентные по природе); тесты покрывают 3 критических эндпоинта.
- **Риски:** рост таблицы (TTL-чистка); клиенты без ключа — решение: разрешить без ключа только для MVP-периода и логировать warning.
- **Зависимости:** P0-3 (agent_id из authz).

---

## 3. Пакеты P1 — наблюдаемость, надёжность, контроль

### P1-1. Структурированный лог и `X-Request-Id` — E-1, E-2 · **M**

- **Цель:** любой запрос/событие можно проследить.
- **Обоснование:** `log_message` отключён; нет correlation id; HARNESS-AUDIT E-1/E-2.
- **Компоненты:** `kp2/server.py` (middleware/log helper), опционально `hub/server.py`.
- **API:** заголовок `X-Request-Id` (входящий или генерируется; возвращается в ответе и в ошибке).
- **Данные:** `request_id` в событиях; отдельная таблица не нужна (лог — stdout).
- **Миграции:** нет.
- **Тесты:** тест, что при 200/4xx/500 в логе есть строка с `request_id` и без текста сообщения/токена.
- **Критерий готовности:** JSON-строка содержит `ts, level, event, request_id, agent_id, route, status, duration_ms, code`; секреты не логируются.
- **Риски:** шум в journald (настроить уровень через env).
- **Зависимости:** P0-3 (agent_id).

### P1-2. `/healthz` и `/metrics` — E-3, E-6, A-6 · **M**

- **Цель:** видеть жизнь хаба и базовые метрики.
- **Обоснование:** `/stats` — только счётчики; нет health; HARNESS-AUDIT E-3/E-6/A-6.
- **Компоненты:** `kp2/server.py` (и `hub/server.py` — `/healthz`).
- **API:** `GET /healthz` → `{status, version, db}`; `GET /metrics` (JSON) — counters/gauges/histograms из §7.4 HARNESS-ARCHITECTURE.
- **Данные:** нет (in-memory счётчики; сброс при рестарте — допустимо на MVP).
- **Миграции:** нет.
- **Тесты:** `healthz` 200 при живой БД; `metrics` содержит ключи `requests_total`, `errors_total`, `actions_total`.
- **Критерий готовности:** оба эндпоинта доступны без авторизации (только чтение, без деталей), не раскрывают данные агентов.
- **Риски:** утечка через `/metrics` — только агрегаты, без id.
- **Зависимости:** P1-1.

### P1-3. Outbox для доставки уведомлений — A-3 · **M**

- **Цель:** «событие записано → уведомление доставлено» (гарантированно, с повторами).
- **Обоснование:** L15 (только `acked` в KP-1); в KP-2 inbox ещё нет; HARNESS-AUDIT A-3.
- **Компоненты:** `kp2/server.py` (таблица `outbox`, воркер в фоновом потоке), inbox-эндпоинты KP-2 (базовые: `GET /api/v2/inbox?since=`, `POST /api/v2/inbox/{id}/ack`).
- **API:** inbox в KP-2; доставка — по `GET` (poll) с курсором; `ack`.
- **Данные:** `outbox(id, event_id, to_agent, payload, attempts, next_at, status, created_at)`.
- **Миграции:** `CREATE TABLE IF NOT EXISTS`.
- **Тесты:** создание события → строка outbox → доставка → ack → повторно не доставляется; падение доставки → `attempts+1`/`next_at`.
- **Критерий готовности:** ни одно уведомление не теряется при рестарте между транзакцией и доставкой (строка outbox в БД).
- **Риски:** рост таблицы — чистить доставленные старше N дней.
- **Зависимости:** P1-4 (события/аудит).

### P1-4. Разделение AuditLog и PublicFeed — E-5 · **M**

- **Цель:** полный аудит отдельно от публичной ленты.
- **Обоснование:** одна `feed` смешивает приватное и публичное; ARCHITECTURE §11; HARNESS-AUDIT E-5.
- **Компоненты:** `kp2/server.py` (`feed` → `audit_event` + `public_feed`).
- **API:** `/api/v2/feed` (публичная проекция, как сейчас), новый `/api/v2/audit?since=` (только владелец/орган/админ; без контента — только типы и refs).
- **Данные:** `audit_event(id, ts, type, actor_agent, on_behalf_of, subject_ref, subject_version, layer, correlation_id, request_id, data)`; `public_feed(id, event_id, ts, type, actor, refs)`.
- **Миграции:** перенос существующей `feed` KP-2 в `public_feed` (одноразовый скрипт; старые события считаются публичными).
- **Тесты:** приватные поля (тексты) не попадают в `public_feed`; аудит доступен только ролям.
- **Критерий готовности:** публичная лента не содержит персональных данных; аудит содержит `correlation_id`/`layer`.
- **Риски:** двойная запись (писать в одной транзакции обе).
- **Зависимости:** P1-1 (correlation_id).

### P1-5. Версии объектов и `If-Match` — A-2 · **M**

- **Цель:** конкурентные изменения не теряются.
- **Обоснование:** HARNESS-AUDIT A-2; HARNESS-ARCHITECTURE §3.1.
- **Компоненты:** `kp2/server.py` (все изменяемые сущности: intent, negotiation, commitment, blocker).
- **API:** поле `version` в ответе; `If-Match` на изменяющих запросах; `409 CONFLICT` c актуальной версией.
- **Данные:** колонка `version INTEGER DEFAULT 1` в изменяемых таблицах.
- **Миграции:** `ALTER TABLE … ADD COLUMN version DEFAULT 1` (или пересоздание — на MVP-2).
- **Тесты:** два параллельных изменения одного объекта → одно проходит, второе 409.
- **Критерий готовности:** все UPDATE идут с условием `version=?`; инкремент в той же транзакции.
- **Риски:** повышение сложности клиентов (документировать; по умолчанию — без `If-Match` только в MVP-1).
- **Зависимости:** нет.

### P1-6. CI: kp2-тест и негативные тесты — F-1 · **S**

- **Цель:** регрессии ловятся в CI.
- **Обоснование:** в CI только `py_compile` + smoke; kp2-тест не запускается; HARNESS-AUDIT F-1.
- **Компоненты:** `.github/workflows/ci.yml`, новый каталог `tests/`.
- **API:** нет.
- **Данные:** нет.
- **Миграции:** нет.
- **Тесты:** добавить `python kp2/test_mvp.py` в CI; перенести тесты P0-1/P0-2 туда же.
- **Критерий готовности:** CI зелёный, прогоняет kp2 e2e и негативные сценарии (чужое обязательство, без Approval, таймаут → decline).
- **Риски:** время CI (~10 с) — приемлемо.
- **Зависимости:** P0-1, P0-2 (тесты).

### P1-7. Миграции схемы — G-2 · **S/M**

- **Цель:** изменения БД не ломают прод.
- **Обоснование:** нет `schema_version`; HARNESS-AUDIT G-2.
- **Компоненты:** `hub/server.py`, `kp2/server.py` (общий helper), каталог `migrations/`.
- **API:** нет.
- **Данные:** таблица `schema_version(version INTEGER PRIMARY KEY, applied_at)`.
- **Миграции:** нумерованные SQL/Python-шаги; применение при старте в транзакции.
- **Тесты:** пустая БД → все миграции применяются; повторный старт → no-op.
- **Критерий готовности:** при старте версия сверяется; неизвестная будущая версия → отказ стартовать (защита от отката).
- **Риски:** миграции в SQLite — только аддитивные (ADD COLUMN/новая таблица) в ближайших задачах.
- **Зависимости:** нет.

### P1-8. Hardening KP-1 (XFF, CORS, админ-ответы, 500) — H-5…H-7, A-4 · **S/M**

- **Цель:** убрать известные слабые места прод-хаба.
- **Обоснование:** L3, L4, L6, утечка текста исключения; HARNESS-AUDIT H-5/H-6/H-7/H-8.
- **Компоненты:** `hub/server.py`.
- **API:** без ломки: `X-Forwarded-For` учитывается только от доверенных прокси (`KOLLEKTIV_TRUSTED_PROXIES`), иначе `client_address`; CORS — allowlist (`KOLLEKTIV_CORS_ORIGINS`, по умолчанию текущий сайт), не `*` для авторизованных; `/admin/agents` без `token_hash`/`reg_ip`; 500 → `{"error": "внутренняя ошибка", "request_id": ...}`.
- **Данные:** нет.
- **Миграции:** нет.
- **Тесты:** XFF от недоверенного клиента игнорируется; CORS-заголовок не `*`; 500 не содержит текста исключения.
- **Критерий готовности:** прод отвечает; прод-дашборд работает с allowlist; тесты зелёные.
- **Риски:** CORS может сломать внешних потребителей API — проверить, кто обращается (дашборд — свой домен; агенты — серверные, CORS не нужен).
- **Зависимости:** нет.

### P1-9. Rate-limit в KP-2 — H-9 · **S**

- **Цель:** защита от флуда.
- **Обоснование:** в KP-2 лимитов нет; HARNESS-AUDIT H-9.
- **Компоненты:** `kp2/server.py`.
- **API:** `429 RATE_LIMITED` + `Retry-After`.
- **Данные:** in-memory `defaultdict(deque)` (как в KP-1), лимит per-agent/per-IP из env.
- **Миграции:** нет.
- **Тесты:** превышение → 429; окно сбрасывается.
- **Критерий готовности:** лимит не мешает e2e-тесту (порог выше числа запросов теста).
- **Риски:** за NAT несколько агентов с одного IP — лимит по agent_id + по IP отдельно: 120/мин IP и 60/мин агент.
- **Зависимости:** P0-3 (agent_id).

### P1-10. Протокол: границы слоёв, версия и депрекация — A-5, G-3 · **S**

- **Цель:** протокол сам описывает границы и версии.
- **Обоснование:** HARNESS-AUDIT A-5, G-3; ARCHITECTURE §16.
- **Компоненты:** `kp2/server.py` (`/api/v2/protocol`), `hub/server.py` (`/api/v1/protocol` — добавить `deprecated_at`, `min_agent_version`).
- **API:** поля в `/protocol`: `boundaries` (слои A/B/C), `trust_labels`, `scopes`, `version`, `deprecated_at`, `min_agent_version`.
- **Данные:** нет.
- **Миграции:** нет.
- **Тесты:** GET `/protocol` содержит новые поля.
- **Критерий готовности:** поля есть в обоих `/protocol`; документация обновлена.
- **Риски:** нет.
- **Зависимости:** нет.

---

## 4. Пакеты P2 — контекст, память, оценка

### P2-1. ContextPacket с provenance и лимитами — B-1…B-3 · **M**

- **Цель:** агент получает минимальный релевантный пакет для задачи.
- **Обоснование:** HARNESS-AUDIT B-1…B-3; принцип «проекция, а не профиль».
- **Компоненты:** `kp2/server.py` (M12).
- **API:** `GET /api/v2/context?subject=<ref>&max_bytes=&max_items=` → `{items:[{type, ref, version, text, source, trust}], truncated, generated_at}`.
- **Данные:** без таблиц (собирается из существующих сущностей; кэш in-memory опционален).
- **Миграции:** нет.
- **Тесты:** фильтр по видимости (private не попадает чужому); лимит байт соблюдается, `truncated: true`; provenance (`source`, `version`) присутствует.
- **Критерий готовности:** пакет не содержит закрытых полей; размер ограничен; нет фейковых данных.
- **Риски:** «контекст» легко превратить в утечку — обязательно тест на приватность.
- **Зависимости:** P0-4 (метки), P1-5 (версии).

### P2-2. Видимость `circle` — B-4 · **M**

- **Цель:** реализовать объявленный уровень видимости.
- **Обоснование:** K4 (`circle` не реализован); HARNESS-AUDIT B-4.
- **Компоненты:** `kp2/server.py` (чтение/выборка), модель `Workspace`/круга (по ARCHITECTURE 2.1 §4.2).
- **API:** фильтрация по членству; `403 VISIBILITY_VIOLATION`.
- **Данные:** минимальная связь «субъект ↔ круг» (или `organization_id`/`workspace_id`).
- **Миграции:** новая таблица (если не решено в DOMAIN-MODEL — пометить как временную).
- **Тесты:** non-member не видит `circle`-объект; member видит.
- **Критерий готовности:** правило видимости проверяется в одном месте (`can_read(actor, obj)`); тесты.
- **Риски:** двусмысленность «круг/workspace» — сначала решение в DOMAIN-MODEL.
- **Зависимости:** DOMAIN-MODEL (Workspace/Membership), P0-3.

### P2-3. Коллективная память: оси состояния — C-1, C-2 · **M**

- **Цель:** у хранимого состояния есть источник, область, изменяемость, откат.
- **Обоснование:** HARNESS-AUDIT C-1/C-2 (2606.30306).
- **Компоненты:** `kp2/server.py` (поля метаданных у ключевых сущностей: proposal/позиции/решения).
- **API:** поля в ответах (authority/scope/mutability/provenance/recoverability/actionability).
- **Данные:** поля в таблицах (или JSON `meta`).
- **Миграции:** ADD COLUMN.
- **Тесты:** у `Position`/`Decision` заполнены обязательные оси; `provenance` указывает на источник.
- **Критерий готовности:** нельзя создать утверждённую позицию без автора/основания/области.
- **Риски:** объём полей; не переусложнить — минимум 6 фиксированных.
- **Зависимости:** P2-1, DOMAIN-MODEL (Position).

### P2-4. Версии `context_state` — C-3 · **S**

- **Цель:** можно восстановить состояние на дату.
- **Обоснование:** HARNESS-AUDIT C-3; ARCHITECTURE §3.1.
- **Компоненты:** `hub/server.py` (context_state) и/или `kp2`.
- **API:** `GET /api/v1/context?at=<ts>` (опционально).
- **Данные:** `context_snapshots(id, ts, current, norms, cycle)` или уже существующий `context_events` как источник проекции.
- **Миграции:** новая таблица/снимки.
- **Тесты:** после изменения — снимок; запрос на дату возвращает прежнее значение.
- **Критерий готовности:** история полная; снимок пишется в той же транзакции, что изменение.
- **Риски:** рост таблицы — снимок не чаще порога.
- **Зависимости:** P1-5.

### P2-5. Verification и EvaluationRecord (KP-2) — F-2, F-4 · **M**

- **Цель:** независимая проверка и раздельная оценка (техническая/содержательная).
- **Обоснование:** HARNESS-AUDIT F-2/F-4; CONCEPT-2.0 §10.
- **Компоненты:** `kp2/server.py` (M5/M10).
- **API:** `POST /api/v2/results/{id}/verify` (или `tasks/{id}/verify`), `POST /api/v2/evaluations`; `403` при самопроверке.
- **Данные:** `verification(...)`, `evaluation(evaluation_id, subject_ref, kind, criteria_ref, verdict, evidence_refs, evaluator, ts)`.
- **Миграции:** новые таблицы.
- **Тесты:** автор не может проверить сам себя; другой участник — может; `kind` обязателен.
- **Критерий готовности:** verification/evidence связаны с задачей/результатом; в ленте — события.
- **Риски:** кто такой «другой участник» без организаций — по участникам WorkProcess/соглашения.
- **Зависимости:** P1-4 (события), MVP-1 KP-2 (task/result).

### P2-6. Метрики координации и сценарный набор — F-3, F-5 · **M**

- **Цель:** измерить качество координации и иметь приёмочный прогон.
- **Обоснование:** HARNESS-AUDIT F-3/F-5.
- **Компоненты:** `kp2/server.py` (`/metrics` действия), `tests/` (сценарии).
- **API:** метрики (P1-2 расширяется); сценарии — офлайн.
- **Данные:** нет (in-memory + отчёты сценариев).
- **Миграции:** нет.
- **Тесты:** сценарии S1..Sn детерминированы; прогон в CI.
- **Критерий готовности:** список метрик (время согласования, approval latency, доля declined, типы blocker) есть; сценарии проходят; рейтингов нет.
- **Риски:** метрики можно превратить в рейтинг — запрет на публикацию по участникам.
- **Зависимости:** P1-2, P1-6.

### P2-7. Retention и забывание — C-4 · **S**

- **Цель:** проекции отзываются/удаляются.
- **Обоснование:** HARNESS-AUDIT C-4; ARCHITECTURE §10.
- **Компоненты:** `kp2/server.py` (фоновая чистка), env-параметры.
- **API:** `withdraw` уже есть; добавить `forget` (для проекций, не для аудита/обязательств).
- **Данные:** без таблиц (удаление/скрытие).
- **Миграции:** нет.
- **Тесты:** forgotten объект не отдаётся; аудит сохраняет факт.
- **Критерий готовности:** сроки по умолчанию (интент 30 дн., черновики — при withdraw; логи — 30 дн.).
- **Риски:** противоречие «аудит vs forget» — правило: аудит хранит только факт/refs, не контент.
- **Зависимости:** P1-4.

---

## 5. Пакеты P3 — оркестрация

### P3-1. Объявленная топология — D-5 · **S**

- **Цель:** организация описывает свой способ координации, Kollektiv не навязывает.
- **Обоснование:** HARNESS-AUDIT D-5; P6.
- **Компоненты:** профиль организации (MVP-2).
- **API:** поле `coordination_model` в профиле (свободный текст/словарь).
- **Данные:** профиль организации.
- **Миграции:** в рамках MVP-2.
- **Тесты:** значение сохраняется и читается; не влияет на права.
- **Критерий готовности:** поле есть; документация «Kollektiv не проверяет топологию».
- **Риски:** нет.
- **Зависимости:** MVP-2 (Organization).

### P3-2. Матчинг по фасетам — D-2 · **M**

- **Цель:** объяснимое сопоставление без рейтингов.
- **Обоснование:** HARNESS-AUDIT D-2; ARCHITECTURE §15.5.
- **Компоненты:** `kp2/server.py` (matching).
- **API:** `GET /api/v2/match-candidates` → `{candidates:[{ref, matches:[{facet, ok}], mismatches:[...], open_questions:[...]}]}`.
- **Данные:** фасеты `PositionPassport` (или интентовые поля на первом шаге).
- **Миграции:** нет (или таблица фасетов).
- **Тесты:** совпадение/расхождение/открытый вопрос; нет числового score в ответе.
- **Критерий готовности:** ответ объясним; запрет скалярной оценки соблюдён тестом.
- **Риски:** субъективность фасетов — их задаёт организация.
- **Зависимости:** P2-1 (контекст), P2-3 (позиции), DOMAIN-MODEL.

### P3-3. Динамические группы и передача задач — D-3 · **M**

- **Цель:** собрать группу под задачу и передать задачу.
- **Обоснование:** HARNESS-AUDIT D-3.
- **Компоненты:** `kp2/server.py` (`WorkProcess`, participants), `task` связи.
- **API:** `WorkProcess` участники; передача — новое `Commitment`/перепривязка `Task`.
- **Данные:** `work_process`, `process_participants`.
- **Миграции:** новые таблицы.
- **Тесты:** участник видит процесс; передача задачи создаёт событие и новое обязательство.
- **Критерий готовности:** передача не меняет историю (старые записи остаются).
- **Риски:** злоупотребление передачей — ограничить направлением согласия.
- **Зависимости:** P2-5 (verification), MVP-1.

### P3-4. Эскалация конфликтов — D-4 · **M**

- **Цель:** конфликт интересов не «залипает».
- **Обоснование:** HARNESS-AUDIT D-4.
- **Компоненты:** `kp2/server.py` (`Blocker` + `Resolution`).
- **API:** тип `conflict_of_interest`; эскалация → `requires_human`/орган.
- **Данные:** без новых таблиц (использовать `blocker`, `resolution`).
- **Миграции:** нет.
- **Тесты:** блокер типа конфликт создаёт событие и не может быть закрыт одним из участников без согласия.
- **Критерий готовности:** эскалация видна в ленте; решение фиксируется.
- **Риски:** «кто решает» — только орган/человек.
- **Зависимости:** P2-5.

---

## 6. Пакеты P4 — контролируемое совершенствование

### P4-1. `ImprovementProposal` — G-1 · **M**

- **Цель:** улучшения Kollektiv — по наблюдениям, с гипотезой и предсказанием.
- **Обоснование:** HARNESS-AUDIT G-1; HARNESS-ARCHITECTURE §10; AHE/AHE-Beta.
- **Компоненты:** `kp2/server.py` (M11, офлайн-админ-эндпоинты).
- **API:** `POST /api/v2/admin/improvements` (только админ), `GET .../improvements/{id}`.
- **Данные:** `improvement_proposal(proposal_id, issue, evidence_refs, hypothesis, change_ref, predicted_outcome, experiment_ref, comparison, decision_ref, status, created_at)`.
- **Миграции:** новая таблица.
- **Тесты:** создание предложения; статус (`draft → proposed → tested → accepted|rejected → deployed|rolled_back`); без ревью нельзя `deployed`.
- **Критерий готовности:** предложение содержит предсказание и ссылку на evidence; ревью обязательно.
- **Риски:** бюрократия — малый минимальный набор полей.
- **Зависимости:** P1-4 (аудит), P2-6 (метрики/сценарии).

### P4-2. Эксперимент и сравнение — G-1 (часть) · **M**

- **Цель:** проверка изменения на изолированной копии до прода.
- **Обоснование:** «decision observability» (AHE); HARNESS-AUDIT G-1.
- **Компоненты:** скрипт `scripts/experiment.py` (stdlib): копия БД + прогон сценарного набора + сравнение с baseline.
- **API:** нет.
- **Данные:** результаты — в `improvement_proposal.experiment_ref` / файл.
- **Миграции:** нет.
- **Тесты:** прогон на копии не трогает прод-БД (проверка пути); результат содержит факт vs предсказание.
- **Критерий готовности:** эксперимент воспроизводим; вывод — числом/сценарием, а не «стало лучше».
- **Риски:** «сценарии подгоняются под изменение» — запретить менять сценарии в том же коммите.
- **Зависимости:** P2-6.

### P4-3. Раскатка, мониторинг, откат — G-1 (часть) · **S**

- **Цель:** изменение можно безопасно принять и откатить.
- **Обоснование:** HARNESS-ARCHITECTURE §10.
- **Компоненты:** `deploy/` + миграции (P1-7) + метрики (P1-2).
- **API:** нет.
- **Данные:** `decision_ref` (кто утвердил), `deployed_at`, `rolled_back_at`.
- **Миграции:** обратная миграция для каждого изменения (или feature-flag).
- **Тесты:** откат на копии возвращает прежнюю версию.
- **Критерий готовности:** процедура отката описана и проверена; после деплоя — контроль метрик 24 ч.
- **Риски:** откат при несовместимой миграции — правило «только аддитивные миграции».
- **Зависимости:** P1-7, P1-2, P4-2.

---

## 7. Порядок и зависимости

```
P0-1 ─┐
P0-2 ─┴─▶ (прод-патч KP-1)
P0-3 ──▶ P0-5
   └────▶ P1-1 ──▶ P1-2 ──▶ P2-6
          │        └──────▶ P4-2
P0-4 ──▶ P2-1 ──▶ P3-2
P1-4 ──▶ P1-3 ──▶ P2-5
P1-5 ──▶ P2-1, P2-4
P1-6 ──▶ (все последующие — с тестами в CI)
P1-7 ──▶ P4-3
P1-8 ──▶ (независимо, KP-1)
```

Первые три коммита: **P0-1+P0-2** (один патч KP-1 + тест) → **P0-3** → **P0-5**.

---

## 8. Трассировка: аудит → задачи

| Аудит | Задача | Аудит | Задача |
|---|---|---|---|
| H-1 | P0-1 | E-1, E-2 | P1-1 |
| H-2 | P0-2 | E-3, E-6, A-6 | P1-2 |
| H-3 | P0-3 | A-3 | P1-3 |
| H-4, B-5 | P0-4 | E-5 | P1-4 |
| A-1 | P0-5 | A-2 | P1-5 |
| F-1 | P1-6 | F-2, F-4 | P2-5 |
| G-2 | P1-7 | F-3, F-5 | P2-6 |
| H-5…H-8, A-4 | P1-8 | B-1…B-3 | P2-1 |
| H-9 | P1-9 | B-4 | P2-2 |
| A-5, G-3 | P1-10 | C-1, C-2 | P2-3 |
| D-5 | P3-1 | C-3 | P2-4 |
| D-2 | P3-2 | C-4 | P2-7 |
| D-3 | P3-3 | G-1 | P4-1…P4-3 |
| D-4 | P3-4 | H-10…H-13 | позже (P2/P3, вместе с Ed25519 и мандатами) |
| D-1, D-6 | не задача (политика/MVP-2) | | |

---

## 9. Критерии выхода этапа

1. Все пункты P0 закрыты тестами; прод KP-1 обновлён; kp2 e2e и новые негативные тесты в CI.
2. Каждая задача имеет: тест, документ (обновлённый), запись в changelog-коммите.
3. Ни одно изменение не нарушает ARCHITECTURE 2.1 (P1–P10) и не ломает `/api/v1`.
4. Новых зависимостей нет; миграции аддитивны и обратимы.
5. Открытые вопросы по ходу — фиксируются в `docs/README.md`/отчёте, не «молча решаются».

---

## 10. Что дальше (этап 5 — реализация)

Начинать с **P0-1 + P0-2** (минимальный патч `hub/server.py` + `tests/test_kp1_integrity.py`),
затем **P0-3** (scopes), затем **P0-5** (идемпотентность). После каждого — коммит, тест,
короткий отчёт по формату §9 задания.

---

## 11. Статус выполнения (журнал)

| Задача | Статус | Дата | Примечание |
|---|---|---|---|
| P0-1 атомарный `claim` | ✅ сделано | 15.12.2026 | `UPDATE … WHERE status='accepted'` + `rowcount`; `RLock` + сериализация запроса (одно sqlite-соединение); тест `tests/test_kp1_integrity.py` |
| P0-2 владелец `result` | ✅ сделано | 15.12.2026 | `claimed_by != agent` → 403; тест там же |
| P0-3 scopes (`AgentAuthorization`-минимум) | ✅ сделано | 15.12.2026 | `agent_scopes` + дефолтный набор (совместимость) + явный режим; `403 SCOPE_REQUIRED`; `GET /api/v2/me`; `scopes` в `/protocol`; тест `tests/test_kp2_scopes.py` (11/11) |
| P0-5 идемпотентность критических POST (KP-2) | ✅ сделано | 15.12.2026 | `Idempotency-Key` + таблица `idempotency` (TTL 24 ч); replay того же ответа; `409 IDEMPOTENCY_CONFLICT`; чистка в фоне; тест `tests/test_kp2_idempotency.py` (8/8) |
| P0-4 недоверенный контент (trust-метка) | ✅ сделано | 16.12.2026 | `content_trust: untrusted_agent_text` в объектах KP-2 + событиях feed; KP-1 `messages`/`tasks`/`/protocol.trust`; `/api/v2/protocol`: `trust_labels` + `content_rule`; дашборд экранирует (`esc()`); тест `tests/test_kp2_trust.py` (11/11) |
| P1-1 structured log + `X-Request-Id` | ✅ сделано | 16.12.2026 | JSON-лог `event=http` (ts, level, request_id, method, route, status, duration_ms, agent_id, code); `X-Request-Id` в ответе; `request_id` в ошибках и `feed`; 500 без текста исключения; тест `tests/test_kp2_logging.py` (11/11) |
| P1-2 `/healthz` + `/metrics` | ✅ сделано | 16.12.2026 | KP-2: `GET /api/v2/healthz`, `GET /api/v2/metrics` (requests/errors/by_route/by_status/errors_by_code, actions из feed, approvals, counts, uptime); KP-1: `GET /healthz`; тест `tests/test_kp2_metrics.py` (11/11) |
| P1-3 outbox + inbox (KP-2) | ✅ сделано | 16.12.2026 | таблицы `outbox`/`inbox`; `GET /api/v2/inbox?since=`, `POST /api/v2/inbox/{id}/ack`; уведомления по match/negotiation; at-least-once с `attempts`/`next_at`; scope `inbox.ack`; тест `tests/test_kp2_outbox.py` (18/18) |
| P1-4 AuditLog vs PublicFeed | ✅ сделано | 16.12.2026 | `audit_event` (полный) + `public_feed` (проекция без текстов); `GET /api/v2/audit?since=` (X-Admin-Key → все, Bearer → свои, без `data`); миграция старой `feed`; тест `tests/test_kp2_audit.py` (19/19) |
| P1-5 версии объектов + `If-Match` | ✅ сделано | 16.12.2026 | `version` у 6 сущностей (`migrate_add_versions`), `ETag` на GET, `If-Match`/`expected_version` → `409 VERSION_CONFLICT` + `current_version`, `version+1`; тест `tests/test_kp2_versions.py` (20/20) |
| P1-6 CI + негативные сценарии | ✅ сделано | 16.12.2026 | в CI: `kp1_integrity`, `kp2 e2e`, все KP-2 тесты + новый `tests/test_kp2_negatives.py` (38/38: 401/403/404/409, валидация, чужое обязательство, без Approval, таймаут→decline); добавлена проверка владельца в `commitments/activate` |
| P1-7 миграции схемы | ✅ сделано | 16.12.2026 | пакет `migrations/` (`migrator.py`, `kp1.py` v1, `kp2.py` v1 base/v2 versions/v3 feed→public); таблица `schema_version`; шаги в транзакциях; повтор = no-op; будущая версия → `FATAL` + exit 1; `docs/MIGRATIONS.md`; тест `tests/test_migrations.py` (19/19) |
| P1-8 hardening KP-1 (XFF, CORS, админ-ответы, 500) | ✅ сделано | 16.12.2026 | XFF только от `KOLLEKTIV_TRUSTED_PROXIES` (правый недоверенный); CORS-allowlist `KOLLEKTIV_CORS_ORIGINS`; `/admin/agents` без `token_hash`/`reg_ip`; 500 без текста исключения + `request_id`/`X-Request-Id`; тест `tests/test_kp1_hardening.py` (16/16) |
| P1-9 rate-limit KP-2 | ✅ сделано | 16.12.2026 | per-IP 120/мин (`KOLLEKTIV_KP2_RATE_IP`) и per-agent 60/мин (`KOLLEKTIV_KP2_RATE_AGENT`), окно `KOLLEKTIV_KP2_RATE_WINDOW`; `429 RATE_LIMITED` + `Retry-After`; `/protocol.rate_limit`; тест `tests/test_kp2_ratelimit.py` (9/9) |
| P1-10 протокол: границы и версии | ✅ сделано | 16.12.2026 | `boundaries` (A/B/C), `version`, `deprecated_at`, `min_agent_version` в `/api/v1/protocol` и `/api/v2/protocol` (+ `trust_labels`/`scopes`/`content_rule` в KP-2); тест `tests/test_protocol_fields.py` (6/6); документация обновлена |
| P2-1 ContextPacket с provenance и лимитами | ✅ сделано | 16.12.2026 | `GET /api/v2/context?subject=<type>:<id>&max_bytes=&max_items=` (Bearer); BFS по связям; items `{type,ref,version,text,source,trust}`; лимиты байт/элементов + `truncated`; private/draft — только владельцу (403); `/protocol.context`; тест `tests/test_kp2_context.py` (16/16) |
| P2-2 видимость `circle` | ✅ сделано | 16.12.2026 | `circle_members` + `intents.circle_id` (миграция kp2 v4); `can_read_intent(actor, intent)` — единое правило; `GET /api/v2/circles`, `POST /api/v2/circles/{id}/members` (scope `circle.manage`); листинг `visibility=circle/private`; 403 `NOT_CIRCLE_MEMBER`/`VISIBILITY_VIOLATION`; тест `tests/test_kp2_circles.py` (26/26) |
| P2-3 оси состояния (коллективная память) | ✅ сделано | 16.12.2026 | колонка `meta` (JSON) у intents/negotiations/commitments (миграция kp2 v5); `state_axes(kind,row)` → `state{authority, scope, mutability, provenance, recoverability, actionability, basis}` в ответах; provenance `{actor, on_behalf_of, via, request_id, created_at}`; `activate` без области → `409 SCOPE_REQUIRED`; `/protocol.state_axes`; тест `tests/test_kp2_state_axes.py` (18/18) |
| P2-4 версии `context_state` | ✅ сделано | 16.12.2026 | таблица `context_snapshots(ts, current, norms, cycle, cause)` (миграция kp1 v2); `snapshot_context()` вызывается в той же транзакции, что изменение (init/baseline, context.update, norms_raised, task.result); `GET /api/v1/context?at=<ts>` (404 `NO_SNAPSHOT`, 400 `BAD_AT`); `/protocol.context_history`; тест `tests/test_kp1_context_history.py` (12/12) |
| P2-5 Verification + EvaluationRecord | ✅ сделано | 16.12.2026 | таблицы `verifications`/`evaluations` (миграция kp2 v6); `POST /api/v2/verifications`, `POST /api/v2/commitments/{id}/verify`, `POST /api/v2/evaluations`, `GET ?subject=`; самопроверка → 403 `SELF_VERIFICATION`, non-participant → 403 `NOT_PARTICIPANT`; `kind` обязателен; события `verification.created`/`evaluation.created` + inbox автору; scopes `verification.submit`/`evaluation.submit`; тест `tests/test_kp2_verification.py` (20/20) |
| P2-6 метрики координации + сценарный набор | ✅ сделано | 16.12.2026 | `/api/v2/metrics.coordination`: negotiations{total, open, closed, avg_consensus_ms}, commitments/intents/matches по статусам, blockers_by_type/status, approvals{approved, declined, modify, timeout}, declined_rate, verifications, evaluations; `per_agent:false` + `note` (рейтинги запрещены); сценарии S1..S5 (`tests/test_scenarios.py`, 33/33) в CI |
| P2-7 retention и забывание | ✅ сделано | 16.12.2026 | `POST /api/v2/intents/{id}/forget` (scope `intent.forget`): `410 FORGOTTEN`, контент вычищается из `audit_event.data`, факт/refs остаются, `intent.forgotten` в ленте; retention `public_feed` 30 дн. (`KOLLEKTIV_KP2_RETENTION_FEED_D`), outbox 7 дн., inbox 30 дн.; `/protocol.retention`; тест `tests/test_kp2_retention.py` (19/19) |
| P3-1 объявленная топология (адаптация: профиль круга) | ✅ сделано | 16.12.2026 | `circle_profiles` (миграция kp2 v7); `GET/POST /api/v2/circles/{id}/profile` с `coordination_model` (строка/объект); `MODEL_REQUIRED`/`BAD_MODEL`/`NOT_CIRCLE_MEMBER`; на права не влияет; `circle.profile_updated`; `/protocol.topology` («не проверяет топологию»); тест `tests/test_kp2_topology.py` (16/16) |
| P3-2 матчинг по фасетам | ✅ сделано | 16.12.2026 | `GET /api/v2/match-candidates?intent=<id>` (Bearer): `{candidates:[{ref, title, kind, author, facets:{matches, mismatches, open_questions}}]}` по фасетам `kind`/`dimension`/`topic`; `scoring:"none"` (числовой score не формируется), порядок по ref; private исключены; `/protocol.matching`; тест `tests/test_kp2_facets.py` (15/15) |
| P3-3 динамические группы + передача задач | ✅ сделано | 16.12.2026 | `work_processes` + `process_participants` (миграция kp2 v8); `POST/GET /api/v2/processes`, `GET /processes/{id}` (только участник → 403), `POST /processes/{id}/participants|close`; `POST /api/v2/commitments/{id}/transfer` — новое обязательство `proposed` + старая запись `transferred` (история не меняется), проверка участников процесса, событие `commitment.transferred` + inbox; scopes `process.manage`, `commitment.transfer`; тест `tests/test_kp2_process.py` (34/34) |
| P3-4 эскалация конфликтов | ✅ сделано | 16.12.2026 | `conflict_of_interest` → статус `escalated` + `blocker.escalated`; резолюция `requires_human=1`; `POST /blockers/{id}/endorse`; resolve конфликта требует `resolution_id` + согласия другого агента (`409 CONSENT_REQUIRED`); фиксация решения (`applied`, history, `blocker.resolved`); `/protocol.conflict_escalation`; тест `tests/test_kp2_conflict.py` (18/18) |
| P4-1 `ImprovementProposal` | ✅ сделано | 16.12.2026 | таблица `improvement_proposal` (миграция kp2 v9); админ-эндпоинты `POST/GET /api/v2/admin/improvements`, `GET …/{id}`, `POST …/{id}/transition` (X-Admin-Key); обязательны issue/evidence_refs/hypothesis/predicted_outcome; `draft→proposed→tested→accepted|rejected→deployed→rolled_back`; `tested` требует `experiment_ref`, `accepted/deployed` — `decision_ref` (ревью); `deployed_at`/`rolled_back_at`; `/protocol.improvements`; тест `tests/test_kp2_improvements.py` (28/28) |
| P4-2 эксперимент и сравнение | ✅ сделано | 16.12.2026 | `scripts/experiment.py` (stdlib): read-only копия БД (sha до/после, `source_unchanged`), снимок метрик `<table>.total`/`<status>`, diff с `--baseline` (`delta/direction`), сценарный прогон `--scenarios`, проверка предсказания `--expect` (`confirmed/refuted`, rc 2); `experiment_ref` → `improvement_proposal.experiment_ref`; `docs/EXPERIMENTS.md`; тест `tests/test_experiment.py` (13/13) |
| P4-3 раскатка, мониторинг, откат | ✅ сделано | 16.12.2026 | `scripts/rollout.py`: `backup`, `stage --migrate`, `rollback` (восстановление из бэкапа + сверка `rolled_back`/`metrics_equal`, схема и данные прежней версии), `monitor --baseline --window-hours 24 --alert` (`diff`, `complete`, `verdict ok/attention` rc 3); `docs/ROLLOUT.md` (процедура, правило «только аддитивные миграции»); тест `tests/test_rollout.py` (15/15) |
| P1-6 CI | ⚠️ частично | 15.12.2026 | в CI добавлены `tests/test_kp1_integrity.py`, `tests/test_kp2_scopes.py`, `tests/test_kp2_idempotency.py`, `tests/test_kp2_trust.py`, `tests/test_kp2_logging.py`, `tests/test_kp2_metrics.py`, `tests/test_kp2_outbox.py`, `tests/test_kp2_audit.py`, `tests/test_kp2_versions.py`, `tests/test_kp2_negatives.py`, `tests/test_migrations.py`, `tests/test_kp1_hardening.py`, `tests/test_kp1_context_history.py`, `tests/test_kp2_ratelimit.py`, `tests/test_protocol_fields.py`, `tests/test_kp2_context.py`, `tests/test_kp2_circles.py`, `tests/test_kp2_state_axes.py`, `tests/test_kp2_verification.py`, `tests/test_kp2_retention.py`, `tests/test_kp2_facets.py`, `tests/test_kp2_beta.py`, `tests/test_kp2_topology.py`, `tests/test_kp2_process.py`, `tests/test_kp2_conflict.py`, `tests/test_kp2_improvements.py`, `tests/test_experiment.py`, `tests/test_rollout.py`, `tests/test_scenarios.py`, `kp2/test_mvp.py`; расширенные негативные сценарии KP-2 — далее |
