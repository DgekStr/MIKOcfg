# MIKOcfg 1.0.4 — развёртывание и сопровождение

## 1. Площадка

| Роль | Адрес | ОС / ПО |
|---|---|---|
| App-сервер | `192.168.0.32` (внутреннее имя `dgekwww`) | Ubuntu 24.04 LTS, Python 3.12.3, nginx, systemd |
| Reverse proxy / TLS | `192.168.0.15` (внутреннее имя `nGinx24`) | Ubuntu 24.10, nginx, certbot 2.9.0 |
| Публичный URL | `https://pbx.dgek.ru` | DNS A → `37.208.69.30`; порты 80/443 проброшены на шлюз |

Схема: клиент → HTTPS :443 на `.15` (TLS, HSTS) → HTTP :80 на `.32` (`Host: pbx.dgek.ru`) → `127.0.0.1:8787` (MIKOcfg).

## 2. Состав поставки

```
mikocfg/                   backend Python
static/                    index.html + platform.css + platform.js
docs/, deploy/, tests/     документация, юнит/конфиги, тесты
run.py                     python3 run.py = python3 -m mikocfg.server
```

Файлы деплоя:
- `deploy/systemd/mikocfg.service` → `/etc/systemd/system/mikocfg.service`
- `deploy/mikocfg.env.example` → шаблон для `/etc/mikocfg/mikocfg.env`
- `deploy/nginx/mikocfg-app.conf` → `/etc/nginx/sites-available/mikocfg` на `.32`
- `deploy/nginx/pbx.dgek.ru-gateway.conf` → `/etc/nginx/sites-available/pbx.dgek.ru` на `.15` (итоговый конфиг с TLS; при первичной установке сначала используется HTTP-блок из раздела 5.2)

## 3. Первичная установка на 192.168.0.32

Команды выполняются от `root` (по SSH с рабочей станции администратора).

### 3.1. Пользователь, каталоги, код

```bash
id mikocfg >/dev/null 2>&1 || useradd --system --home-dir /var/lib/mikocfg --shell /usr/sbin/nologin mikocfg
install -d -o root -g root -m 0755 /opt/mikocfg
install -d -o mikocfg -g mikocfg -m 0750 /var/lib/mikocfg
install -d -o root -g root -m 0750 /etc/mikocfg

# код из git-архива / rsync / scp — без .git, .devdata, тестовых баз и образцов
# пример: tar -C /path/to/MIKOcfg --exclude=.git --exclude=.devdata --exclude='*.pyc' -cf - . | ssh root@192.168.0.32 'tar -C /opt/mikocfg -xf -'
chown -R root:root /opt/mikocfg
chmod -R a+rX /opt/mikocfg
```

Проверить: `ls -la /opt/mikocfg` и `/usr/bin/python3 --version` (должен быть 3.12.x).

### 3.2. Секреты и окружение

Сгенерируйте ключ шифрования и пароль администратора **на сервере**, не пересылая их в чат/репозиторий:

```bash
install -d -o root -g root -m 0750 /etc/mikocfg
umask 077
ENC_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
ADMIN_PASSWORD="$(python3 -c 'import secrets,string; a=string.ascii_letters+string.digits; print("".join(secrets.choice(a) for _ in range(28)))')"
cat > /etc/mikocfg/mikocfg.env <<EOF
MIKOCFG_HOST=127.0.0.1
MIKOCFG_PORT=8787
MIKOCFG_DATA_DIR=/var/lib/mikocfg
MIKOCFG_DB=/var/lib/mikocfg/mikocfg.sqlite3
MIKOCFG_STATIC_DIR=/opt/mikocfg/static
MIKOCFG_PUBLIC_URL=https://pbx.dgek.ru
MIKOCFG_ENCRYPTION_KEY=${ENC_KEY}
MIKOCFG_COOKIE_SECURE=auto
MIKOCFG_SESSION_HOURS=24
MIKOCFG_MAX_UPLOAD_MB=130
MIKOCFG_ADMIN_LOGIN=admin
MIKOCFG_ADMIN_PASSWORD=${ADMIN_PASSWORD}
MIKOCFG_ADMIN_EMAIL=admin@pbx.dgek.ru
MIKOCFG_ADMIN_NAME=Администратор MIKOcfg
EOF
chown root:mikocfg /etc/mikocfg/mikocfg.env
chmod 640 /etc/mikocfg/mikocfg.env

cat > /root/mikocfg-admin.txt <<EOF
MIKOcfg 1.0.4 · https://pbx.dgek.ru
Логин администратора: admin
Пароль администратора: ${ADMIN_PASSWORD}
Смените пароль после первого входа и удалите этот файл.
EOF
chmod 600 /root/mikocfg-admin.txt
unset ENC_KEY ADMIN_PASSWORD
```

> Не печатайте содержимое `/etc/mikocfg/mikocfg.env` и `/root/mikocfg-admin.txt` в терминалах/чатах. Для входа используйте пароль из файла.

### 3.3. systemd

```bash
cp /opt/mikocfg/deploy/systemd/mikocfg.service /etc/systemd/system/mikocfg.service
systemctl daemon-reload
systemctl enable --now mikocfg
systemctl status mikocfg --no-pager
curl -fsS http://127.0.0.1:8787/api/health
```

Ожидается JSON с `"name":"MIKOcfg","version":"1.0.4"`. Логи: `journalctl -u mikocfg -f`.

Если сервис не стартует: `journalctl -u mikocfg -n 100 --no-pager`; проверить права `/var/lib/mikocfg` (mikocfg:mikocfg 750), `/etc/mikocfg/mikocfg.env` (root:mikocfg 640), `/opt/mikocfg`.

### 3.4. nginx на .32

Файл `deploy/nginx/mikocfg-app.conf`:

```bash
install -o root -g root -m 644 /opt/mikocfg/deploy/nginx/mikocfg-app.conf /etc/nginx/sites-available/mikocfg
ln -sfn /etc/nginx/sites-available/mikocfg /etc/nginx/sites-enabled/mikocfg
nginx -t && systemctl reload nginx
curl -fsS -H 'Host: pbx.dgek.ru' http://127.0.0.1/api/health
```

vhost слушает `:80` с `server_name pbx.dgek.ru`, `client_max_body_size 140m` и проксирует в `127.0.0.1:8787`. Существующий `default_server` на `:80` остаётся для остальных имён.

## 4. Проверка приложения до публикации TLS

На `.32`:

```bash
curl -fsS http://127.0.0.1:8787/api/health
# залогиниться и проверить API можно локально (cookie Secure не требуется на 127.0.0.1)
```

Первичный администратор уже создан при первом запуске. Пароль — только в `/root/mikocfg-admin.txt`.

## 5. Reverse proxy, TLS и публикация на 192.168.0.15

### 5.1. HTTP-этап для получения сертификата

Создайте на `.15` временный (до certbot) файл `/etc/nginx/sites-available/pbx.dgek.ru`:

```nginx
server {
    listen 80;
    listen [::]:80;
    server_name pbx.dgek.ru;

    server_tokens off;
    client_max_body_size 140m;

    location / {
        proxy_pass http://192.168.0.32:80;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-Port $server_port;
        proxy_set_header Connection "";
        proxy_read_timeout 180s;
        proxy_send_timeout 180s;
    }
}
```

```bash
ln -sfn /etc/nginx/sites-available/pbx.dgek.ru /etc/nginx/sites-enabled/pbx.dgek.ru
nginx -t && systemctl reload nginx
curl -fsS http://pbx.dgek.ru/api/health    # должно вернуть health MIKOcfg
```

> Если со стороны интернета HTTP недоступен, проверьте проброс порта 80 на `37.208.69.30` → `192.168.0.15:80` (он уже используется для других доменов и Let's Encrypt).

### 5.2. Сертификат Let's Encrypt

На `.15`:

```bash
certbot --nginx --cert-name pbx.dgek.ru -d pbx.dgek.ru --non-interactive --agree-tos --redirect
nginx -t && systemctl reload nginx
certbot certificates | sed -n '/pbx.dgek.ru/,+12p'
```

Certbot (nginx authenticator + installer) добавит `listen 443 ssl`, сертификат `/etc/letsencrypt/live/pbx.dgek.ru/fullchain.pem`, ключ, редирект HTTP→HTTPS и создаст `renewal/pbx.dgek.ru.conf`. Автопродление — штатный `certbot.timer`; проверка: `systemctl list-timers | grep certbot`, `certbot renew --dry-run`.

### 5.3. Итоговый конфиг .15

Скопируйте итоговый конфиг в репозиторий (`deploy/nginx/pbx.dgek.ru-gateway.conf`) после проверки. Он должен содержать:

- HTTP-server `pbx.dgek.ru` → `return 301 https://$host$request_uri;` (или `/.well-known/acme-challenge`+redirect);
- HTTPS-server `listen 443 ssl; http2 on;` с `ssl_certificate /etc/letsencrypt/live/pbx.dgek.ru/fullchain.pem`, `ssl_certificate_key .../privkey.pem`;
- `ssl_protocols TLSv1.2 TLSv1.3;`, `ssl_session_tickets off;`, HSTS;
- `client_max_body_size 140m;`;
- `location /` → `proxy_pass http://192.168.0.32:80;` с `Host $host`, `X-Real-IP`, `X-Forwarded-For $proxy_add_x_forwarded_for`, `X-Forwarded-Proto $scheme`, `X-Forwarded-Host $host`, `X-Forwarded-Port $server_port`, `Connection ""`;
- `proxy_read_timeout 180s; proxy_send_timeout 180s;`.

После любых правок: `nginx -t && systemctl reload nginx`.

### 5.4. Проверка публичного HTTPS

```bash
curl -fsS https://pbx.dgek.ru/api/health
curl -sI https://pbx.dgek.ru/ | head -15
curl -sI http://pbx.dgek.ru/ | head -5      # 301 -> https
openssl s_client -connect pbx.dgek.ru:443 -servername pbx.dgek.ru </dev/null 2>/dev/null | openssl x509 -noout -subject -issuer -dates
```

С рабочей станции (Windows, PowerShell/Python): `https://pbx.dgek.ru/` должен открываться без предупреждения о сертификате. Для локальной сети, если hairpin NAT не работает, используйте `curl --resolve pbx.dgek.ru:443:192.168.0.15 https://pbx.dgek.ru/api/health` (при наличии доступа к шлюзу). DNS `pbx.dgek.ru` → `37.208.69.30`.

## 6. Загрузка образца MikoPBX

После входа администратором (в браузере или через API):

1. **MikoPBX** → блок «Образец импорта MikoPBX».
2. Название (например, «Образец MikoPBX — резервная копия …»), выбрать файл исходной резервной копии (`backup_*.tar` / `mikopbx.db` / `.sql` / `.zip`) → «Загрузить образец».
3. Убедиться, что появился список параметров: число таблиц, IVR, очередей, маршрутов, внутренних номеров и метка «основной образец».
4. Образец сохраняется в БД на `.32`; в git он не попадает. Файл в `/root/mikocfg-admin.txt` и env не содержит образца.

Пример загрузки через API (нужна сессия администратора и CSRF-токен; тело — байты файла):

```bash
# после логина: POST /api/auth/login -> cookie + csrfToken
curl -b cookies.txt -H "X-CSRF-Token: $CSRF" \
     -H 'Content-Type: application/octet-stream' \
     -H 'X-Filename: backup_1797795878.tar' \
     -H 'X-Baseline-Name: %D0%A0%D0%B0%D0%B1%D0%BE%D1%87%D0%B8%D0%B9%20%D0%BE%D0%B1%D1%80%D0%B0%D0%B7%D0%B5%D1%86' \
     -H 'X-Set-Default: 1' \
     --data-binary @backup_1797795878.tar \
     https://pbx.dgek.ru/api/admin/baselines
```

(Заголовки `X-Filename` и `X-Baseline-Name` должны быть URL-encoded, если содержат не-ASCII.)

## 7. Обновление

```bash
# на .32
systemctl stop mikocfg
# если CLI sqlite3 не установлен (на .32 его нет), резервная копия через Python:
python3 - <<'PY'
import datetime, sqlite3
src = sqlite3.connect('/var/lib/mikocfg/mikocfg.sqlite3')
path = '/root/mikocfg-backup-' + datetime.datetime.now().strftime('%F-%H%M') + '.sqlite3'
dst = sqlite3.connect(path)
src.backup(dst); dst.close(); src.close(); print(path)
PY
# обновить код в /opt/mikocfg (git archive / rsync без .git и .devdata)
chown -R root:root /opt/mikocfg && chmod -R a+rX /opt/mikocfg
systemctl start mikocfg
curl -fsS http://127.0.0.1:8787/api/health
```

Схема БД создаётся `CREATE TABLE IF NOT EXISTS` и совместима при обновлениях; перед обновлением всё равно делайте резервную копию. После обновления статики браузер получает новые файлы (ответы содержат `Cache-Control: no-store`; при необходимости — жёсткое обновление).

## 8. Резервное копирование и восстановление

Что резервировать на `.32`:
- `/var/lib/mikocfg/mikocfg.sqlite3` (вместе с WAL; лучше через `sqlite3 .backup` или `sqlite3.Connection.backup()` в Python, если CLI не установлен, или при остановленном сервисе);
- `/etc/mikocfg/mikocfg.env` (ключ шифрования; без него зашифрованные API-ключи и пароли не расшифровать);
- `/etc/systemd/system/mikocfg.service`, `/etc/nginx/sites-available/mikocfg`;
- на `.15`: `/etc/nginx/sites-available/pbx.dgek.ru` и каталог `/etc/letsencrypt/` (штатно — в составе системных бэкапов).

Восстановление:

```bash
systemctl stop mikocfg
cp /root/mikocfg-backup-YYYY.sqlite3 /var/lib/mikocfg/mikocfg.sqlite3
chown mikocfg:mikocfg /var/lib/mikocfg/mikocfg.sqlite3 && chmod 640 /var/lib/mikocfg/mikocfg.sqlite3
rm -f /var/lib/mikocfg/mikocfg.sqlite3-wal /var/lib/mikocfg/mikocfg.sqlite3-shm
systemctl start mikocfg
```

## 9. Откат

- Код: вернуться на предыдущий тег/коммит в `/opt/mikocfg`, перезапустить сервис; БД совместима (схема создаётся с `IF NOT EXISTS`).
- Конфигурация nginx: храните резервные копии `/etc/nginx/sites-available/pbx.dgek.ru.bak-*`; `nginx -t` перед reload.
- TLS: старые сертификаты других доменов не затрагиваются; при проблемах с новым сертификатом — отключить симлинк `pbx.dgek.ru` в `sites-enabled`, `nginx -t && reload`.
- Данные: восстановление SQLite из резервной копии (раздел 8); файл резервной копии MikoPBX, сделанный перед импортом, — откат настроек самой АТС.

## 10. Диагностика

| Симптом | Где смотреть |
|---|---|
| 502/503 на `pbx.dgek.ru` | `systemctl status mikocfg`; `journalctl -u mikocfg -n 100`; nginx error log на `.15` и на `.32`; `curl -H 'Host: pbx.dgek.ru' http://192.168.0.32:80/api/health` |
| Ошибка сертификата | `certbot certificates`; `nginx -T | sed -n '/server_name pbx.dgek.ru/,+40p'`; проверить DNS и проброс 80/443 |
| «Не удалось связаться с сервером MikoPBX» | на `.32`: `curl -vk 'https://<адрес MikoPBX>/pbxcore/api/v3/sysinfo:getInfo' -H 'Authorization: Bearer …'`; проверить назначение сервера пользователю и `verify_tls` |
| «Не удалось получить журнал звонков MikoPBX» | на `.32`: `curl -vk 'https://<адрес MikoPBX>/pbxcore/api/v3/cdr?limit=1&grouped=false' -H 'Authorization: Bearer …'`; проверить права API-ключа на CDR (журнал звонков) и корректность периода/фильтров |
| Нет записи или плеер не играет | проверить, что в MikoPBX включена запись звонков и файл существует; в браузере запрос `/api/calls/recording?server_id=…&id=…` должен вернуть `200/206` и `Content-Type: audio/*`; ошибки MikoPBX — в `journalctl -u mikocfg` |
| 413 при загрузке образца | `client_max_body_size 140m` в обоих nginx; `MIKOCFG_MAX_UPLOAD_MB=130`; размер файла ≤130 МБ |
| Не приходят уведомления | «Настройки» → журнал уведомлений; проверить «Проверить» у канала; SMTP-порт/фаервол; для webhook — доступность URL с `.32` |
| Не приходят отчёты о звонках на email | «Настройки» → «Отчёты о звонках на email»: переключатель включён, SMTP-сервер/порт/отправитель заполнены в блоке «Электронная почта»; журнал уведомлений, событие `calls.report`; проверить доступность SMTP с `.32`. Получатель — email из профиля пользователя. |
| Сессия не сохраняется | должен быть HTTPS на публичном хосте; `MIKOCFG_COOKIE_SECURE=auto` (не `1` для plain HTTP); cookie не блокируется браузером |
| Ошибка `database is locked` | проверить один экземпляр сервиса; WAL; не запускать второй сервер на том же DB; `PRAGMA busy_timeout=5000` |
| Редактор пуст/ошибка загрузки | браузер не получил jsPlumb с `cdn.jsdelivr.net`; проверить интернет с рабочей станции; статика `/static/platform.js` должна отдаваться 200 |

## 11. Обновление образца / удаление

- «Сделать основным» переключает `is_default`; пользовательские экспорты сразу используют новый основной образец.
- Удаление основного образца автоматически назначает основным последний загруженный. Если образцов не осталось, экспорт TAR недоступен (HTTP 409 с сообщением), REST-применение продолжает работать.
- Удаление сервера MikoPBX снимает назначения пользователей; конфигурации сохраняются. Удаление пользователя каскадно удаляет его конфигурации, сессии и назначения.

## 12. Чек-лист после установки

- [ ] `systemctl is-enabled mikocfg` = enabled; `systemctl is-active mikocfg` = active.
- [ ] `https://pbx.dgek.ru/api/health` → `version: 1.0.4`, TLS-сертификат валиден, HTTP→HTTPS 301.
- [ ] Вход администратором по паролю из `/root/mikocfg-admin.txt` работает; админ-пароль сохранён в менеджере паролей и сменён в профиле.
- [ ] Загружен образец MikoPBX и помечен основным.
- [ ] Создан обычный пользователь, ему назначен сервер MikoPBX; пользователь не видит админ-раздел.
- [ ] Проверены тест API MikoPBX, экспорт/применение, уведомления (по мере настройки).
- [ ] SMTP для отчётов о звонках заполнен, переключатель «Отчёты о звонках на email» включён, пользователь получил тестовый отчёт с CSV-вложением.
- [ ] Настроено резервное копирование БД и env; проверено восстановление.
- [ ] Файл `/root/mikocfg-admin.txt` удалён после смены пароля (или перемещён в защищённое хранилище).
