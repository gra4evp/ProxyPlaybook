#!/usr/bin/env python3
"""Быстрый обзор конфига Xray: inbounds, outbounds, routing.

Запуск на сервере (конфиг читается локально):
    ssh SERVER "python3 - /usr/local/etc/xray/config.json" < tools/inspect_xray.py

Для 3x-ui путь к конфигу: /usr/local/x-ui/bin/config.json
"""
import json
import sys

path = sys.argv[1] if len(sys.argv) > 1 else "/usr/local/x-ui/bin/config.json"
c = json.load(open(path))

print("=== INBOUNDS ===")
for i in c.get("inbounds", []):
    ss = i.get("streamSettings") or {}
    rs = ss.get("realitySettings") or {}
    sni = rs.get("serverNames") or []
    print("- tag=%s proto=%s listen=%s port=%s network=%s security=%s sni=%s" % (
        i.get("tag"), i.get("protocol"), i.get("listen"), i.get("port"),
        ss.get("network"), ss.get("security"), sni))

print("=== OUTBOUNDS ===")
for o in c.get("outbounds", []):
    s = o.get("settings") or {}
    vs = s.get("vnext") or []
    if vs:
        for v in vs:
            print("- tag=%s proto=%s -> %s:%s" % (
                o.get("tag"), o.get("protocol"), v.get("address"), v.get("port")))
    elif s.get("address"):
        print("- tag=%s proto=%s -> %s:%s" % (
            o.get("tag"), o.get("protocol"), s.get("address"), s.get("port")))
    else:
        print("- tag=%s proto=%s" % (o.get("tag"), o.get("protocol")))

print("=== ROUTING ===")
for rule in (c.get("routing") or {}).get("rules") or []:
    print("- rule:", rule)
