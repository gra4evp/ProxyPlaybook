#!/usr/bin/env python3
"""A/B-тест маскировочного домена для VLESS+Reality+XHTTP.

Поднимает на сервере временные пары Xray (сервер+клиент на loopback)
со СВЕЖИМИ ключами для каждого кандидата в маскировочный домен и
проверяет, проходит ли Reality-рукопожатие и трафик.

Зачем: Reality может сломаться на конкретном домене (например, после
перевыпуска его TLS-сертификата), при том что ключи и конфиг верные.
Симптом со стороны клиента:
    REALITY: received real certificate (potential MITM or redirection)

Запуск на сервере:
    ssh SERVER "python3 - /usr/local/bin/xray" < tools/reality_matrix_test.py

Аргумент — путь к бинарнику xray (по умолчанию /usr/local/x-ui/bin/xray-linux-amd64).
Тест поднимает временные порты 18443/18444, ничего в системе не меняет.
"""
import json
import os
import subprocess
import sys
import time

XRAY = sys.argv[1] if len(sys.argv) > 1 else "/usr/local/x-ui/bin/xray-linux-amd64"

# Кандидаты: (имя теста, SNI, target). Добавь свои домены сюда.
VARIANTS = [
    ("A_candidate", "CHANGE_ME.example.com", "CHANGE_ME.example.com:443", 18443),
    ("B_reference", "www.cloudflare.com", "www.cloudflare.com:443", 18444),
]

TEST_UUID = "11111111-2222-3333-4444-555555555555"


def gen_keys():
    out = subprocess.run([XRAY, "x25519"], capture_output=True, text=True).stdout
    priv = pub = None
    for line in out.splitlines():
        l = line.lower()
        if "private" in l:
            priv = line.split(":", 1)[1].strip()
        elif "password" in l or "public" in l:
            pub = line.split(":", 1)[1].strip()
    return priv, pub


def run_variant(name, sni, target, port):
    priv, pub = gen_keys()
    sid = "a1b2c3d4"
    srv = {
        "log": {"loglevel": "warning", "error": "/tmp/mtx_%s_err.log" % name},
        "inbounds": [{
            "tag": "in", "listen": "127.0.0.1", "port": port, "protocol": "vless",
            "settings": {"clients": [{"id": TEST_UUID, "email": "t"}], "decryption": "none"},
            "streamSettings": {
                "network": "xhttp", "security": "reality",
                "realitySettings": {
                    "show": False, "target": target, "xver": 0,
                    "serverNames": [sni], "privateKey": priv, "shortIds": [sid]
                },
                "xhttpSettings": {"path": "/", "mode": "auto"}
            }
        }],
        "outbounds": [{"tag": "direct", "protocol": "freedom"}]
    }
    cli = {
        "log": {"loglevel": "warning"},
        "inbounds": [{"tag": "s", "listen": "127.0.0.1", "port": 10810,
                      "protocol": "socks", "settings": {"udp": True}}],
        "outbounds": [{
            "tag": "p", "protocol": "vless",
            "settings": {"vnext": [{"address": "127.0.0.1", "port": port,
                                    "users": [{"id": TEST_UUID, "encryption": "none"}]}]},
            "streamSettings": {
                "network": "xhttp", "security": "reality",
                "realitySettings": {"serverName": sni, "publicKey": pub, "shortId": sid,
                                    "fingerprint": "chrome", "spiderX": "/"},
                "xhttpSettings": {"path": "/", "mode": "auto"}
            }
        }]
    }
    sp, cp = "/tmp/mtx_%s_srv.json" % name, "/tmp/mtx_%s_cli.json" % name
    json.dump(srv, open(sp, "w"))
    json.dump(cli, open(cp, "w"))
    psrv = subprocess.Popen([XRAY, "run", "-c", sp],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(2)
    pcli = subprocess.Popen([XRAY, "run", "-c", cp],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(2)
    r = subprocess.run(["curl", "-s", "--max-time", "15", "--socks5-hostname",
                        "127.0.0.1:10810", "https://ifconfig.me"],
                       capture_output=True, text=True)
    for p in (psrv, pcli):
        p.terminate()
    time.sleep(1)
    for f in (sp, cp):
        os.unlink(f)
    print("VARIANT %s (sni=%s): %s" % (name, sni, r.stdout.strip() or "FAIL"))


for name, sni, target, port in VARIANTS:
    if "CHANGE_ME" not in sni:
        run_variant(name, sni, target, port)
