# AnyModel: сетевой доступ при фильтрации трафика

Воспроизводимый деплой **VLESS + REALITY + Vision / TCP** на Xray-core с проверками и методикой нагрузочного тестирования.

Текущий статус: сервер развёрнут на Ubuntu 22.04, мобильная серия МТС проверена до 32 потоков, отдельный UUID проверяющих и его отзыв проверены, фактическая перезагрузка с автоматическим запуском пройдена. Короткие фазы ограничены бюджетом трафика; долгосрочная устойчивость и независимый второй оператор не подтверждены. [Технический отчёт](REPORT.md), [таблица измерений](results/benchmark-summary.md).

## Запуск на чистой Ubuntu

Требования: Ubuntu 22.04/24.04 LTS, публичный IPv4, SSH с root/sudo, свободный TCP/443 и около 1 ГБ RAM. Скопировать или клонировать репозиторий на VPS и выполнить из его корня:

```bash
sudo bash scripts/bootstrap-ubuntu.sh
sudo bash scripts/deploy.sh --address VPS_IPV4 --sni CHECKED_TARGET_HOST
```

`VPS_IPV4` заменить адресом VPS, `CHECKED_TARGET_HOST` — проверенным TLS target. Домен для самого VPS не требуется. Для итоговой конфигурации проверен `www.microsoft.com`: TLS 1.3, ALPN h2, сертификат соответствует имени, объёмная передача через REALITY/Vision успешна. Target выбирается заново при переносе на другой VPS; [ограничения выбора](docs/decisions/0001-stack.md).

После bootstrap, до deploy, проверить target:

```bash
TASK_IMAGE=$(python3 -c 'import json; print(json.load(open("config/versions.json"))["xray_image"])')
sudo docker run --rm "$TASK_IMAGE" tls ping www.microsoft.com
openssl s_client -connect www.microsoft.com:443 -servername www.microsoft.com -tls1_3 -verify_return_error -verify_hostname www.microsoft.com -alpn h2,http/1.1 </dev/null
```

Ожидаются успешный TLS handshake, сертификат для выбранного имени и подходящий ALPN. Проверка target не заменяет клиентское подключение через туннель.

Xray зафиксирован по версии и SHA-256 digest в `config/versions.json`. Docker устанавливается из официального APT-репозитория; версии системных пакетов зависят от репозиториев ОС и указываются в отчёте.

## Клиентский профиль

Генератор создаёт на VPS:

| Файл | Назначение |
| --- | --- |
| `.private/server.json` | Конфигурация сервера с приватным ключом REALITY |
| `.private/identity.json` | Постоянные UUID, short ID и ключевая пара |
| `.private/client-uri.txt` | VLESS-строка для клиента с поддержкой REALITY и Vision |
| `.private/client.json` | Xray-клиент с SOCKS на `127.0.0.1:1080` |

Клиенту передаются только его профиль и необходимые публичные параметры. Приватный серверный ключ и административные учётные данные для подключения к туннелю не нужны. Профили передаются отдельно от репозитория.

Проверка Xray-клиента:

```bash
xray run -config client.json
curl --proxy socks5h://127.0.0.1:1080 --noproxy "" --max-time 20 https://example.com/
```

Один запрос служит функциональной проверкой. Нагрузочные прогоны выполняются на контролируемом endpoint по [методике](docs/benchmark-plan.md).

### Отдельный доступ проверяющих

На VPS после обычного deploy:

```bash
sudo python3 scripts/manage_client.py create reviewer
sudo docker compose run --rm --no-deps xray run -test -config /etc/xray/config.json
sudo docker compose up -d --force-recreate xray
```

Передать только `.private/clients/reviewer.txt` (VLESS-строка) или `reviewer.json`. Повторный `create reviewer` сохраняет UUID. Основной UUID, ключ REALITY и прочие клиенты не меняются. Последующие deploy сохраняют дополнительные UUID в `identity.json`.

Для отзыва после проверки:

```bash
sudo python3 scripts/manage_client.py revoke reviewer
sudo docker compose run --rm --no-deps xray run -test -config /etc/xray/config.json
sudo docker compose up -d --force-recreate xray
```

Отзыв применяется после пересоздания контейнера; сохранённые у получателя копии профиля перестают давать доступ. Изменение конфигурации перезапускает активные соединения. Опция генератора `--flow none` предназначена для отдельного диагностического сравнения; итоговый стек использует Vision по умолчанию.

## Эксплуатация и ограничения

```bash
sudo docker compose ps
sudo docker compose logs --tail 50 xray
sudo docker compose restart xray
sudo docker compose down
```

В firewall ОС и хостера разрешить TCP/443, сохранив доступность SSH. Docker публикует порт через собственные правила: проверять реальную доступность снаружи. Скрипт не меняет SSH и не включает firewall автоматически.

Контейнер работает от UID/GID 65532, без Linux capabilities, с read-only root FS. Установлены лимиты: память 256 MiB, pids 128, nofile 65536. Внутри его сетевого namespace разрешено непривилегированное прослушивание TCP/443. Эти параметры учитываются при нагрузочных измерениях.

Access log отключён. Docker ограничивает штатные логи тремя файлами по 10 MB. Restart policy `unless-stopped` и включённый Docker обеспечивают автоматический старт после перезагрузки, если сервис не остановлен вручную. Фактическая перезагрузка VPS и доступ обоими профилями после неё подтверждены в `results/acceptance.json`.

На Linux `.private/` имеет режим 0700, identity и клиентские профили — 0600. `server.json` имеет 0644 для чтения непривилегированным контейнером; на хосте доступ к нему ограничен родительским каталогом. Не публиковать этот каталог, SSH-ключи и рабочие VLESS-строки.

Повторный deploy сохраняет идентификаторы и ключи, но перезапускает контейнер и прерывает активные соединения. Ключи автоматически не ротируются. Блокировка IP/подсети или недоступность внешней сети остаются ограничениями выбранного подхода.

## Проверки

Генератор проверяется без Docker:

```bash
python3 -m unittest discover -s tests -v
```

Интеграционная проверка в локальной Docker-сети:

```bash
python3 scripts/configure.py --address 127.0.0.1 --sni ubuntu.com --port 15443 --socks-port 11080 --listen-address 127.0.0.1
python3 scripts/smoke.py
```

На Windows можно использовать `py -3.12` вместо `python3`. Smoke-тест создаёт собственные временные контейнеры и сеть, публикует SOCKS на localhost, проверяет HTTPS, отказ при неверном UUID и повторный положительный контроль. Это проверка реализации, а не прохождения ТСПУ.

## Состав решения

| Путь | Содержание |
| --- | --- |
| `compose.yaml`, `config/versions.json` | Запуск сервиса и фиксация версии образа |
| `scripts/bootstrap-ubuntu.sh`, `scripts/deploy.sh` | Подготовка ОС, проверка конфигурации и запуск |
| `scripts/configure.py` | Генерация постоянных ключей и профилей |
| `scripts/smoke.py`, `tests/test_configure.py` | Интеграционная проверка и тесты генератора |
| [Исследование](docs/research.md), [источники](docs/sources.md) | Механизмы фильтрации и основания выводов |
| [Решение о стеке](docs/decisions/0001-stack.md) | Выбор, уязвимые места и условия пересмотра |
| [Методика](docs/benchmark-plan.md), [локальная валидация](docs/local-validation.md) | Порядок эксперимента и выполненные проверки |
| `results/` | Обезличенные технические результаты |
| [Отчёт](REPORT.md) | Сводка реализации, измерений и ограничений |

Рабочий профиль для проверяющих передаётся отдельно. VPS должен оставаться активным ещё семь суток после отправки решения.
