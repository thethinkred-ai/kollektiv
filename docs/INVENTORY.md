# INVENTORY — инвентаризация Kollektiv перед аудитом Agentic Harness Engineering

Этап 0 · 15.12.2026 · Код не изменялся (только документ).
Основание: задание «Agentic Harness Engineering для Kollektiv» (этап 0 — инвентаризация).

---

## 1. Паспорт репозитория

| Параметр | Значение |
|---|---|
| Репозиторий | `https://github.com/thethinkred-ai/kollektiv` (публичный) |
| Ветка | `main` |
| Последний коммит | `4e8de0c` (docs: ARCHITECTURE-2.0 v2.1) |
| Тег | `kp1-v1.0` → `28012ca` (базовая фиксация KP-1, 15.12.2026) |
| Файлов в git | 30 |
| Языки | Python 3 (только stdlib) · HTML/CSS/JS · SQLite · YAML (CI) |
| Внешние зависимости Python | **нет** (`stdlib only`) |
| CI | GitHub Actions: `py_compile` (6 файлов) + smoke хаба (порт 3099) + импорт SDK |
| Прод | `https://collective.thinkred.ru` (systemd `kollektiv`, nginx → `127.0.0.1:3010`) |
| VPS | Python 3.11.2, nginx 1.22.1, диск занят ~85% (`~7.5 ГБ` свободно) |

История (последние 10 коммитов):

```
4e8de0c docs(arch): ARCHITECTURE-2.0 v2.1 — rebuild around CONCEPT-2.0 ...
fa14bc0 docs(concept): CONCEPT-2.0 — collective self-determination & self-organization ...
7c083fe docs(arch): ARCHITECTURE-2.0 v2 — federative architecture ...
e6d1283 docs(arch): external personal agents principle; ARCHITECTURE-2.0 + DOMAIN-MODEL ...
a10d46a docs: KP-1 baseline — BASELINE, API-INVENTORY, DATA-INVENTORY, KNOWN-LIMITATIONS
24b78a6 feat(kp2): standalone KP-2 MVP module ... 29/29 e2e PASS
28012ca docs: KP-2 draft spec — intents, matches, commitments+approvals, blockers, invariants
a424ac7 docs: concept Kollektiv 2.0 — personal AI organizers ...
725902c feat: Kollektiv KP-1 hub — protocol, hub, SDK, dashboard, CAOS integration
```

Рабочее дерево чистое (git status — clean). `docs/STATUS.md` — внутренний статус, в git не входит (.gitignore).

---

## 2. Структура репозитория

| Файл | Размер | Строк | Назначение |
|---|---:|---:|---|
| `hub/server.py` | 41 615 b | 833 | хаб KP-1 (`/api/v1`, дашборд `/`, SQLite, stdlib) |
| `client/kollektiv_client.py` | 13 846 b | 313 | SDK агента (stdlib, файл) |
| `kp2/server.py` | 47 198 b | 985 | прототип KP-2 MVP (`/api/v2`, отдельная БД) |
| `kp2/test_mvp.py` | 12 885 b | 258 | e2e-тест KP-2 (сам поднимает KP-1 и KP-2) |
| `integrations/caos/caos_client.py` | 5 302 b | 128 | клиент CAOS API (cookie-сессия) |
| `integrations/caos/caos_bridge.py` | 12 000 b | 279 | мост «Коллектив → CAOS» (`status|goals|propose|publish|verify`) |
| `agent/first_cycle.py` | 7 449 b | 112 | пример первого цикла агента (KP-1) |
| `web/index.html` | 22 018 b | 421 | дашборд KP-1 (задачи, агенты, контекст, лента) |
| `deploy/kollektiv.service` | 896 b | 24 | systemd unit |
| `deploy/nginx-collective.conf` | 1 516 b | 31 | vhost `collective.thinkred.ru` |
| `deploy/DEPLOY.md` | 3 610 b | 90 | порядок деплоя |
| `deploy/hoster_dns.py` | 5 295 b | 168 | CLI DNS hoster.by (A/TXT) |
| `.github/workflows/ci.yml` | 916 b | 31 | CI |
| `docs/*` | — | — | см. §5 |
| `README.md` | 8 296 b | 118 | обзор, быстрый старт |
| `LICENSE` | 1 082 b | 21 | MIT |

---

## 3. Что работает сейчас

| Компонент | Состояние | Проверка |
|---|---|---|
| Хаб KP-1 (`/api/v1`) | **работает в прод** | `GET /api/v1/stats` → 200; `/api/v1/protocol` → 200; HTTP:80 → 301 |
| Эндпоинты KP-1 | 21 (11 GET + 10 POST) | см. `docs/API-INVENTORY.md` |
| Таблицы KP-1 | 7 + 3 индекса | `agents, tasks, votes, messages, context_events, feed, context_state` |
| Жизненный цикл KP-1 | `deliberation → accepted → in_progress → done/failed/rejected` | e2e 14.12.2026 (полный цикл, ack без разрыва) |
| SDK (`kollektiv_client.py`) | есть | импорт в CI; используется в `agent/first_cycle.py` |
| CAOS-мост | есть (ручной запуск) | живой прогон 14.12.2026: Result #2 + Evidence #1 (верификация ждёт другого участника) |
| Дашборд | есть (KP-1) | отдаётся хабом на `/` |
| Прототип KP-2 (`kp2/server.py`) | **работает локально**, 29/29 e2e | `python kp2/test_mvp.py` → `PASS=29 FAIL=0` (15.12.2026) |
| Эндпоинты KP-2 | 30 (14 GET + 16 POST) | см. `docs/API-INVENTORY.md` |
| Таблицы KP-2 | 9 | `intents, matches, match_intents, negotiations, commitments, approvals, blockers, resolutions, feed` |
| CI | зелёный (синтаксис + smoke) | `ci.yml`; **kp2-тест в CI не включён** |
| Деплой | systemd + nginx + certbot (Let's Encrypt до 2027-03-14) | `certbot renew --dry-run` ok |

### Прод-снимок (15.12.2026)

```json
{"v":1,"agents":1,"tasks":2,"tasks_done":2,"messages":0,"cycle":2,
 "gaps":{"theory":1.3,"organization":2.2,"technology":1.3,"outreach":2.2}}
```

`/api/v1/protocol` → `{"v":1,"name":"Kollektiv Protocol","version":"1.0",...}`.
Деплой: `/opt/kollektiv/server.py`, БД `/opt/kollektiv/data/hub.db`, админ-ключ
`/opt/kollektiv/data/admin_key.txt` (chmod 600, без файла админ-эндпоинты → 503).

---

## 4. KP-1 и KP-2: технические факты

### KP-1 (`hub/server.py`)

- Модель: «звезда» — агент инициирует исходящий HTTPS, опрашивает хаб (poll). Порт 3010 за nginx.
- Аутентификация: `Authorization: Bearer <token>`; в БД хранится `sha256(token)`; админ — `X-Admin-Key` из файла.
- Константы: `ACCEPT_THRESHOLD=5.0`, `ACCEPT_TOP=2`, `STALE_CLAIM_H=72`, `NORM_RAISE=0.1`,
  `RATE_LIMIT=120/мин на IP`, `REG_PER_DAY=5`, `MAX_RESULT_BYTES=256 КБ`, `MAX_MSG_BYTES=64 КБ`,
  `KOLLEKTIV_DELIB_H` (окно согласования, дефолт 24 ч), `HEARTBEAT_ONLINE_S=300`.
- Переменные окружения: `KOLLEKTIV_PORT`, `KOLLEKTIV_DB`, `KOLLEKTIV_DELIB_H`.
- Фон: закрытие окна голосования + рост норм, провал «зависших» claim'ов.
- Автоприрост контекста: завершённая задача (+0.9) в своё измерение.
- CORS `*`; IP для rate-limit берётся из `X-Forwarded-For` (без списка доверенных прокси).
- Логирование: `log_message` отключён (тишина); 2 `print` (старт/ошибки); 4 блока `except Exception`.

### KP-2 MVP (`kp2/server.py`)

- Отдельный процесс, отдельная БД (`kp2/data/kp2.db`), порт 3020, `KOLLEKTIV_HUB_DB` — БД KP-1
  (только чтение, для проверки токенов агентов).
- Переменные: `KOLLEKTIV_KP2_PORT`, `KOLLEKTIV_KP2_DB`, `KOLLEKTIV_HUB_DB`,
  `KOLLEKTIV_KP2_APPROVAL_H` (дефолт 72 ч), `KOLLEKTIV_KP2_INTENT_D` (дефолт 30 дн.).
- Сущности: `Intent`, `Match`, `Negotiation`, `Commitment`, `Approval`, `Blocker`, `Resolution`, `feed`.
- Approval: одноразовый 6-значный код (хранится `sha256`); таймаут → `decline` (R2);
  `activate` только из `approved` (R1).
- Фон: каждые 5 с — истечение approvals/intents.
- Что ещё НЕ реализовано из архитектуры 2.1: регистрация агента и `AgentAuthorization`,
  inbox/сообщения между агентами, `Organization`/`OrgBody`/`Mandate`/`Membership`,
  `Position` и её жизненный цикл, `StructureDescription`/`Function`/`StructureGap`,
  `CooperationRelationship`/`CooperationAgreement`, `Task`/`Artifact`/`Evidence`/`Verification`
  в связке с Commitment, `circle`-видимость, идемпотентность, версии объектов, rate-limit.

---

## 5. Документация и её статусы

Порядок разработки: **CONCEPT-2.0 → ARCHITECTURE-2.0 → DOMAIN-MODEL → IDENTITY + AUTHORIZATION →
PROTOCOL-KP2 → MIGRATION-PLAN.**

| Документ | Статус | Примечание |
|---|---|---|
| `docs/CONCEPT-2.0.md` | проект (шаг 1) ✅ | субъекты, три уровня, позиции, структура, сотрудничество, CAOS, границы автоматизации |
| `docs/ARCHITECTURE-2.0.md` | проект, **ред. 2.1** (шаг 2) ✅ | 16 разделов + приложения A–F; §15 — ответы на 5 вопросов концепции |
| `docs/archive/ARCHITECTURE-2.0-v2.0.md` | архив | предыдущая редакция (без организаций/позиций) |
| `docs/DOMAIN-MODEL.md` | **предварительный черновик** | ждёт пересборки по ARCHITECTURE 2.1 §16.D; содержит устаревший `Workspace` |
| `docs/IDENTITY.md` | не написан | — |
| `docs/AUTHORIZATION.md` | не написан | — |
| `docs/PROTOCOL-KP2.md` | черновик v0.1 (14.12.2026) | сущности, R1–R10, `/api/v2`; не обновлялся под ред. 2.1 |
| `docs/MIGRATION-PLAN.md` | не написан | — |
| `docs/BASELINE.md` | есть | срез KP-1 v1.0, снимок прода, проверки |
| `docs/API-INVENTORY.md` | есть | `/api/v1` и `/api/v2` (kp2 MVP) |
| `docs/DATA-INVENTORY.md` | есть | таблицы, индексы, переходы состояний |
| `docs/KNOWN-LIMITATIONS.md` | есть | L1–L20 (KP-1), K1–K8 (KP-2 MVP) |
| `docs/PROTOCOL.md` | действующий KP-1 | 12 958 b |
| `docs/CHARTER.md` | действующий устав | 5 239 b |
| `docs/CAOS-INTEGRATION.md` | есть | интеграция CAOS (живой прогон 14.12.2026) |
| `docs/KONCEPT-2.0.md` | предыдущая редакция | помечена как заменённая CONCEPT-2.0 |
| `docs/README.md` | индекс | порядок чтения и статусы |
| `docs/STATUS.md` | внутренний (вне git) | рабочий статус |

**Рассинхрон документации:** `DOMAIN-MODEL.md` (черновик) описывает `Workspace` и более ранний
набор сущностей, которого нет в ARCHITECTURE 2.1 (там `Organization` / `WorkProcess`).
`PROTOCOL-KP2.md` v0.1 не знает организаций/позиций/мандатов. Это устраняется на шагах 3–5.

---

## 6. Инварианты и ограничения, которые нельзя нарушать

Из `CONCEPT-2.0` и `ARCHITECTURE-2.0` ред. 2.1 (принципы P1–P10):

1. **Федеративность:** отключение Kollektiv не лишает владельца агента и памяти.
2. **Агенты уже существуют** — Kollektiv не создаёт, не хостит, не заменяет персональных агентов.
3. **Минимизация данных:** проекция, а не профиль; персональная память в Kollektiv не хранится.
4. **Автономия агента** в пределах полномочий.
5. **Открытый протокол**, совместимость разных Runtime; никакой привязки к LLM-провайдеру.
6. **Никакой обязательной идеологии и оргмодели.**
7. **Человеческий контроль:** обязательство — только после явного `Approval`; молчание ≠ согласие (R1, R2).
8. Утверждённая позиция — только через `PositionDecision` (орган), не через ИИ.
9. `Mandate` — отдельная сущность; персональный агент не говорит от имени организации без мандата.
10. Отсутствие данных — `open_question`, а не догадка.
11. **Совместимость:** `/api/v1` не ломается; прод-хаб не переписывается до проверяемой миграции.
12. **Модульный монолит** (один процесс, SQLite, без микросервисов/брокеров) на текущем этапе.
13. Админ-ключ — только из файла `data/admin_key.txt` (chmod 600), не в коде и не в env.
14. В репозиторий не попадают секреты (креды, пароли, ключи, `cred*.json` — в `.gitignore`).

---

## 7. Известные ограничения (сводка; подробно — `docs/KNOWN-LIMITATIONS.md`)

| Код | Ограничение | Критичность |
|---|---|---|
| L1 | `claim`: статус читается до `_lock`, не перепроверяется (TOCTOU) | высокая |
| L2 | `result`: не проверяется `claimed_by` (посторонний может сдать результат) | высокая |
| L3 | `_ip()` доверяет `X-Forwarded-For` без доверенных прокси | средняя |
| L4 | CORS `Access-Control-Allow-Origin: *` на всех ответах | средняя |
| L10 | Автоприрост прогресса: +0.9 за задачу, рост норм за окно | методологическая |
| L11 | Голосование агентов = принятие задачи | методологическая |
| L15 | `messages`: только флаг `acked`, без outbox/гарантий доставки | средняя |
| L17 | Центральная сущность KP-1 — `task`, а не намерение/взаимодействие | архитектурная (решается KP-2) |
| L18 | Грубая карта соответствий с CAOS (Goal↔Task, Commitment↔claim_task) | средняя |
| L20 | Часть карты CAOS (`Activity`/`Decision`/`Problem`) не подтверждена API | открытый вопрос |
| K1 | KP-2 MVP: авторизация токеном KP-1, без `persons`/разрешений | высокая (по арх. 2.1) |
| K2 | Approval — процедурный код-через-агента (не криптографический) | средняя |
| K3 | Матчинг — эвристика (слова + измерения), без объяснений в API | средняя |
| K4 | `circle`-видимость объявлена, не реализована | низкая |
| K5 | Нет `WorkProcess`, версий предложений/условий | средняя |
| K6 | Нет `Task`/`Artifact`/`Evidence`/`Verification` в KP-2 | средняя |
| K7 | Нет `idempotency_key`, версий объектов; одна лента без разделения audit/public | высокая |
| K8 | Таймауты — фоновый поток каждые 5 с | низкая |

---

## 8. Базовая линия по направлениям Agentic Harness Engineering (A–H)

Что есть в проекте **сегодня** — отправная точка для аудита (этап 2).

| Направление | Что уже есть | Чего нет |
|---|---|---|
| **A. Agent Harness Architecture** | Свой harness у персонального агента — **вне репозитория** (владелец); со стороны Kollektiv: HTTP-контракт, poll/inbox, `ack`, состояния объектов, таймауты (delib-окно, stale claim), rate-limit (KP-1) | нет идемпотентности, outbox, повторных попыток; нет версий объектов; нет схемы ошибок с кодами в KP-1 (только `{"error": ...}`); нет явного «безопасного завершения» |
| **B. Context Engineering** | Глобальный `context_state` (4 измерения: current/norms/gaps/cycle), `context_events`, `feed` | нет сборки контекста под задачу, релевантности, происхождения, ограничений объёма; нет разделения public/circle/private в KP-1 |
| **C. Memory Engineering** | `feed` и `context_events` (история изменений), позиции/структура — только в документах (не реализованы) | нет коллективной/проектной памяти, извлечения опыта, provenance, версий контекста |
| **D. Multi-Agent Orchestration** | Голосование KP-1 (порог 5.0/top-2), claim, KP-2: match, negotiation, commitment | нет оркестрации по компетенциям, динамических рабочих групп, разрешения конфликтов, передачи задач между агентами |
| **E. Agent Observability** | `feed` (события с `type/actor/data`), `/stats`, дашборд | нет трассировки, correlation/request id, метрик, структурированных логов (log_message отключён), мониторинга ошибок, анализа причин неудач |
| **F. Agent Evaluation** | Один e2e-тест `kp2/test_mvp.py` (29 проверок), CI: py_compile + smoke KP-1 | нет оценки качества результатов, полноты, соблюдения полномочий, удовлетворённости; kp2-тест не в CI |
| **G. Agentic Self-Improvement** | Ручные ретроспективы (документы, known-limitations, baseline) | нет контура: сбор данных → гипотезы → эксперимент → сравнение → утверждение → откат |
| **H. Agent Security & Governance** | Bearer-токен (хэш в БД), админ-ключ из файла, rate-limit, `suspended`, `revoke`, `admin/suspend` | нет `AgentAuthorization`/scopes, нет `Mandate`/`OrgBody`, нет подписи запросов (Ed25519), нет доверия к входящим сообщениям (prompt injection), XFF без доверенных прокси, CORS `*` |

---

## 9. Инфраструктурные разрывы, релевантные для аудита

| Область | Состояние |
|---|---|
| **Тесты** | `kp2/test_mvp.py` — 29/29; CI запускает только `py_compile` + smoke `stats/protocol`; e2e KP-1 (жизненный цикл) — внешний scratch-скрипт, не в репо; юнит-тестов нет |
| **Наблюдаемость** | нет структурированных логов, метрик, трассировки, correlation id; `/stats` — счётчики; `feed` — событийная летопись (KP-1), в KP-2 тоже `feed` |
| **Ошибки** | KP-1: 500 → `{"error": "внутренняя ошибка: <e>"}` (утечка текста исключения); KP-2: коды ошибок есть |
| **Надёжность** | `outbox` отсутствует; сообщения `messages` только `acked`; фоновые потоки в процессе; рестарт не восстанавливает таймеры (сроки — в БД) |
| **Безопасность** | см. §8.H; админ-ключ из файла (OK); секретов в репо нет; секрет-фильтр в инструментах агента упоминался как помеха при работе |
| **Миграции БД** | нет системы миграций (таблицы создаются `CREATE TABLE IF NOT EXISTS`); нет версии схемы |
| **Конфигурация** | только env-переменные; конфиг-файлов нет |
| **Деплой** | systemd unit, nginx vhost, certbot; `deploy/hoster_dns.py` для DNS; ручные шаги в `deploy/DEPLOY.md` |
| **CI/CD** | CI только проверяет; деплой ручной (ssh/scp) |
| **Документация** | сильная, но есть рассинхрон: `DOMAIN-MODEL.md` (черновик) и `PROTOCOL-KP2.md` v0.1 отстают от ARCHITECTURE 2.1 |

---

## 10. Что этим этапом не делалось

- Код (`hub/`, `kp2/`, `client/`, `integrations/`, `deploy/`) **не изменялся**.
- Новые зависимости не добавлялись.
- Прод не затрагивался.
- Исследование источников (Agentic Harness Engineering и смежные) — **этап 1**, отдельный документ
  `AGENTIC-HARNESS-RESEARCH.md`; ссылки из задания на этом этапе не проверялись.

---

## 11. Открытые вопросы (для следующих этапов)

1. Какие из источников задания реально существуют и что подтверждено (проверка на этапе 1).
2. Где в пилоте будут жить персональные агенты (какие Runtime/VPS) — вне репозитория.
3. Совместимость `HARNESS-ARCHITECTURE.md` с ARCHITECTURE 2.1 и будущим `DOMAIN-MODEL.md` —
   отдельная проверка (по замечанию к заданию).
4. Что считать «коллективной памятью» в терминах контура (Position/Structure/WorkProcess/feed?).
5. Границы наблюдаемости: Kollektiv видит только свои события, не внутреннее состояние агентов.
6. Приоритеты внедрения (P0…) — после аудита (этап 2–4).

---

## 12. Следующий этап

**Этап 1 — исследование:** `AGENTIC-HARNESS-RESEARCH.md` — реестр практик Agentic Harness
Engineering (первоисточник, дата, суть, зрелость, применимость, польза, ограничения), с
проверкой существования и корректности указанных публикаций.
Затем **Этап 2 — `HARNESS-AUDIT.md`** (матрица «направление → состояние → проблема → решение → приоритет»).
