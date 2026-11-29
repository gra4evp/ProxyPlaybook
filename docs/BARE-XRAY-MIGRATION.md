# Миграция с 3x-ui на голый Xray

Гайд по переводу каскада (RU hop → NL exit) с панели 3x-ui на голый xray-core:
конфиг в git, systemd-юнит, никакого веб-UI. Миграция **без даунтайма**:
сначала поднимаем и проверяем голый xray на альтернативном порту,
потом переключаем 443.

> Когда это нужно: личный сетап на 1–2 сервера, управление через терминал/агента,
> желание хранить конфиги в репозитории. Если нужны веб-UI, квоты и
> мультипользовательская статистика — оставайся на 3x-ui.

## Почему не править config.json при живой панели

Источник истины у 3x-ui — база `/etc/x-ui/x-ui.db`. Файл
`/usr/local/x-ui/bin/config.json` панель **перегенерирует из базы** при каждом
старте и при сохранении в UI. Ручные правки файла затираются.

## Шаг 0. Предусловия

- SSH-доступ root на оба сервера (см. настройку ключей в
  [PROXY-CASCADE-QUICKSTART.md](PROXY-CASCADE-QUICKSTART.md)).
- Рабочий текущий сетап: перед миграцией убедись, что каскад жив
  (иначе сначала диагностика по `skills/vpn-cascade-ops`).

## Шаг 1. Установка xray-core

На каждом сервере:

```bash
bash -c "$(curl -L https://github.com/XTLS/Xray-install/raw/main/install-release.sh)" @ install
xray version
mkdir -p /var/log/xray
```

Скрипт кладёт бинарник в `/usr/local/bin/xray`, конфиг ожидается в
`/usr/local/etc/xray/config.json`, геоданные — рядом с бинарником.
Юнит ставится автоматически; эталонный вариант лежит в
[examples/bare/xray.service](examples/bare/xray.service).

## Шаг 2. Ключи и UUID

Можно переиспользовать существующие из панели (тогда клиенты вообще ничего
не заметят) или сгенерировать новые:

```bash
xray x25519          # Reality ключи: PrivateKey (сервер) и Password/PublicKey (клиент)
xray uuid            # UUID клиента
```

Вытащить текущие из панели: `tools/dump_inbound.py` (покажет структуру,
секреты подставь из панели: Inbounds → edit → Reality).

## Шаг 3. Конфиги

- RU: [examples/bare/xray-ru-cascade-bare.json](examples/bare/xray-ru-cascade-bare.json)
- NL: [examples/bare/xray-nl-bridge-bare.json](examples/bare/xray-nl-bridge-bare.json)

Скопируй на серверы в `/usr/local/etc/xray/config.json`, подставь плейсхолдеры.
Отличия от панельных примеров: секция `log` с файлами, нет `api`/`stats`/
`metrics` — панельного API больше нет.

Проверка синтаксиса до запуска:

```bash
xray run -test -c /usr/local/etc/xray/config.json
```

## Шаг 4. Проверка на альтернативном порту (без даунтайма)

Панель держит 443. Временно смени в голом конфиге `"port": 443` → `8443` и:

```bash
systemctl enable --now xray
journalctl -u xray -f
```

Сквозной тест с локальной машины: собери клиентский конфиг на порт 8443
(параметры — из нового серверного конфига) и прогони
`curl --socks5-hostname 127.0.0.1:10808 https://ifconfig.me`.
Ожидание: IP NL-сервера.

Перед сменой/переносом маскировочного домена обязательно прогони
`tools/reality_matrix_test.py` — см. [tools/README.md](../tools/README.md).

## Шаг 5. Переключение на 443

На каждом сервере по очереди (сначала NL, потом RU):

```bash
systemctl disable --now x-ui      # остановить панель, освобождает 443
sed -i 's/"port": 8443/"port": 443/' /usr/local/etc/xray/config.json
systemctl restart xray
ss -tlnp | grep 443               # xray слушает 443
```

UFW не меняется: на NL 443/tcp по-прежнему ALLOW только с RU_IP.

## Шаг 6. Подписка для клиентов

Панельный sub-сервер больше не работает — ссылку собираем вручную
(одна строка, подставь свои значения):

```
vless://UUID@RU_IP:443?encryption=none&security=reality&type=xhttp&sni=REALITY_SNI_RU&fp=chrome&pbk=PUBLIC_KEY_RU&sid=SHORT_ID_RU&path=%2F&mode=auto#ru-cascade
```

Вставь в HAPP как новый ключ (или раздай статикой — хоть gist'ом,
хоть nginx на самом сервере). Старый вход в панели можно удалить.

## Откат

```bash
systemctl disable --now xray
systemctl enable --now x-ui
```

Конфиг панели в её базе не тронут — вернётся всё как было.

## После миграции

- Логи: `/var/log/xray/error.log`, `journalctl -u xray`.
- Обновление ядра: `bash -c "$(curl -L https://github.com/XTLS/Xray-install/raw/main/install-release.sh)" @ install` и `systemctl restart xray`.
- Следи за требованием минимальной версии клиента: новые ядра могут
  отказывать старым клиентам (warning при старте). Держи HAPP обновлённым.
