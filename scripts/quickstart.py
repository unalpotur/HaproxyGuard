"""Start a dedicated local HAProxy Guard instance with Docker Compose."""
import argparse
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".hg-quickstart"
ENV = STATE / ".env"


def free_port(exclude=None):
    for port in range(18780, 18880):
        if port == exclude:
            continue
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("No available port between 18780 and 18879")


def setup():
    STATE.mkdir(mode=0o700, exist_ok=True)
    if not ENV.exists():
        web = free_port()
        api = free_port(web)
        values = {
            "HG_WEB_PORT": f"127.0.0.1:{web}",
            "HG_API_PORT": f"127.0.0.1:{api}",
            "GUARD_PUBLIC_URL": f"http://127.0.0.1:{web}",
            "HG_ADMIN_KEY": secrets.token_hex(32),
            "HG_DB_PASSWORD": secrets.token_hex(24),
            "HG_ALLOW_ANONYMOUS": "0",
        }
        fd = os.open(ENV, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w") as out:
            for key, value in values.items():
                print(f"{key}={value}", file=out)
    return dict(line.split("=", 1) for line in ENV.read_text().splitlines() if line)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stop", action="store_true", help="Stop containers and retain data")
    args = parser.parse_args()
    if args.stop and not ENV.exists():
        raise RuntimeError("No quickstart installation found")
    subprocess.run(["docker", "compose", "version"], check=True)
    values = setup()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("HG_", "COMPOSE_", "ANTHROPIC_"))}
    env.update(values)
    compose = ["docker", "compose", "-p", "hg-quickstart", "--env-file", str(ENV),
               "-f", str(ROOT / "docker-compose.yml")]
    if args.stop:
        subprocess.run(compose + ["stop"], env=env, check=True)
        return
    subprocess.run(compose + ["up", "-d", "--build", "db", "api", "web"], env=env, check=True)
    url = values["GUARD_PUBLIC_URL"]
    for _ in range(60):
        try:
            with urllib.request.urlopen(url + "/api/health", timeout=2) as response:
                if response.status == 200:
                    print(f"Open {url} and select Setup. Use HG_ADMIN_KEY from {ENV}.")
                    return
        except OSError:
            pass
        time.sleep(2)
    raise RuntimeError("API startup timed out. Check docker compose -p hg-quickstart logs api")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError, ValueError, KeyError) as error:
        sys.exit(f"Quickstart failed: {error}")
