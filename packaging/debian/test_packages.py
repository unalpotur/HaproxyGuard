"""Package payload and upgrade-preservation checks; no root access required."""
import importlib.util
import io
from pathlib import Path
import tarfile

from build import build


def members(deb):
    raw = deb.read_bytes()
    assert raw[:8] == b"!<arch>\n"
    result = {}
    offset = 8
    while offset < len(raw):
        header = raw[offset:offset + 60]
        assert header[-2:] == b"`\n"
        size = int(header[48:58])
        name = header[:16].decode().strip().rstrip("/")
        result[name] = raw[offset + 60:offset + 60 + size]
        offset += 60 + size + size % 2
    return result


def test_debs_contain_installable_linux_payloads(tmp_path):
    for package in ("haproxy-guard-agent", "haproxy-guard"):
        deb = build(package, "0.1.0-1", tmp_path)
        parts = members(deb)
        assert parts["debian-binary"] == b"2.0\n"
        with tarfile.open(fileobj=io.BytesIO(parts["control.tar.xz"]), mode="r:xz") as control:
            assert f"Package: {package}\n" in control.extractfile("control").read().decode()
            for hook in ("postinst", "prerm", "postrm"):
                assert control.getmember(hook).mode == 0o755
                script = control.extractfile(hook).read()
                assert script.startswith(b"#!/bin/sh\n")
                assert b"@PACKAGE@" not in script
        with tarfile.open(fileobj=io.BytesIO(parts["data.tar.xz"]), mode="r:xz") as payload:
            names = payload.getnames()
            assert f"usr/lib/systemd/system/{package}.service" in names
            assert f"usr/share/doc/{package}/MONITORING_GUIDE.md" in names
            assert all(m.uid == m.gid == 0 for m in payload.getmembers())
            assert not any(n.endswith((".exe", ".db", ".pyc", "/.env")) for n in names)
            assert not any("node_modules/" in n or ".venv/" in n for n in names)
            env = "etc/haproxy-guard-agent.env" if package.endswith("agent") else "etc/haproxy-guard/control-plane.env"
            assert payload.getmember(env).mode == 0o600
            if package == "haproxy-guard-agent":
                assert payload.getmember("etc/haproxy-guard/renewals.json").mode == 0o600
            if package == "haproxy-guard":
                assert "usr/share/haproxy-guard/source/frontend/package-lock.json" in names
                assert "usr/share/haproxy-guard/source/backend/alembic/env.py" in names
                assert "usr/share/haproxy-guard/source/frontend/src/Workspace.tsx" in names
                font = payload.extractfile("usr/share/haproxy-guard/source/frontend/public/fonts/PublicSans.ttf").read()
                assert font.startswith(b"\x00\x01\x00\x00")
                assert len(font) > 50000


def test_initial_keys_are_unique_and_preserved_on_upgrade(tmp_path):
    spec = importlib.util.spec_from_file_location("init_config", Path(__file__).with_name("init-config.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    env = tmp_path / "control-plane.env"
    env.write_text("HG_ADMIN_KEY=\nHG_DB_PASSWORD=\nHG_WEB_PORT=9090\n")
    module.initialize(env)
    first = env.read_text()
    values = dict(line.split("=", 1) for line in first.splitlines())
    assert len(values["HG_ADMIN_KEY"]) == 64
    assert len(values["HG_DB_PASSWORD"]) == 64
    assert values["HG_ADMIN_KEY"] != values["HG_DB_PASSWORD"]
    assert values["HG_WEB_PORT"] == "9090"
    module.initialize(env)
    assert env.read_text() == first
