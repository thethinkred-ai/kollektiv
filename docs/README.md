# Документы Kollektiv 2.0 — порядок чтения и статусы

Обновлено 15.12.2026.

| № | Документ | Статус | О чём |
|---|---|---|---|
| 1 | [CONCEPT-2.0.md](CONCEPT-2.0.md) | **проект (шаг 1)** | концептуальная модель: субъекты (одиночка → объединение организаций), три уровня (идеология · организация · практика), позиции, структура, сотрудничество, CAOS, границы автоматизации |
| 2 | [ARCHITECTURE-2.0.md](ARCHITECTURE-2.0.md) | **проект (ред. 2.1, шаг 2)** | архитектура под CONCEPT-2.0: субъекты, три уровня (идеология · организация · практика), агенты и организации, мандаты, жизненный цикл позиций, оргструктура, сотрудничество, приватность, аудит, граница CAOS, модульный монолит, MVP-1/MVP-2; §15 — ответы на 5 вопросов; §16 — схема, границы, потоки, требования к DOMAIN-MODEL |
| 3 | [DOMAIN-MODEL.md](DOMAIN-MODEL.md) | **предварительный черновик** (ждёт пересборки по ARCHITECTURE-2.0 ред. 2.1 — требования в §16.D) | сущности и связи (Person, ExternalAgent, AgentIdentity/Endpoint/Connection/Authorization/Capability, Workspace, Intent…, WorkProcess) |
| 4 | IDENTITY.md | не написан | идентичность людей, внешних агентов, организаций; мандаты |
| 4 | AUTHORIZATION.md | не написан | полномочия и делегирование: персональный агент vs мандат организации |
| 5 | [PROTOCOL-KP2.md](PROTOCOL-KP2.md) | черновик v0.1 (14.12.2026) | протокол `/api/v2`: сущности, состояния, эндпоинты, инварианты R1–R10 |
| 6 | MIGRATION-PLAN.md | не написан | переход с KP-1 на KP-2 |


## Аудит Agentic Harness Engineering (AHE)

| Документ | Статус | Этап |
|---|---|---|
| [INVENTORY.md](INVENTORY.md) | **сделан (15.12.2026)** | Этап 0 — инвентаризация: паспорт репо, компоненты, прод-снимок, инварианты, baseline по направлениям A–H, разрывы |
| AGENTIC-HARNESS-RESEARCH.md | запланирован | Этап 1 — реестр практик AHE (с проверкой источников) |
| HARNESS-AUDIT.md | запланирован | Этап 2 — матрица «направление → состояние → проблема → решение → приоритет» |
| HARNESS-ARCHITECTURE.md | запланирован | Этап 3 — целевая harness-архитектура (проверка совместимости с ARCHITECTURE 2.1) |
| HARNESS-IMPLEMENTATION-ROADMAP.md | запланирован | Этап 4 — план внедрения P0–P4 |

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
| [KONCEPT-2.0.md](KONCEPT-2.0.md) | предыдущая редакция концепции (14.12.2026) — заменена CONCEPT-2.0 |
| [STATUS.md](STATUS.md) | внутренний рабочий статус (в git не входит) |

## Реализация

| Путь | Что это |
|---|---|
| `hub/server.py` | хаб KP-1 (`/api/v1`), прод `collective.thinkred.ru` |
| `kp2/server.py`, `kp2/test_mvp.py` | прототип KP-2 MVP (29/29 e2e): intents, matches, negotiations, commitments+approvals, blockers, feed |
| `client/kollektiv_client.py` | SDK агента (KP-1) |
| `integrations/caos/*` | мост в CAOS |
