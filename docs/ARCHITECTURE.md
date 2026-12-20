# MIKOcfg 1.0.1 — архитектура и API

## 1. Компоненты

| Слой | Реализация | Назначение |
|---|---|---|
| Редактор | `static/index.html` (vanilla JS, jsPlumb CE 2.15.6, html2canvas 1.4.1) | Визуальная схема маршрутизации; публичный фасад `window.MikoRouting` |
| Платформенный UI | `static/platform.css`, `static/platform.js` | Вход, навигация, библиотека конфигураций, MikoPBX, администрирование, настройки, профиль |
| HTTP/API | `mikocfg/server.py` | `ThreadingHTTPServer`, сессии, CSRF, роли, квоты, REST, статика |
| Домен MikoPBX | `mikocfg/mikopbx.py` | REST-клиент v3, план обмена, сборка TAR из SQL-дампа, импорт схемы |
| Уведомления | `mikocfg/notifications.py` | SMTP, Mattermost webhook, произвольный webhook, журнал |
| Хранилище | `mikocfg/db.py` | SQLite (WAL), схема, настройки, аудит |
| Криптография | `mikocfg/security.py` | scrypt-хеши паролей, токены, шифрование секретов |

Процесс один: `python3 -m mikocfg.server` (systemd unit `mikocfg.service`), слушает `127.0.0.1:8787`. Наружу публикуется только через два nginx: TLS-терминация на `192.168.0.15`, маршрутизация на `192.168.0.32:80` → `127.0.0.1:8787`.

Внешние pip-пакеты не используются. Редактор грузит jsPlumb/html2canvas и шрифты с `cdn.jsdelivr.net`; без доступа к CDN конструктор покажет ошибку загрузки, а остальные разделы (конфигурации, администрирование, настройки, профиль) продолжат работать.

## 2. Файлы и права

| Путь | Владелец / права | Содержимое |
|---|---|---|
| `/opt/mikocfg` | root:root, чтение всем | Код, статика, docs/deploy из репозитория |
| `/etc/mikocfg/mikocfg.env` | root:mikocfg, 0640 | Переменные окружения, ключ шифрования, начальный администратор |
| `/var/lib/mikocfg` | mikocfg:mikocfg, 0750 | `mikocfg.sqlite3` (+ `-wal`, `-shm`), возможный `secret.key`, `admin-initial.txt` |
| `/etc/systemd/system/mikocfg.service` | root:root | Unit из `deploy/systemd/mikocfg.service` |
| `/etc/nginx/sites-available/mikocfg` (на .32) | root:root | vhost из `deploy/nginx/mikocfg-app.conf` |
| `/etc/nginx/sites-available/pbx.dgek.ru` (на .15) | root:root | TLS reverse proxy, см. `deploy/nginx/` |
| `/root/mikocfg-admin.txt` (на .32) | root:root, 0600 | Начальный пароль администратора (создаётся при развёртывании) |

Systemd использует `ProtectSystem=strict`, `ProtectHome=true`, `PrivateTmp=true`, `NoNewPrivileges=true`, `ReadWritePaths=/var/lib/mikocfg`.

## 3. База данных SQLite

| Таблица | Назначение |
|---|---|
| `users` | `username`, `email` (уникальны без учёта регистра), `full_name`, `password_hash` (scrypt), `role` (`admin`/`user`), `is_active`, `max_configs` (NULL = общий лимит), даты |
| `sessions` | `token_hash` SHA-256 cookie-токена, `user_id`, `csrf_token`, `expires_at`, `last_seen_at`, IP/UA |
| `settings` | `config_copy_limit`, `mikopbx_extension_start`, `notifications` (JSON; секреты зашифрованы) |
| `configs` | `owner_id`, `name`, `description`, `graph_json`, `payload_json` (план обмена), `revision`, даты |
| `config_versions` | Предыдущие графы (до 10 на конфигурацию) |
| `mikopbx_servers` | `name`, `base_url` (веб-корень), `web_url`, `api_key_enc`, `verify_tls`, `enabled`, `notes` |
| `user_servers` | Назначение серверов пользователям (многие-ко-многим) |
| `baselines` | `name`, `source_filename`, `sql_text` (дамп настроек MikoPBX), `meta_json`, `is_default`, автор, дата |
| `notification_log` | Последние попытки отправки уведомлений |
| `exchange_events` | История обменов: экспорт, применение, импорт, тест API |
| `audit_log` | Вход, изменения профиля/пользователей/серверов/настроек/конфигураций |

WAL включён при инициализации. Соединения создаются на каждый запрос; таймаут ожидания блокировки 5 с. Для резервной копии используйте `sqlite3 /var/lib/mikocfg/mikocfg.sqlite3 ".backup '/root/mikocfg-YYYYMMDD.sqlite3'"` (или `systemctl stop mikocfg` перед копированием).

### Начальные данные
- `config_copy_limit = 3`, `mikopbx_extension_start = 7500`.
- Все каналы уведомлений выключены.
- Если таблица `users` пуста, создаётся администратор из `MIKOCFG_ADMIN_LOGIN` / `MIKOCFG_ADMIN_PASSWORD` / `MIKOCFG_ADMIN_EMAIL` / `MIKOCFG_ADMIN_NAME`. Если пароль не задан, генерируется случайный и записывается в `admin-initial.txt` (0600). В рабочем развёртывании пароль задаётся один раз через env и дублируется в `/root/mikocfg-admin.txt`.

## 4. Аутентификация и безопасность

1. **Пароль**: `hashlib.scrypt` (N=16384, r=8, p=1, dklen=32), 16-байтная соль, формат `scrypt$N$r$p$salt$hash`. Проверка — `hmac.compare_digest`.
2. **Политика пароля**: от 10 символов, буквы и цифры; проверка длины/состава.
3. **Сессия**: случайный 256-битный токен в cookie `mikocfg_session` (`HttpOnly`, `SameSite=Lax`, `Path=/`, `Max-Age=86400`, `Secure` при HTTPS), в БД — только SHA-256. Cookie `Secure` включается для `X-Forwarded-Proto: https` или имени `pbx.dgek.ru`.
4. **CSRF**: для всех POST/PUT/PATCH/DELETE, кроме `POST /api/auth/login`, требуется заголовок `X-CSRF-Token`, равный токену текущей сессии. При смене пароля CSRF-токен ротируется, остальные сессии удаляются.
5. **Вход**: 8 неудачных попыток на пару IP+логин за 10 минут → HTTP 429. Сообщения об ошибке не раскрывают, существует ли логин.
6. **Роли**: проверяются на каждом эндпоинте. `admin` требуется для `/api/admin/*`; пользователь имеет доступ только к своим конфигурациям и назначенным серверам MikoPBX. Администратор не читает чужие конфигурации (owner-only), но управляет пользователями и серверами.
7. **Секреты**:
   - `enc:v1:<base64(nonce|ciphertext|tag)>`;
   - ключ шифрования: `MIKOCFG_ENCRYPTION_KEY` или файл `<DATA_DIR>/secret.key` (генерируется, 0600);
   - шифрование: SHA-256-CTR-подобный поток из ключа `SHA256("MIKOcfg-enc:"+key)`; MAC — HMAC-SHA256 ключом `SHA256("MIKOcfg-mac:"+key)` по nonce+ciphertext; расшифровка проверяет MAC.
   - В ответах API секреты отсутствуют; возвращаются только флаги `has_api_key`, `password_set`, `webhook_set`, `url_set`, `secret_set`. Пустое поле секрета при обновлении сохраняет ранее заданное значение.
8. **Заголовки**: `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Referrer-Policy: same-origin`, `Permissions-Policy`, `Cache-Control: no-store` для API; nginx добавляет HSTS на публичном TLS-хосте.
9. **Загрузка**: тело ограничено 3 МБ для JSON API и 130 МБ для `/api/admin/baselines`; файл пишется во временный и сразу удаляется; в БД сохраняется только извлечённый SQL-дамп.
10. **Соединения**: изменяющие запросы закрывают HTTP/1.1-соединение, чтобы тела запросов, не используемые обработчиком (copy/apply/test), не попадали в следующий запрос keep-alive.

## 5. REST API

Все ответы JSON (кроме файла TAR и статики). Ошибка: `{"ok":false,"error":"текст"}` и соответствующий HTTP-код. Успех: `{"ok":true,...}`.

### Публичные / аутентификация

| Метод | Путь | Описание |
|---|---|---|
| GET | `/api/health` | `{ok,name,version,time}` |
| GET | `/api/meta` | имя, версия, публичный URL |
| POST | `/api/auth/login` | `{login,password}` → `{ok,user,csrfToken,version}` + Set-Cookie |
| POST | `/api/auth/logout` | Завершить текущую сессию |
| GET | `/api/auth/me` | Текущий пользователь, `csrfToken`, лимит |
| PUT | `/api/auth/profile` | `{full_name,email}` |
| POST | `/api/auth/change-password` | `{current_password,new_password}` → новый CSRF |

### Конфигурации (владелец)

| Метод | Путь | Описание |
|---|---|---|
| GET | `/api/configs` | Список своих: `items`, `used`, `limit`, `default_limit` |
| POST | `/api/configs` | `{name,description,graph}`; проверка квоты; 409 при превышении |
| GET | `/api/configs/{id}` | Полная конфигурация с `graph` и рассчитанным `plan` |
| PUT | `/api/configs/{id}` | Обновление, `revision+1`, старая версия в `config_versions` |
| POST | `/api/configs/{id}/copy` | Копия с именем «… (копия)», проверка квоты |
| DELETE | `/api/configs/{id}` | Удалить (каскадно ревизии) |
| GET | `/api/configs/{id}/exchange-plan` | План обмена и предупреждения |
| GET | `/api/configs/{id}/export-mikopbx[?baseline_id=N]` | TAR-файл импорта MikoPBX; `baseline_id` — только админ |
| POST | `/api/configs/{id}/apply/{server_id}` | Применить план через REST API v3 |
| POST | `/api/servers/{id}/test` | Проверить доступный сервер |
| POST | `/api/servers/{id}/pull` | Импортировать схему из MikoPBX в новую конфигурацию |
| GET | `/api/servers` | Доступные серверы MikoPBX (без ключей) |

Граф валидируется структурно: `version: 1`, `nodes`, `edges`; до 500 блоков и 2500 связей; уникальные id; допустимые типы; `toPort: "in"`; ссылки на существующие блоки; один выход `fromPort` используется один раз; размер JSON до 2 МБ.

### Администратор

| Метод | Путь | Описание |
|---|---|---|
| GET/POST | `/api/admin/users` | Список/создание пользователя (`username,email,full_name,role,password,max_configs,server_ids`) |
| PUT/DELETE | `/api/admin/users/{id}` | Изменение (можно новый `password`, `server_ids`, `max_configs`) / удаление |
| GET/POST | `/api/admin/servers` | Список/создание сервера MikoPBX |
| PUT/DELETE | `/api/admin/servers/{id}` | Изменение / удаление |
| POST | `/api/admin/servers/{id}/test` | Тест подключения администратором |
| GET/PUT | `/api/admin/settings` | Лимит, начальный номер, уведомления; GET возвращает `logs` последних 25 записей |
| POST | `/api/admin/notifications/test` | `{channel: "email"\|"mattermost"\|"webhook"}` |
| GET | `/api/admin/baselines` | Список образцов (метаданные, без SQL) |
| POST | `/api/admin/baselines` | Тело — бинарный файл; заголовки `X-Filename` (URL-encoded), `X-Baseline-Name` (URL-encoded), `X-Set-Default: 1`. Автоформат tar/zip/gz/sql/SQLite |
| DELETE | `/api/admin/baselines/{id}` | Удалить образец; при удалении основного новым становится последний загруженный |
| PUT | `/api/admin/baselines/{id}/default` | Назначить основной |

## 6. Лимиты

- Пользователь: `limit = max_configs ?? config_copy_limit` (оба 1…100). `used` = число строк `configs` владельца. Создание и копирование проверяют `used >= limit` и отвечают 409 с понятным сообщением; обновление существующей конфигурации лимит не расходует.
- UI показывает «Использовано N из M копий» и блокирует кнопку копирования при достижении лимита, но окончательное решение принимает сервер.
- Загрузка конфигурации из MikoPBX также учитывает лимит.

## 7. Уведомления

Событие → все включённые каналы (последовательно в фоновом потоке; тест канала — синхронно):
- Email: SMTP-хост, порт, режим (`none` / `starttls` / `ssl`), логин/пароль (необязательны), From, To (несколько адресов через запятую); `smtplib`, `EmailMessage`.
- Mattermost: POST JSON `{"text": "...", "channel": "...", "username": "..."}` на URL входящего webhook.
- Произвольный webhook: POST JSON `{"source":"MIKOcfg","version":"1.0.1","event":"...","message":"...","data":{...},"timestamp":"..."}`; заголовки `X-MIKOcfg-Event`, `X-MIKOcfg-Secret`.

События: `config.saved`, `config.copied`, `config.exported`, `config.applied`, `config.imported`, `user.created`. Тест использует событие `test`. Каждая попытка пишется в `notification_log` (канал, событие, ok/error, детали). Ошибки каналов не прерывают основной запрос пользователя и не раскрывают секреты.

## 8. Наблюдаемость и сопровождение

- Логи приложения — stderr → journald: `journalctl -u mikocfg -f`.
- nginx access/error: `/var/log/nginx/mikocfg-access.log`, `/var/log/nginx/mikocfg-error.log` на .32; на .15 — стандартные `/var/log/nginx/access.log` / `error.log` (или отдельные, см. конфиг).
- Аудит и история обменов — таблицы `audit_log` и `exchange_events` (API для них пока нет; смотреть через `sqlite3`).
- health-check: `GET /api/health` (для мониторинга), не требует авторизации.
