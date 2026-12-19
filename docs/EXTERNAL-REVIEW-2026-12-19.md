# Внешняя рецензия 19.12.2026: что взяли, что отложили, что отклонили

Документ «Kollektiv + CAOS Platform: рекомендации по развитию, архитектуре и стратегии»
(31 раздел, ~110 КБ) написан без доступа к репозиториям — автор сам об этом пишет.
Это внешний концепт-взгляд, а не аудит кода. Ниже — диспозиция: что применено сейчас,
что отложено, что противоречит принятой концепции.

## Взято и сделано (KP-1, коммит «feat(kp1): autonomy + structured result»)

| Идея из рецензии | Что сделано | Где |
|---|---|---|
| Уровни автономии агента (L0–L5) | `autonomy` в `POST /agents/register` (0…5, дефолт 2), миграция kp1 v3; в `GET /agents`, `/agents/{id}`, `/admin/agents`, `/protocol`; enforce: L0 — только чтение, L1 — чтение + голос (`403 AUTONOMY_LIMIT`); в KP-2 L0–L1 только читают | `hub/server.py`, `migrations/kp1.py`, `docs/PROTOCOL.md` |
| Стандартизированный результат агента (п. 5.3) | `structured` в `POST /tasks/{id}/result`: `claims[{text, sources, verification}]`, `alternatives`, `unknowns`, `limitations`, `requires_human_review`; миграция kp1 v4; `result_meta` в `GET /tasks/{id}`; нормализация и `400 BAD_STRUCTURED` | `hub/server.py`, `tests/test_kp1_result_meta.py` |
| «Роль — это полномочия, а не промпт» | частично закрыто: уровень автономии + существующие scopes KP-2; декларативный манифест агента — отложен (см. ниже) | — |

Тесты: `tests/test_kp1_autonomy.py` (20/20), `tests/test_kp1_result_meta.py` (11/11),
`tests/test_kp2_autonomy.py` (9/9).

## Отложено (полезно, но требует отдельного дизайна)

- **Декларативный манифест агента** (yaml: permissions/forbidden/approval/limits/memory) —
  ложится на `agent_scopes` + версионирование; нужен формат и валидация против scopes.
- **Объект «Возражение»** с жизненным циклом (зарегистрировано → принято к рассмотрению →
  учтено / частично / не учтено + обоснование). Сейчас: `concern` в голосе KP-1, `blocker` в KP-2.
- **Цифровой устав** (машиночитаемые правила с версиями). Сейчас: `CHARTER.md` (текст) +
  `charter_agreed` (bool) + `/protocol` с константами.
- **CAOS Commons** (шаблоны коллективов/процессов), **федерация**, **Kollektiv Evals** —
  есть в перспективе (CONCEPT-2.0, ROLLOUT), не в этой итерации.
- **Позиционирование и миссия** (формулировки «ИИ — не носитель коллективной воли»,
  «автоматизировать рутину, а не участие») — годятся для README/статьи; правка текстов отдельно.

## Отклонено

- **Разделение «Kollektiv = движок ИИ-агентов, CAOS = прикладная платформа»** — противоречит
  CONCEPT-2.0: Kollektiv шире (три уровня: идейно-теоретическое, организационное, практическое
  развитие), CAOS — реестр утверждённого. Автор с концепцией не знаком.
- **Стек** (PostgreSQL + pgvector, FastAPI, React, Celery/Dramatiq, Valkey, S3, Temporal,
  Grafana) — у нас сознательно stdlib-монолит + SQLite; миграция — по ROLLOUT, не сейчас.
- **Маршрутизация моделей, бюджеты токенов, RAG/векторный поиск** — хаб сам LLM не вызывает:
  агенты приходят со своими моделями — маршрутизация и бюджеты не на стороне хаба.
- **Автоматизация собраний** (Agenda/Minutes/MeetingRecord) — отдельный продукт, у нас нет
  meeting-сущностей.
- **12-месячный роадмап на 3–5 разработчиков** — нереалистичен для текущего формата (1 человек + агенты).

## Что уже было (совпадает с нашими доками)

- Сущности Organization / Membership / Mandate / Person / AgentAuthorization / Intent / Match /
  Negotiation / Commitment / Approval / Verification / Evaluation / WorkProcess — в `DOMAIN-MODEL.md`;
  большая часть KP-2-beta уже реализована (`migrations/kp2.py`, v10).
- Outbox, идемпотентность, версионирование, `content_trust`, audit, scopes, approval — есть.
- «Не чат, а структурированные объекты», «молчание ≠ согласие» (`TIMEOUT_IS_NOT_CONSENT`),
  «ИИ предлагает — человек решает» — в `PROTOCOL-KP2.md` и `CONCEPT-2.0.md`.
- Метрики координации (Coordination Cost, Intent Realization, …) — уже в прошлой рецензии
  и в `tests/test_scenarios.py` (coordination metrics).
