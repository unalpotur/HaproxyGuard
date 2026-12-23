"""Create private configuration for docker-compose.panel.yml on a Linux host."""
import base64
import hashlib
import ipaddress
import os
from pathlib import Path
import secrets
import subprocess
import sys

ip = ipaddress.IPv4Address(sys.argv[1])
networks = [ipaddress.ip_network(item) for item in sys.argv[2:]]
if not networks:
    networks = [ipaddress.ip_network(f"{ip}/24", strict=False)]
os.umask(0o077)
base = Path.home() / ".config/haproxy-guard"
tls = base / "tls"
tls.mkdir(parents=True, exist_ok=True)
if not (tls / "tls.key").exists():
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:3072", "-nodes",
                    "-days", "180", "-subj", f"/CN={ip}", "-addext", f"subjectAltName=IP:{ip}",
                    "-keyout", str(tls / "tls.key"), "-out", str(tls / "tls.crt")],
                   check=True, stderr=subprocess.PIPE)
if not (base / "panel.env").exists():
    password = secrets.token_urlsafe(24)
    salt = secrets.token_bytes(16)
    hashed = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600000)
    with (base / "panel-password").open("x") as out:
        print(password, file=out)
    with (base / "panel.env").open("x") as out:
        print(f"HG_PANEL_ORIGIN=https://{ip}:19443", file=out)
        print("HG_PANEL_USER=admin", file=out)
        print(f"HG_PANEL_PASSWORD_HASH={salt.hex()}:{hashed.hex()}", file=out)
state = base / "panel-state"
state.mkdir(mode=0o700, exist_ok=True)
env = base / "panel.env"
settings = dict(line.split("=", 1) for line in env.read_text().splitlines() if "=" in line)
proxy = settings.get("HG_PANEL_PROXY") or secrets.token_hex(32)
with env.open("a") as out:
    if not settings.get("HG_PANEL_PROXY"):
        print(f"HG_PANEL_PROXY={proxy}", file=out)
    if not settings.get("HG_PANEL_MFA_KEY"):
        print("HG_PANEL_MFA_KEY=" + base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(), file=out)
(tls / "proxy.conf").write_text(f'proxy_set_header X-HG-Proxy "{proxy}";\n')
access = tls / "access.conf"
if not access.exists() or sys.argv[2:]:
    access.write_text("".join(f"allow {net};\n" for net in networks) + "allow 127.0.0.1;\ndeny all;\n")
print(f"Account admin. Private password file: {base / 'panel-password'}")
subprocess.run(["openssl", "x509", "-in", str(tls / "tls.crt"), "-noout", "-fingerprint", "-sha256"], check=True)
