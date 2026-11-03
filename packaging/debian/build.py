#!/usr/bin/env python3
"""Build architecture-independent debs with Python's standard library.

No installation scripts or external programs are executed by the builder.
The resulting ar/tar packages are also validated with dpkg-deb in Linux CI.
"""
from __future__ import annotations

import argparse
import hashlib
import io
from pathlib import Path
import re
import tarfile
import tomllib

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


def archive(files: dict[str, tuple[bytes, int]]) -> bytes:
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:xz", format=tarfile.USTAR_FORMAT) as tar:
        directories = {str(p) for name in files for p in Path(name).parents if str(p) != "."}
        for name in sorted(directories):
            info = tarfile.TarInfo(name.replace("\\", "/") + "/")
            info.type = tarfile.DIRTYPE
            info.mode = 0o755
            info.uname = info.gname = "root"
            tar.addfile(info)
        for name, (data, mode) in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = mode
            info.uname = info.gname = "root"
            tar.addfile(info, io.BytesIO(data))
    return stream.getvalue()


def build(package: str, version: str, out: Path) -> Path:
    payload: dict[str, tuple[bytes, int]] = {}

    def add(source: Path, target: str, mode: int = 0o644):
        # Shell/systemd/Python files must work after a Windows checkout, too.
        data = source.read_bytes()
        if source.suffix in {".py", ".sh", ".service", ".env", ".yml", ".toml", ".ini",
                             ".json", ".ts", ".tsx", ".js", ".css", ".html", ".md", ".conf"} \
                or source.name.endswith("Dockerfile"):
            data = data.replace(b"\r\n", b"\n")
        payload[target] = (data, mode)

    agent = package == "haproxy-guard-agent"
    unit = f"{package}.service"
    if agent:
        add(ROOT / "scripts/haproxy_guard_agent.py", "usr/lib/haproxy-guard/haproxy_guard_agent.py", 0o755)
        add(HERE / "agent.env", "etc/haproxy-guard-agent.env", 0o600)
        add(HERE / "renewals.json", "etc/haproxy-guard/renewals.json", 0o600)
        add(HERE / unit, f"usr/lib/systemd/system/{unit}")
        dependencies = "python3 (>= 3.11), openssl, init-system-helpers (>= 1.56~)"
        description = "HAProxy Guard host agent for systemd or Docker managed HAProxy"
        conffile = "/etc/haproxy-guard-agent.env\n/etc/haproxy-guard/renewals.json"
    else:
        # Explicit allowlist: never ship .env, databases, indexes or local venvs.
        sources = [ROOT / "docker-compose.yml", ROOT / "backend/pyproject.toml",
                   ROOT / "backend/alembic.ini", ROOT / "frontend/package.json",
                   ROOT / "frontend/package-lock.json", ROOT / "frontend/index.html"]
        sources += list((ROOT / "frontend").glob("tsconfig*.json"))
        sources += list((ROOT / "frontend").glob("vite.config.*"))
        for folder in ("backend/app", "backend/alembic", "frontend/src", "frontend/public", "docker"):
            sources += [p for p in (ROOT / folder).rglob("*") if p.is_file()
                        and "__pycache__" not in p.parts and p.suffix != ".pyc"]
        sources.append(ROOT / "scripts/haproxy_guard_agent.py")
        for source in sources:
            add(source, "usr/share/haproxy-guard/source/" + source.relative_to(ROOT).as_posix())
        add(HERE / unit, f"usr/lib/systemd/system/{unit}")
        add(HERE / "control-plane.env", "etc/haproxy-guard/control-plane.env", 0o600)
        add(HERE / "init-config.py", "usr/lib/haproxy-guard/init-config.py", 0o755)
        dependencies = "python3 (>= 3.11), docker.io | docker-ce, docker-compose-v2 | docker-compose-plugin, init-system-helpers (>= 1.56~)"
        description = "HAProxy Guard control plane (Docker Compose runtime)"
        conffile = "/etc/haproxy-guard/control-plane.env"

    add(ROOT / "LICENSE", f"usr/share/doc/{package}/copyright")
    add(HERE / "README.md", f"usr/share/doc/{package}/README.md")
    add(ROOT / "docs/MONITORING_GUIDE.md", f"usr/share/doc/{package}/MONITORING_GUIDE.md")
    readme_path = f"usr/share/doc/{package}/README.md"
    readme, mode = payload[readme_path]
    payload[readme_path] = (readme.replace(b"../../docs/MONITORING_GUIDE.md", b"MONITORING_GUIDE.md"), mode)
    control = (
        f"Package: {package}\nVersion: {version}\nSection: admin\nPriority: optional\n"
        "Architecture: all\nMaintainer: HAProxy Guard maintainers <maintainers@haproxy-guard.invalid>\n"
        f"Depends: {dependencies}\nInstalled-Size: {(sum(len(d) for d, _ in payload.values()) + 1023) // 1024}\n"
        f"Description: {description}\n Managed installation; configure before enabling the service.\n"
    )
    metadata = {"control": (control.encode(), 0o644),
                "conffiles": ((conffile + "\n").encode(), 0o644)}
    metadata["md5sums"] = ("".join(
        f"{hashlib.md5(data).hexdigest()}  {name}\n" for name, (data, _) in sorted(payload.items())
    ).encode(), 0o644)
    for hook in ("postinst", "prerm", "postrm"):
        body = (HERE / hook).read_text(encoding="utf-8").replace("@PACKAGE@", package)
        metadata[hook] = (body.encode(), 0o755)

    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{package}_{version}_all.deb"
    with target.open("wb") as deb:
        deb.write(b"!<arch>\n")
        for name, data in (("debian-binary", b"2.0\n"), ("control.tar.xz", archive(metadata)),
                           ("data.tar.xz", archive(payload))):
            header = f"{name + '/':<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(data):<10}`\n"
            assert len(header) == 60
            deb.write(header.encode("ascii"))
            deb.write(data)
            if len(data) % 2:
                deb.write(b"\n")
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default=tomllib.loads((ROOT / "backend/pyproject.toml").read_text())["project"]["version"] + "-3")
    parser.add_argument("--output", type=Path, default=ROOT / "dist/debian")
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9][A-Za-z0-9.+~\-]*", args.version):
        parser.error("invalid Debian version")
    for package in ("haproxy-guard-agent", "haproxy-guard"):
        print(build(package, args.version, args.output))


if __name__ == "__main__":
    main()
