#!/usr/bin/env python3
"""Дамп одного inbound из конфига Xray с маскировкой секретов.

Запуск:
    ssh SERVER "python3 - /usr/local/etc/xray/config.json in-443-tcp" < tools/dump_inbound.py
"""
import json
import sys

path = sys.argv[1] if len(sys.argv) > 1 else "/usr/local/x-ui/bin/config.json"
tag = sys.argv[2] if len(sys.argv) > 2 else "in-443-tcp"

c = json.load(open(path))
for i in c.get("inbounds", []):
    if i.get("tag") == tag:
        d = json.loads(json.dumps(i))
        for cl in d.get("settings", {}).get("clients", []):
            if "id" in cl:
                cl["id"] = cl["id"][:8] + "..."
        rs = d.get("streamSettings", {}).get("realitySettings", {})
        for k in ("privateKey", "password", "mldsa65Seed"):
            if rs.get(k):
                rs[k] = "***len%d" % len(rs[k])
        print(json.dumps(d, indent=1, ensure_ascii=False))
        break
else:
    print("inbound with tag '%s' not found" % tag, file=sys.stderr)
    sys.exit(1)
