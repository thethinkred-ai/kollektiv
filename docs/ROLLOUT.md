# Раскатка, мониторинг, откат (P4-3)

Инструменты: `scripts/rollout.py` (stdlib), миграции `migrations/` (P1-7), метрики (P1-2), предложения
`ImprovementProposal` (P4-1), эксперименты (P4-2, `docs/EXPERIMENTS.md`).

## Правило миграций

**Только аддитивные миграции.** Обратной миграции «вниз» нет: откат = восстановление БД из бэкапа,
снятого до деплоя. Никаких `DROP`/`ALTER ... RENAME` в шагах — только `CREATE TABLE IF NOT EXISTS` / `ADD COLUMN`.

## Процедура

| Шаг | Команда / действие | Проверка |
|---|---|---|
| 0. Предложение | `ImprovementProposal` в статусе `accepted` (`decision_ref` — кто утвердил) | без `decision_ref` деплой запрещён переходом (`400 DECISION_REQUIRED`) |
| 1. Эксперимент | `scripts/experiment.py --db <прод> --baseline <прошлый> --scenarios … --expect …` | `verdict: confirmed`, сценарии зелёные; `experiment_ref` → в `transition {to:"tested"}` |
| 2. Бэкап | `rollout.py backup --db <db> --backups-dir <dir>` | `source_unchanged: true`, `schema_version` |
| 3. Копия + миграции | `rollout.py stage --db <db> --work-db <work> --migrate` | `schema_version_after`, `migrations_applied`, `source_unchanged` |
| 4. Деплой | бэкап `server.py` → `server.py.bak-<YYYYMMDD>`, копирование кода, `py_compile`, `systemctl restart kollektiv`, `curl /healthz` | `/healthz` 200; `transition {to:"deployed"}` → `deployed_at` |
| 5. Контроль 24 ч | `rollout.py monitor --db <db> --baseline <снимок до деплоя> --window-hours 24 --alert '<правила>' --out <dir>` | `verdict: ok`; `attention` → rc 3 → откат |
| 6. Откат (при attention) | `rollout.py rollback --db <db> --backup <backup-…db>`; вернуть `server.py.bak-<дата>`; `systemctl restart kollektiv`; `curl /healthz` | `rolled_back: true`, `metrics_equal: true`, схема вернулась; `transition {to:"rolled_back"}` → `rolled_back_at` |

### Бэкап-снимок для мониторинга

`rollout.py stage` печатает JSON с `metrics` и `ts` — сохраните его в файл (`baseline.json`) до деплоя;
`monitor --baseline baseline.json` даст `diff` (что изменилось), `elapsed_hours`, `complete` и `alerts`.
Подойдёт и результат `scripts/experiment.py` (у него те же поля `ts`/`metrics`).

### Алерты (примеры)

```bash
--alert '{"blockers.escalated": {"op": "<=", "value": 5},
          "commitments.transferred": {"op": "<=", "value": 20}}'
```

Операторы: `>= <= == != > <`. Сработал хотя бы один → `verdict: "attention"`, код выхода 3.

## Коды выхода `rollout.py`

| Команда | 0 | 1 | 3 |
|---|---|---|---|
| `backup` | бэкап снят, источник не изменён | ошибка / источник изменился | — |
| `stage` | копия готова | ошибка / источник изменился | — |
| `rollback` | `rolled_back: true` (метрики и схема совпали с бэкапом) | не совпало | — |
| `monitor` | `verdict: ok` | ошибка входа | `attention` (алерт) |

## Тест

`tests/test_rollout.py` (15 проверок): backup (sha источника), stage (миграции no-op), «деплой» на копии
(новая таблица + изменённые данные + `schema_version` 10) → rollback возвращает схему 9, убирает таблицу,
метрики равны; прод-БД не тронута (sha до == после); monitor: diff пуст, окно 24 ч (`complete=false`),
окно 0 ч (`complete=true`), невыполнимый алерт → `attention`/rc 3.

## WAL и откат (важно, 16.12.2026)

- Цель отката (`kp2.db`) — в WAL-режиме. `rollout.py rollback` восстанавливает **на месте** через
  `sqlite3.backup()` и сразу выполняет `PRAGMA wal_checkpoint(TRUNCATE)`.
- **Не удаляйте `<db>-wal/-shm` вручную.** Если checkpoint не завершился, восстановленные страницы
  лежат в `-wal`, и удаление файла «откатывает» восстановление обратно (именно так падал CI на Linux:
  `schema_version_after` оставался 10). Скрипт больше не трогает `-wal` цели.
- После восстановления скрипт сверяет `schema_version` и снимок метрик с бэкапом; при расхождении
  повторяет checkpoint (до 3 попыток) и только затем отдаёт `rolled_back: true`.
- Перед откатом остановите сервис (`systemctl stop kollektiv-kp2`): на Windows путь упрётся в занятый
  файл, на Linux возможен `SQLITE_BUSY` при checkpoint.
- Проверка на обеих ОС: `tests/test_rollout.py` гоняется локально (Windows) и на Linux-клоне
  (VPS, `git clone` в `/tmp` + `python3 tests/test_rollout.py`) — CI GitHub (ubuntu) ловит
  Linux-специфику WAL, которой не видно на Windows.
