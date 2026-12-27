# MIKOcfg 1.0.5 — архитектура и API

## 1. Компоненты

| Слой | Реализация | Назначение |
|---|---|---|
| Редактор | `static/index.html` (vanilla JS, jsPlumb CE 2.15.6, html2canvas 1.4.1) | Визуальная схема маршрутизации; публичный фасад `window.MikoRouting` |
| Платформенный UI | `static/platform.css`, `static/platform.js` | Вход, навигация, библиотека конфигураций, MikoPBX, звонки, администрирование, настройки, профиль |
| HTTP/API | `mikocfg/server.py` | `ThreadingHTTPServer`, сессии, CSRF, роли, квоты, REST, статика |
| Домен MikoPBX | `mikocfg/mikopbx.py` | REST-клиент v3, план обмена, сборка TAR из SQL-дампа, импорт схемы |
| Журнал звонков | `mikocfg/calls.py` | Разбор фильтров CDR, сводка, очистка путей/токенов записей для UI |
| Email-отчёты | `mikocfg/reports.py` | Сборка HTML/текста письма и CSV-вложения по выборке звонков |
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
| `settings` | `config_copy_limit`, `mikopbx_extension_start`, `notifications` (JSON; секреты зашифрованы), `call_reports` (`enabled`) |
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
6. **Роли**: проверяются на каждом эндпоинте. `admin` требуется для `/api/admin/*` и применения схем к MikoPBX (`/api/configs/{id}/apply/{server_id}`); пользователь имеет доступ только к своим конфигурациям и назначенным серверам MikoPBX, может импортировать схему из MikoPBX и скачивать TAR, но не может отправлять изменения в живую станцию. Администратор не читает чужие конфигурации (owner-only), но управляет пользователями и серверами.
7. **Секреты**:
   - `enc:v1:<base64(nonce|ciphertext|tag)>`;
   - ключ шифрования: `MIKOCFG_ENCRYPTION_KEY` или файл `<DATA_DIR>/secret.key` (генерируется, 0600);
   - шифрование: SHA-256-CTR-подобный поток из ключа `SHA256("MIKOcfg-enc:"+key)`; MAC — HMAC-SHA256 ключом `SHA256("MIKOcfg-mac:"+key)` по nonce+ciphertext; расшифровка проверяет MAC.
   - В ответах API секреты отсутствуют; возвращаются только флаги `has_api_key`, `password_set`, `webhook_set`, `url_set`, `secret_set`. Пустое поле секрета при обновлении сохраняет ранее заданное значение.
8. **Заголовки**: `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Referrer-Policy: same-origin`, `Permissions-Policy`, `Cache-Control: no-store` для API; nginx добавляет HSTS на публичном TLS-хосте.
9. **Загрузка**: тело ограничено 3 МБ для JSON API и 130 МБ для `/api/admin/baselines`; файл пишется во временный и сразу удаляется; в БД сохраняется только извлечённый SQL-дамп.
10. **Соединения**: изменяющие запросы закрывают HTTP/1.1-соединение, чтобы тела запросов, не используемые обработчиком (copy/apply/test), не попадали в следующий запрос keep-alive.
11. **Прокси MikoPBX**: `/mikopbx-web/{id}/...` требует сессию MIKOcfg и доступ к серверу. Cookie MikoPBX хранятся в памяти по паре «сессия MIKOcfg + сервер», не отдаются браузеру и очищаются при выходе/изменении/удалении сервера. Пути с `..` или `\` отклоняются, Origin при наличии проверяется. Прокси не выполняет запись в API-ключ и работает только с настроенным `web_url`. Соединения к MikoPBX переиспользуются (keep-alive пул до 8 на сервер), запросы веб-прокси не пишутся в access-log MIKOcfg, а в HTML внедряется пауза `setInterval` при скрытой вкладке — чтобы фоновый heartbeat/статусы MikoPBX не создавали постоянную нагрузку, когда окно или вкладка не активны. Закрытие модального окна удаляет iframe и останавливает его запросы.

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
| PUT | `/api/configs/{id}/default` | `{is_default}` — отметить/снять конфигурацию по умолчанию у владельца; при отметке остальные сбрасываются |
| POST | `/api/configs/{id}/copy` | Копия с именем «… (копия)», проверка квоты |
| DELETE | `/api/configs/{id}` | Удалить (каскадно ревизии) |
| GET | `/api/configs/{id}/exchange-plan` | План обмена и предупреждения |
| GET | `/api/configs/{id}/export-mikopbx[?baseline_id=N]` | TAR-файл импорта MikoPBX; `baseline_id` — только админ |
| POST | `/api/configs/{id}/apply/{server_id}` | Применить план через REST API v3. Только администратор; клиент получает 403, даже если сервер ему назначен |
| POST | `/api/servers/{id}/test` | Проверить доступный сервер |
| POST | `/api/servers/{id}/pull` | Импортировать схему из MikoPBX в новую конфигурацию |
| GET/POST/PUT/PATCH/DELETE | `/mikopbx-web/{server_id}/...` | Прокси веб-интерфейса MikoPBX для модального окна. Требует сессию MIKOcfg и доступ к серверу; cookie MikoPBX хранятся на сервере, абсолютные пути переписываются на `/mikopbx-web/{id}/` |
| GET | `/api/servers` | Доступные серверы MikoPBX (без ключей) |

Граф валидируется структурно: `version: 1`, `nodes`, `edges`; до 500 блоков и 2500 связей; уникальные id; допустимые типы; `toPort: "in"`; ссылки на существующие блоки; один выход `fromPort` используется один раз; размер JSON до 2 МБ.

### Журнал звонков (назначенный сервер)

| Метод | Путь | Описание |
|---|---|---|
| GET | `/api/calls` | CDR выбранного сервера. Обязателен `server_id`; фильтры `dateFrom`, `dateTo` (включительно), `src_num`, `dst_num`, `did`, `disposition`, `search`, `linkedid`; пагинация `limit` (1…500), `offset`; `sort`, `order`, `grouped`. `summary=1` добавляет сводку. |
| GET | `/api/calls/recording` | Аудио записи: `server_id`, `id` (ID CDR-записи), `download=1` — вложение. Требует сессию и доступ к серверу. Поддерживает один `Range`; отвечает `200`/`206`/`416`, `Content-Type: audio/*`. |
| POST | `/api/calls/report` | Отправить отчёт на email пользователя. Тело: `server_id`, `period` (`day`/`week`/`month`/`year`/`custom`), для `custom` — `dateFrom`/`dateTo`; остальные фильтры как у `/api/calls`. Требует сессию и CSRF. |
| GET | `/api/calls/schedule` | Настройки регулярного отчёта пользователя, доступные серверы, готовность SMTP/глобального флага, email получателя и статус последней отправки. |
| PUT | `/api/calls/schedule` | Сохранить расписание: `enabled`, `server_id`, `frequency` (`daily`/`weekly`/`monthly`), `send_time` ЧЧ:ММ, `weekday` 1…7, `day_of_month` 1…31. Требует сессию и CSRF. |

- Даты в API MIKOcfg включительные; в MikoPBX уходит `dateTo + 1 день`, потому что у станции верхняя граница эксклюзивная. Период ограничен 365 днями. Если даты не заданы, используется последние 30 дней включительно.
- `items` — очищенные записи: `recordingfile`, `playback_url`, `download_url` удалены, вместо них `has_recording` (у плеча) и `recording_count` (у звонка). Временные токены записей остаются только на сервере.
- `pagination` содержит `total`, `limit`, `offset`, `hasMore`. `summary` считается по первым 2000 звонкам/записям; при `coverage.truncated=true` UI показывает предупреждение. Сводка включает `answered`, `unanswered`, `by_disposition`, `total_duration`, `total_billsec`, `avg_billsec`, `unique_sources`, `top_sources`.
- Ошибки MikoPBX преобразуются в `502` (связь/API), `404` (нет записи) или `422` (некорректный фильтр). Внутренние пути и токены не попадают в сообщения об ошибках и ответы списка.
- Прослушивание идёт через MIKOcfg, а не напрямую с MikoPBX: прокси заново получает запись `/cdr/{id}`, забирает аудио по временной ссылке и отдаёт поток с поддержкой перемотки. Это скрывает API-ключ и токены от браузера и не даёт обойти проверку назначения сервера.
- Email-отчёт использует те же фильтры, что и журнал: `day` — сегодня, `week` — последние 7, `month` — 30, `year` — 365 календарных дней включительно; `custom` принимает включительные даты. Период отчёта заменяет даты фильтра, остальные поля фильтра сохраняются.
- Получатель отчёта жёстко берётся из `users.email` текущего пользователя (передать произвольный адрес через API нельзя). Отправка возможна только после включения `call_reports.enabled` администратором и при заполненных SMTP-хосте/порте/отправителе. Используется SMTP из настроек уведомлений; канал email-уведомлений может быть выключен.
- Журнал, записи, ручные и регулярные отчёты (`/api/calls*`) требуют назначения сервера пользователю через `user_servers` — для администратора тоже. Без назначения API возвращает `403`, а вкладка «Звонки» показывает пустое состояние с кнопкой «Подключить MikoPBX». `/api/servers` возвращает поле `assigned`; вкладка «Звонки» использует только назначенные и включённые серверы, при этом администратор по-прежнему управляет всеми серверами в админке.
- Регулярные отчёты настраиваются в профиле: один сервер MikoPBX, частота `daily`/`weekly`/`monthly`, время сервера MIKOcfg, для недели — день недели, для месяца — день месяца (если такого дня нет, используется последний день месяца). Период письма: предыдущий день, последние 7 дней или последние 30 дней по состоянию на вчера. Фоновый поток проверяет расписания каждые 30 секунд; `last_run_date` не даёт отправить два письма в один день, при ошибке сохраняются `last_status` и `last_error`. Если сервер был выключен в момент расписания, отправка выполняется позже в тот же день после запуска.
- Письмо содержит text/plain и text/html, сводку, топ-5 источников, до 50 звонков и CSV-вложение (до 2000 звонков, разделитель `;`, UTF-8 BOM). При ограничении выборки в теле и CSV-примечании явно указывается, сколько звонков вошло в сводку. В письмо не попадают пути записей и токены.

### Администратор

| Метод | Путь | Описание |
|---|---|---|
| GET/POST | `/api/admin/users` | Список/создание пользователя (`username,email,full_name,role,password,max_configs,server_ids`) |
| PUT/DELETE | `/api/admin/users/{id}` | Изменение (можно новый `password`, `server_ids`, `max_configs`) / удаление |
| GET/POST | `/api/admin/servers` | Список/создание сервера MikoPBX |
| PUT/DELETE | `/api/admin/servers/{id}` | Изменение / удаление |
| POST | `/api/admin/servers/{id}/test` | Тест подключения администратором |
| GET/PUT | `/api/admin/settings` | Лимит, начальный номер, уведомления, `call_reports`; GET возвращает `logs` последних 25 записей |
| POST | `/api/admin/notifications/test` | `{channel: "email"\|"mattermost"\|"webhook"}` |
| GET | `/api/admin/baselines` | Список образцов (метаданные, без SQL) |
| POST | `/api/admin/baselines` | Тело — бинарный файл; заголовки `X-Filename` (URL-encoded), `X-Baseline-Name` (URL-encoded), `X-Set-Default: 1`. Автоформат tar/zip/gz/sql/SQLite |
| POST | `/api/admin/baselines/{id}/open` | Разобрать SQL-образец в граф конструктора и создать личную конфигурацию администратора (расходует лимит); возвращает `item` с графом и `info` |
| DELETE | `/api/admin/baselines/{id}` | Удалить образец; при удалении основного новым становится последний загруженный |
| PUT | `/api/admin/baselines/{id}/default` | Назначить основной |

## 6. Лимиты

- Пользователь: `limit = max_configs ?? config_copy_limit` (оба 1…100). `used` = число строк `configs` владельца. Создание и копирование проверяют `used >= limit` и отвечают 409 с понятным сообщением; обновление существующей конфигурации лимит не расходует.
- UI показывает «Использовано N из M копий» и блокирует кнопку копирования при достижении лимита, но окончательное решение принимает сервер.
- Загрузка конфигурации из MikoPBX также учитывает лимит.
- Журнал звонков: страница до 500 записей, период до 365 дней, сводка до 2000 звонков; аудио — до 100 МБ на файл. Ограничения защищают MIKOcfg и MikoPBX от тяжёлых выборок и больших ответов.
- Email-отчёт: до 2000 звонков в CSV и сводке, до 50 звонков в HTML-таблице; адрес получателя — только email из профиля.

## 7. Уведомления

Событие → все включённые каналы (последовательно в фоновом потоке; тест канала — синхронно):
- Email: SMTP-хост, порт, режим (`none` / `starttls` / `ssl`), логин/пароль (необязательны), From, To (несколько адресов через запятую); `smtplib`, `EmailMessage`.
- Mattermost: POST JSON `{"text": "...", "channel": "...", "username": "..."}` на URL входящего webhook.
- Произвольный webhook: POST JSON `{"source":"MIKOcfg","version":"1.0.5","event":"...","message":"...","data":{...},"timestamp":"..."}`; заголовки `X-MIKOcfg-Event`, `X-MIKOcfg-Secret`.

События: `config.saved`, `config.copied`, `config.exported`, `config.applied`, `config.imported`, `user.created`. Тест использует событие `test`. Каждая попытка пишется в `notification_log` (канал, событие, ok/error, детали). Ошибки каналов не прерывают основной запрос пользователя и не раскрывают секреты.

Отчёты о звонках на email — отдельный пользовательский сценарий: SMTP берётся из email-канала, но письмо уходит только на `users.email` инициатора. Он включается настройкой `call_reports.enabled`; канал email-уведомлений при этом может быть выключен. Отправка синхронная, результат пишется в `notification_log` с событием `calls.report` и в `audit_log`.

## 8. Наблюдаемость и сопровождение

- Логи приложения — stderr → journald: `journalctl -u mikocfg -f`.
- nginx access/error: `/var/log/nginx/mikocfg-access.log`, `/var/log/nginx/mikocfg-error.log` на .32; на .15 — стандартные `/var/log/nginx/access.log` / `error.log` (или отдельные, см. конфиг).
- Аудит и история обменов — таблицы `audit_log` и `exchange_events` (API для них пока нет; смотреть через `sqlite3`).
- health-check: `GET /api/health` (для мониторинга), не требует авторизации.
