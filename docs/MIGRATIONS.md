# Миграции схемы (P1-7)

Нумерованные миграции SQLite для KP-1 (`hub/server.py`) и KP-2 (`kp2/server.py`).
Только stdlib, без внешних зависимостей.

## Состав

| Файл | Что внутри |
|---|---|
| `migrations/migrator.py` | runner: `apply_migrations(conn, migrations, log=None)`, `MigrationError` |
| `migrations/kp1.py` | `SCHEMA` (KP-1) и шаги: `1 base`, `2 context_snapshots`, `3 agent_autonomy` (колонка `agents.autonomy`), `4 task_result_meta` (колонка `tasks.result_meta`), `5 agent_owner_email` (колонка `agents.owner_email`) |
| `migrations/kp2.py` | `SCHEMA` (KP-2) и шаги: `1 base`, `2 object_versions` (колонка `version`), `3 audit_public_feed` (перенос старой `feed`) … `10 beta_requests`, `11 approval_channel` (колонки `approvals.channel_email/link_hash/link_expires_at/link_used_at`) |

Оба сервера при старте вызывают `apply_migrations(...)` вместо `executescript`, добавив в `sys.path`
каталог скрипта и корень репозитория (на VPS `server.py` и `migrations/` лежат рядом в `/opt/kollektiv/`).

## Правила

- Таблица `schema_version(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)`.
- Шаги применяются по возрастанию `version`; каждый — в отдельной транзакции (`BEGIN` → шаг → запись в `schema_version` → `COMMIT`); ошибка → rollback и `MigrationError`.
- Повторный старт — no-op (применяются только шаги с `version > MAX(schema_version)`).
- **Защита от отката кода:** если `MAX(schema_version) >` максимальной известной коду версии — `MigrationError("БД новее кода: …")`, сервер печатает `FATAL` и завершается с кодом 1, порт не открывается.
- Шаги пишутся только аддитивно (`CREATE TABLE IF NOT EXISTS`, `ALTER TABLE … ADD COLUMN`); шаг может быть SQL-текстом, списком SQL или функцией `fn(conn)`.

## Как добавить шаг

1. Дописать кортеж в конец `MIGRATIONS` нужного модуля: `(N + 1, "short_name", "ALTER TABLE …")` или callable.
2. Прогнать `python tests/test_migrations.py` (пустая БД → все шаги; повтор → no-op; будущая версия → отказ).
3. Задеплоить `server.py` вместе с пакетом `migrations/`.

## Где лежат БД

- KP-1 прод: `/opt/kollektiv/data/hub.db` (`KOLLEKTIV_DB`)
- KP-2: `kp2/data/kp2.db` (`KOLLEKTIV_KP2_DB`)

## Проверка на живой БД

```
sqlite3 /opt/kollektiv/data/hub.db 'SELECT * FROM schema_version;'
```
