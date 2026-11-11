#!/usr/bin/env python3
"""Check this project's host ports without stopping or changing other services."""
import argparse
import os
from pathlib import Path
import socket
import sys

ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = {
    "HG_WEB_PORT": 8080, "HG_API_PORT": 8000, "HG_FRONTEND_PORT": 5173,
    "HG_DEV_HTTP_PORT": 18080, "HG_DEV_STATS_PORT": 9999,
    "HG_HAPROXY_HTTP": 18785, "HG_HAPROXY_HTTPS": 18786, "HG_HAPROXY_STATS": 18787,
}


def settings():
    values = {}
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text().splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and key in DEFAULTS:
                values[key] = value.strip().strip("\"'")
    return {key: int(os.environ.get(key, values.get(key, default))) for key, default in DEFAULTS.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dev", action="store_true", help="Include development HAProxy")
    parser.add_argument("--prod", action="store_true", help="Include local production HAProxy override")
    parser.add_argument("--frontend", action="store_true", help="Include Vite dev/preview server")
    args = parser.parse_args()
    keys = ["HG_WEB_PORT", "HG_API_PORT"]
    if args.dev:
        keys += ["HG_DEV_HTTP_PORT", "HG_DEV_STATS_PORT"]
    if args.prod:
        keys += ["HG_HAPROXY_HTTP", "HG_HAPROXY_HTTPS", "HG_HAPROXY_STATS"]
    if args.frontend:
        keys += ["HG_FRONTEND_PORT"]
    sockets = []
    failures = []
    try:
        values = settings()
        for key in keys:
            port = values[key]
            if not 1 <= port <= 65535:
                raise ValueError(f"{key}: invalid port {port}")
            try:
                # Hold all successful binds until the end, detecting duplicate
                # project assignments as well as other applications' listeners.
                for family, address in [(socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")]:
                    if family == socket.AF_INET6 and not socket.has_ipv6:
                        continue
                    sock = socket.socket(family, socket.SOCK_STREAM)
                    sockets.append(sock)
                    if family == socket.AF_INET6:
                        sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                    sock.bind((address, port))
                print(f"FREE {key}={port}")
            except OSError as exc:
                failures.append(key)
                print(f"UNAVAILABLE {key}={port}: {exc}", file=sys.stderr)
        return 1 if failures else 0
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        for sock in sockets:
            sock.close()


if __name__ == "__main__":
    raise SystemExit(main())
