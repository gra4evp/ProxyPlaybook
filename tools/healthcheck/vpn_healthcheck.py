#!/usr/bin/env python3
"""
vpn_healthcheck.py — единый диагностический прогон для VPN-цепочки.

Работает на Windows и macOS, только стандартная библиотека Python 3.8+.

Что измеряет:
  1. TCP-connect до портов сервера (8443 VPN, 2096 подписка, 50593 панель) — N попыток.
  2. TLS-handshake до VPN-порта с маскировочным SNI — N попыток (ловит «пингуется, но TLS режется»).
  3. (Опционально) E2E через локальный xray-клиент: выходной IP, задержка, скорость.

Результат: таблица в консоль + JSON-отчёт в ./healthcheck-reports/.

Примеры:
  python vpn_healthcheck.py
  python vpn_healthcheck.py --attempts 20
  python vpn_healthcheck.py --e2e --client-config /path/to/client.json --xray /path/to/xray
"""

import argparse
import datetime
import json
import os
import platform
import socket
import ssl
import statistics
import subprocess
import sys
import time

DEFAULT_SERVER = "157.22.172.171"
DEFAULT_SNI = "beta.www.cloudflare.com"
DEFAULT_PORTS = {8443: "vpn (VLESS+Reality+XHTTP)", 2096: "subscription", 50593: "3x-ui panel"}
EXIT_IP_URL = ("api.ipify.org", 443, "/")
SPEED_URL = ("speed.cloudflare.com", 443, "/__down?bytes=3000000")


def tcp_probe(host, port, timeout=6.0):
    t0 = time.perf_counter()
    try:
        s = socket.create_connection((host, port), timeout=timeout)
        dt = (time.perf_counter() - t0) * 1000
        s.close()
        return True, dt
    except OSError:
        return False, (time.perf_counter() - t0) * 1000


def tls_probe(host, port, sni, timeout=8.0):
    t0 = time.perf_counter()
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        raw = socket.create_connection((host, port), timeout=timeout)
        raw.settimeout(timeout)
        s = ctx.wrap_socket(raw, server_hostname=sni)
        dt = (time.perf_counter() - t0) * 1000
        ver = s.version()
        s.close()
        return True, dt, ver
    except (OSError, ssl.SSLError):
        return False, (time.perf_counter() - t0) * 1000, None


def run_probe_series(fn, attempts, pause, **kw):
    oks, times = 0, []
    for i in range(attempts):
        res = fn(**kw)
        ok, dt = res[0], res[1]
        oks += 1 if ok else 0
        times.append(round(dt, 1))
        if i < attempts - 1:
            time.sleep(pause)
    return {
        "attempts": attempts,
        "ok": oks,
        "fail": attempts - oks,
        "success_rate": round(oks / attempts, 3),
        "ms_min": min(times),
        "ms_avg": round(statistics.mean(times), 1),
        "ms_max": max(times),
    }


def socks5_https_get(socks_port, host, port, path, timeout=15.0, max_bytes=5_000_000):
    """Минимальный SOCKS5(connect, domain) + HTTPS GET без внешних зависимостей."""
    s = socket.create_connection(("127.0.0.1", socks_port), timeout=timeout)
    s.settimeout(timeout)
    s.sendall(b"\x05\x01\x00")
    resp = s.recv(2)
    if resp != b"\x05\x00":
        raise RuntimeError("SOCKS5: no acceptable auth method")
    hb = host.encode()
    s.sendall(b"\x05\x01\x00\x03" + bytes([len(hb)]) + hb + port.to_bytes(2, "big"))
    resp = s.recv(10)
    if len(resp) < 2 or resp[1] != 0:
        raise RuntimeError(f"SOCKS5: connect failed, code {resp[1] if len(resp) > 1 else '?'}")
    ctx = ssl.create_default_context()
    tls = ctx.wrap_socket(s, server_hostname=host)
    tls.sendall(
        f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: vpn-healthcheck\r\n"
        "Accept: */*\r\nConnection: close\r\n\r\n".encode()
    )
    t0 = time.perf_counter()
    body = b""
    while len(body) < max_bytes:
        try:
            chunk = tls.recv(65536)
        except (socket.timeout, ssl.SSLError):
            break
        if not chunk:
            break
        body += chunk
    elapsed = time.perf_counter() - t0
    tls.close()
    text = body.decode("utf-8", "replace")
    content = text.split("\r\n\r\n", 1)[1] if "\r\n\r\n" in text else ""
    return content, len(body), elapsed


def wait_port(port, timeout=8.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            s = socket.create_connection(("127.0.0.1", port), timeout=1)
            s.close()
            return True
        except OSError:
            time.sleep(0.3)
    return False


def e2e_test(xray_bin, client_config, socks_port=10808):
    """Запускает xray, делает 3 запроса выходного IP + один замер скорости, гасит xray."""
    proc = subprocess.Popen(
        [xray_bin, "run", "-c", client_config],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        if not wait_port(socks_port):
            return {"error": "xray started but SOCKS port did not open"}
        out = {"exit_ip_attempts": [], "ok": 0, "fail": 0}
        for _ in range(3):
            try:
                content, _, dt = socks5_https_get(socks_port, *EXIT_IP_URL)
                ip = content.strip().split("\n")[0][:45]
                out["exit_ip_attempts"].append({"ip": ip, "sec": round(dt, 2)})
                out["ok"] += 1
            except Exception as e:  # noqa: BLE001
                out["exit_ip_attempts"].append({"error": str(e)[:120]})
                out["fail"] += 1
            time.sleep(2)
        if out["ok"] > 0:
            try:
                _, nbytes, dt = socks5_https_get(socks_port, *SPEED_URL)
                out["speed_MBps"] = round(nbytes / dt / 1e6, 2) if dt > 0 else None
                out["speed_bytes"] = nbytes
                out["speed_sec"] = round(dt, 2)
            except Exception as e:  # noqa: BLE001
                out["speed_error"] = str(e)[:120]
        return out
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def main():
    ap = argparse.ArgumentParser(description="VPN chain healthcheck")
    ap.add_argument("--server", default=DEFAULT_SERVER)
    ap.add_argument("--sni", default=DEFAULT_SNI)
    ap.add_argument("--vpn-port", type=int, default=8443)
    ap.add_argument("--attempts", type=int, default=10)
    ap.add_argument("--pause", type=float, default=2.0)
    ap.add_argument("--e2e", action="store_true", help="сквозной тест через локальный xray")
    ap.add_argument("--xray", default=None, help="путь до бинарника xray")
    ap.add_argument("--client-config", default=None, help="путь до client.json (НЕ коммитить в git!)")
    args = ap.parse_args()

    started = datetime.datetime.now().astimezone()
    print(f"\n=== VPN healthcheck === {started.strftime('%Y-%m-%d %H:%M:%S %Z')}")
    print(f"Устройство: {platform.node() or '?'} | {platform.system()} {platform.release()} | Python {platform.python_version()}")
    print(f"Сервер: {args.server} | SNI: {args.sni} | попыток на тест: {args.attempts}\n")

    report = {
        "tool": "vpn_healthcheck",
        "ts": started.isoformat(),
        "device": {
            "hostname": platform.node(),
            "os": f"{platform.system()} {platform.release()}",
            "python": platform.python_version(),
        },
        "server": args.server,
        "sni": args.sni,
        "tests": {},
    }

    for port, label in DEFAULT_PORTS.items():
        r = run_probe_series(tcp_probe, args.attempts, args.pause, host=args.server, port=port)
        report["tests"][f"tcp_{port}"] = {**r, "label": label}
        print(f"TCP  {port:>5} ({label:24}): {r['ok']}/{r['attempts']} OK, avg {r['ms_avg']} мс (min {r['ms_min']}, max {r['ms_max']})")

    r = run_probe_series(tls_probe, args.attempts, args.pause, host=args.server, port=args.vpn_port, sni=args.sni)
    report["tests"][f"tls_{args.vpn_port}"] = {**r, "label": "TLS handshake с маскировочным SNI"}
    verdict = "СТАБИЛЬНО" if r["fail"] == 0 else ("ГЛУХО РЕЖЕТСЯ" if r["ok"] == 0 else "РВЁТСЯ ЧАСТИЧНО — сигнатура ТСПУ")
    print(f"TLS  {args.vpn_port:>5} (handshake -> {args.sni}): {r['ok']}/{r['attempts']} OK, avg {r['ms_avg']} мс  ->  {verdict}")
    report["verdict_tls"] = verdict

    if args.e2e:
        if not args.xray or not args.client_config:
            print("\nE2E пропущен: нужны --xray и --client-config")
        else:
            print("\nE2E: запускаю локальный xray и гоняю трафик через цепочку...")
            res = e2e_test(args.xray, args.client_config)
            report["tests"]["e2e"] = res
            for a in res.get("exit_ip_attempts", []):
                print(f"  выходной IP: {a.get('ip', 'ОШИБКА: ' + a.get('error', '?'))}")
            if "speed_MBps" in res:
                print(f"  скорость: ~{res['speed_MBps']} МБ/с ({res['speed_bytes']} байт за {res['speed_sec']} с)")

    outdir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "healthcheck-reports")
    os.makedirs(outdir, exist_ok=True)
    fname = f"report-{platform.node() or 'device'}-{started.strftime('%Y%m%d-%H%M%S')}.json"
    fpath = os.path.join(outdir, fname)
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"\nОтчёт сохранён: {fpath}")
    print("Пришли этот файл с каждого устройства — по ним сравним картину.\n")


if __name__ == "__main__":
    sys.exit(main())
