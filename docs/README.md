# Документы Kollektiv 2.0 — порядок чтения и статусы

Обновлено 16.12.2026.

| № | Документ | Статус | О чём |
|---|---|---|---|
| 1 | [CONCEPT-2.0.md](CONCEPT-2.0.md) | **проект (шаг 1)** | концептуальная модель: субъекты (одиночка → объединение организаций), три уровня (идеология · организация · практика), позиции, структура, сотрудничество, CAOS, границы автоматизации |
| 2 | [ARCHITECTURE-2.0.md](ARCHITECTURE-2.0.md) | **проект (ред. 2.2, шаг 2)**; ред. 2.2 — модули M9–M13 (harness-обвязка AHE) в §13.1 | архитектура под CONCEPT-2.0: субъекты, три уровня (идеология · организация · практика), агенты и организации, мандаты, жизненный цикл позиций, оргструктура, сотрудничество, приватность, аудит, граница CAOS, модульный монолит, MVP-1/MVP-2; §15 — ответы на 5 вопросов; §16 — схема, границы, потоки, требования к DOMAIN-MODEL |
| 3 | [DOMAIN-MODEL.md](DOMAIN-MODEL.md) | **проект** (ред. 2.2): §2 — реестр, **§12 — сущности и поля harness-слоя (AHE)** и дополнения P2–P3 | сущности и связи (Person, ExternalAgent, AgentIdentity/Endpoint/Connection/Authorization/Capability, Workspace, Intent…, WorkProcess) |
| 4 | IDENTITY.md | не написан | идентичность людей, внешних агентов, организаций; мандаты |
| 4 | AUTHORIZATION.md | не написан | полномочия и делегирование: персональный агент vs мандат организации |
| 5 | [PROTOCOL-KP2.md](PROTOCOL-KP2.md) | черновик v0.1 (14.12.2026) | протокол `/api/v2`: сущности, состояния, эндпоинты, инварианты R1–R10 |
| 6 | MIGRATION-PLAN.md | не написан | переход с KP-1 на KP-2 |
| 7 | [PILOT.md](PILOT.md) | черновик (21.12.2026) | протокол пилота «3 человека × 3 агента»: журнал оргминут, автометрики participation, предсказание до старта, шаблон разбора |


## Аудит Agentic Harness Engineering (AHE)

| Документ | Статус | Этап |
|---|---|---|
| [INVENTORY.md](INVENTORY.md) | **сделан (15.12.2026)** | Этап 0 — инвентаризация: паспорт репо, компоненты, прод-снимок, инварианты, baseline по направлениям A–H, разрывы |
| [AGENTIC-HARNESS-RESEARCH.md](AGENTIC-HARNESS-RESEARCH.md) | **сделан (15.12.2026)** | Этап 1 — реестр практик AHE: проверка 5 источников задания (все подтверждены), ключевые работы, смежные направления, сводная матрица, противоречия с арх. 2.1, шорт-лист |
| [HARNESS-AUDIT.md](HARNESS-AUDIT.md) | **сделан (15.12.2026)** | Этап 2 — аудит A–H: 49 пунктов матрицы, P0-сводка (5 критических), пробелы модулей M1–M8, запреты, первые работы |
| [HARNESS-ARCHITECTURE.md](HARNESS-ARCHITECTURE.md) | **сделан (15.12.2026)** | Этап 3 — целевая harness-архитектура: границы слоёв, модули M9–M13, интерфейсы, потоки, жизненный цикл, наблюдаемость, безопасность, оценка, контур улучшений, проверка совместимости с арх. 2.1, требования к DOMAIN-MODEL |
| [HARNESS-IMPLEMENTATION-ROADMAP.md](HARNESS-IMPLEMENTATION-ROADMAP.md) | **выполнен (16.12.2026): P0–P4 закрыты, 512 проверок / 29 наборов** | Этап 4 — план внедрения: 5 пакетов P0 (P0-1…P0-5), P1 (P1-1…P1-10), P2 (P2-1…P2-7), P3 (P3-1…P3-4), P4 (P4-1…P4-3); у каждой задачи цель, обоснование, компоненты, API, данные, миграции, тесты, критерии, риски, зависимости; порядок и трассировка аудит→задачи |

| [EXPERIMENTS.md](EXPERIMENTS.md) | **сделан (16.12.2026)** | P4-2 — эксперимент на копии БД: `scripts/experiment.py`, baseline-diff, предсказание факт vs прогноз |
| [ROLLOUT.md](ROLLOUT.md) | **сделан (16.12.2026)** | P4-3 — раскатка/откат/мониторинг: `scripts/rollout.py`, правило «только аддитивные миграции» |
| [DEPLOY-KP2.md](DEPLOY-KP2.md) | **beta (16.12.2026)** | развёртывание KP-2 «beta для своих» на VPS: юнит `kollektiv-kp2`, nginx `/api/v2/`, allowlist, админ-ключ, бэкап, откат, curl-примеры |

## Внешние материалы — диспозиции

| Документ | О чём |
|---|---|
| [EXTERNAL-REVIEW-2026-12-19.md](EXTERNAL-REVIEW-2026-12-19.md) | внешняя рецензия 19.12: что взято, что отложено, что отклонено |
| [EXTERNAL-PATTERNS.md](EXTERNAL-PATTERNS.md) | реестр внешних практик (Loomio, Muse Network): что берём, что не берём (28.12.2026) |
| [RESEARCH-PLAN-EXTERNAL.md](RESEARCH-PLAN-EXTERNAL.md) | план внешнего исследования: организационная модель, агенты, федерация, обязательства (28.12.2026) |
| [EXTERNAL-CANDIDATES-SUMMARY.md](EXTERNAL-CANDIDATES-SUMMARY.md) | сводка 34 кандидатов: принять / отложить / отклонить (28.12.2026) |
| [EXTERNAL-SPEC-SKILLS-2026-12-25.md](EXTERNAL-SPEC-SKILLS-2026-12-25.md) | спецификация Harness+Skills от 25.12: что уже есть, что взято, отложено с воротами, не делаем; принцип расширения (Skill — после двукратной ручной практики) |

## Архив

| Документ | О чём |
|---|---|
| [archive/ARCHITECTURE-2.0-v2.0.md](archive/ARCHITECTURE-2.0-v2.0.md) | предыдущая редакция архитектуры (2.0, 15.12.2026): только персональные агенты, без организаций/позиций/трёх уровней |

## Срез KP-1 (база, от которой идёт переработка)

| Документ | О чём |
|---|---|
| [BASELINE.md](BASELINE.md) | зафиксированное состояние KP-1 v1.0 (тег `kp1-v1.0`), снимок прода, проверки |
| [API-INVENTORY.md](API-INVENTORY.md) | эндпоинты `/api/v1` и `/api/v2` (kp2 MVP) |
| [DATA-INVENTORY.md](DATA-INVENTORY.md) | таблицы, индексы, переходы состояний |
| [KNOWN-LIMITATIONS.md](KNOWN-LIMITATIONS.md) | известные дефекты и ограничения (L1–L20, K1–K8) |
| [PROTOCOL.md](PROTOCOL.md) | KP-1 — действующий протокол (задачи, голосования, контекст) |
| [CHARTER.md](CHARTER.md) | устав |
| [CAOS-INTEGRATION.md](CAOS-INTEGRATION.md) | интеграция с CAOS (текущая) |
| [CAOS-ARCHITECTURE-2.1-REVIEW.md](CAOS-ARCHITECTURE-2.1-REVIEW.md) | Architecture 2.1: проверка совместимости с KP-1/KP-2 (черновик, 27.12.2026) |
| [CAOS-IMPLEMENTATION-ROADMAP-2.1.md](CAOS-IMPLEMENTATION-ROADMAP-2.1.md) | Architecture 2.1: план реализации — этапы S1–S5, разрывы, миграции, API, тесты, матрица 35 решений (28.12.2026) |
| [KONCEPT-2.0.md](KONCEPT-2.0.md) | предыдущая редакция концепции (14.12.2026) — заменена CONCEPT-2.0 |
| [STATUS.md](STATUS.md) | внутренний рабочий статус (в git не входит) |

## Реализация

| Путь | Что это |
|---|---|
| `hub/server.py` | хаб KP-1 (`/api/v1`), прод `collective.thinkred.ru` |
| `kp2/server.py`, `kp2/test_mvp.py` | прототип KP-2 MVP (29/29 e2e): intents, matches, negotiations, commitments+approvals, blockers, feed |
| `client/kollektiv_client.py` | SDK агента (KP-1) |
| `integrations/caos/*` | мост в CAOS |
| `skills/` | Skills (см. [skills/README.md](../skills/README.md)); пока один Development Skill: `external-claim-audit` |

## Эксплуатация

| Документ | О чём |
|---|---|
| [MIGRATIONS.md](MIGRATIONS.md) | миграции схемы (P1-7): `schema_version`, `migrations/`, как добавить шаг, защита от отката кода |
