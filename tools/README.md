# Инструменты диагностики Xray

Скрипты запускаются **на сервере** через `ssh SERVER "python3 - ..." < файл` — локально ничего устанавливать не нужно (на сервере достаточно python3).

| Скрипт | Что делает |
|--------|-----------|
| `inspect_xray.py` | Обзор конфига: inbounds / outbounds / routing одним взглядом |
| `dump_inbound.py` | Дамп одного inbound целиком, с маскировкой UUID и ключей |
| `reality_matrix_test.py` | A/B-тест маскировочного домена: временные Xray пары на loopback со свежими ключами |

## Примеры

```bash
# Обзор конфига (3x-ui)
ssh my-server "python3 - /usr/local/x-ui/bin/config.json" < tools/inspect_xray.py

# Обзор конфига (голый Xray)
ssh my-server "python3 - /usr/local/etc/xray/config.json" < tools/inspect_xray.py

# Дамп inbound
ssh my-server "python3 - /usr/local/etc/xray/config.json in-443-tcp" < tools/dump_inbound.py

# Проверка кандидата в маскировочный домен (перед сменой SNI!)
# 1) отредактируй VARIANTS в reality_matrix_test.py — впиши домен-кандидат
# 2) запусти:
ssh my-server "python3 - /usr/local/bin/xray" < tools/reality_matrix_test.py
```

`reality_matrix_test.py` — главный инструмент при симптоме
`REALITY: received real certificate (potential MITM or redirection)`.
Он изолирует переменные: свежие ключи, loopback (без сети и ТСПУ),
единственное отличие между вариантами — домен маскировки. Референсный
вариант `www.cloudflare.com` служит контролем: если он тоже FAIL,
проблема не в домене, а в сервере/бинарнике.
