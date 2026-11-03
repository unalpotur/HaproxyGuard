"""Certificate lifecycle regressions: all Certbot, openssl and TLS I/O is mocked."""
import importlib.util
import json
import os
import stat
from pathlib import Path
from unittest.mock import Mock, MagicMock

import pytest


@pytest.fixture
def agent(tmp_path, monkeypatch):
    source = Path(__file__).resolve().parents[2] / "scripts/haproxy_guard_agent.py"
    spec = importlib.util.spec_from_file_location("certificate_test_agent", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "_STATE_FILE", str(tmp_path / "state" / "identity.json"))
    monkeypatch.setattr(module, "_MODE", "systemd")
    monkeypatch.setattr(module, "_is_allowed", lambda value: Path(value).resolve().is_relative_to(tmp_path))
    cfg = tmp_path / "haproxy.cfg"
    cfg.write_text("frontend web\n bind :443 ssl crt /etc/haproxy/certs/site.pem\n")
    monkeypatch.setenv("HAPROXY_CFG", str(cfg))
    monkeypatch.setenv("CERT_DIR", str(tmp_path / "certs"))
    monkeypatch.delenv("CERT_AUTO_RENEW", raising=False)
    monkeypatch.setattr(module, "_run", Mock(return_value=(0, "PUBLIC KEY")))
    monkeypatch.setattr(module, "validate_fn", Mock(return_value=(True, "valid")))
    monkeypatch.setattr(module, "_reload_certificates", Mock(return_value=(True, "reloaded")))
    module._real_verify_served_certificate = module._verify_served_certificate
    monkeypatch.setattr(module, "_verify_served_certificate", Mock(return_value=(True, "not_configured")))
    return module


def prepare_mapping(agent, tmp_path, monkeypatch, *, target_name="custom-customer-name.pem"):
    target = tmp_path / "certs" / target_name
    target.parent.mkdir(exist_ok=True)
    target.write_text("OLD PEM")
    mapping = {"lineage": "example.com-0002", "pem_path": str(target)}
    config = tmp_path / "renewals.json"
    config.write_text(json.dumps({"certificates": [mapping]}))
    monkeypatch.setenv("CERT_RENEW_CONFIG", str(config))
    live = tmp_path / "letsencrypt" / mapping["lineage"]
    live.mkdir(parents=True)
    (live / "fullchain.pem").write_text("OLD CHAIN")
    (live / "privkey.pem").write_text("KEY")
    monkeypatch.setenv("CERTBOT_LIVE_DIR", str(live.parent))
    monkeypatch.setattr(agent, "_certbot_binary", lambda: "mock-certbot")
    monkeypatch.setenv("CERT_AUTO_RENEW", "1")
    return target, mapping, live


def test_disabled_renewal_never_runs_certbot(agent, monkeypatch):
    find = Mock()
    monkeypatch.setattr(agent, "_certbot_binary", find)
    lifecycle = agent.CertificateLifecycle()
    lifecycle.renew_once()
    find.assert_not_called()
    agent._run.assert_not_called()
    assert lifecycle.snapshot()["certificate_renewal"]["enabled"] is False


def test_mapping_preserves_exact_custom_target_and_rejects_duplicate(agent, tmp_path, monkeypatch):
    target, mapping, _ = prepare_mapping(agent, tmp_path, monkeypatch)
    assert agent._certificate_renewal_mappings() == [mapping]
    Path(os.environ["CERT_RENEW_CONFIG"]).write_text(json.dumps({"certificates": [mapping, mapping]}))
    with pytest.raises(ValueError, match="duplicate"):
        agent._certificate_renewal_mappings()
    assert target.read_text() == "OLD PEM"


def test_bad_mapping_fails_before_certbot(agent, tmp_path, monkeypatch):
    prepare_mapping(agent, tmp_path, monkeypatch)
    Path(os.environ["CERT_RENEW_CONFIG"]).write_text(json.dumps({"certificates": [{
        "lineage": "../../bad", "pem_path": str(tmp_path / "certs/a.pem")}] }))
    lifecycle = agent.CertificateLifecycle()
    lifecycle.renew_once()
    agent._run.assert_not_called()
    assert "invalid Certbot lineage" in lifecycle.snapshot()["certificate_renewal"]["last_error"]


def test_pem_validation_failure_keeps_original_material(agent, tmp_path, monkeypatch):
    target = tmp_path / "cert.pem"
    target.write_text("OLD PEM")
    monkeypatch.setattr(agent, "_run", Mock(side_effect=[(0, "CERT KEY"), (0, "WRONG KEY"), (0, "")]))
    ok, message, verification = agent._deploy_certificate_pem(str(target), "NEW PEM")
    assert not ok
    assert "mismatched" in message
    assert target.read_text() == "OLD PEM"
    agent.validate_fn.assert_not_called()
    agent._reload_certificates.assert_not_called()
    assert verification == "not_configured"


@pytest.mark.parametrize("failure", ["validation", "reload", "verification"])
def test_deployment_failure_restores_pem_permissions_and_reloads_old(agent, tmp_path, monkeypatch, failure):
    target = tmp_path / "cert.pem"
    target.write_text("OLD PEM")
    os.chmod(target, 0o640)
    original_mode = stat.S_IMODE(target.stat().st_mode)
    if failure == "validation":
        agent.validate_fn.return_value = (False, "bad config")
    elif failure == "reload":
        agent._reload_certificates.side_effect = [(False, "reload failed"), (True, "old restored")]
    else:
        agent._verify_served_certificate.return_value = (False, "wrong served fingerprint")
    ok, message, verification = agent._deploy_certificate_pem(str(target), "NEW PEM", {"verify_host": "node.test"})
    assert not ok
    assert target.read_text() == "OLD PEM"
    assert stat.S_IMODE(target.stat().st_mode) == original_mode
    assert Path(str(target) + ".guard.bak").read_text() == "OLD PEM"
    assert agent._reload_certificates.call_count == (1 if failure == "validation" else 2)
    assert verification == ("failed" if failure == "verification" else "not_configured")


def test_success_requires_full_config_validation_before_reload(agent, tmp_path):
    target = tmp_path / "cert.pem"
    target.write_text("OLD PEM")
    seen = []

    def validate(content):
        seen.append("validate")
        assert "frontend web" in content
        assert target.read_text() == "NEW PEM"
        return True, "valid"

    def reload():
        seen.append("reload")
        return True, "reloaded"

    agent.validate_fn.side_effect = validate
    agent._reload_certificates.side_effect = reload
    ok, _, verification = agent._deploy_certificate_pem(str(target), "NEW PEM")
    assert ok
    assert seen == ["validate", "reload"]
    assert verification == "not_configured"


def test_docker_certificate_requires_visible_bind_mount(agent, tmp_path, monkeypatch):
    target = tmp_path / "cert.pem"
    target.write_text("OLD PEM")
    monkeypatch.setattr(agent, "_MODE", "docker")
    monkeypatch.setattr(agent, "_docker_certificate_visible", lambda path: False)
    ok, message, _ = agent._deploy_certificate_pem(str(target), "NEW PEM")
    assert not ok and "not bind-mounted" in message
    assert target.read_text() == "OLD PEM"


def test_renewal_deploys_only_actual_material_and_reports_metadata(agent, tmp_path, monkeypatch):
    target, mapping, live = prepare_mapping(agent, tmp_path, monkeypatch)
    deploy = Mock(return_value=(True, "deployed", "verified"))
    monkeypatch.setattr(agent, "_deploy_certificate_pem", deploy)

    def run(command, **kwargs):
        assert command[:2] == ["mock-certbot", "renew"]
        assert command[command.index("--cert-name") + 1] == mapping["lineage"]
        (live / "fullchain.pem").write_text("NEW CHAIN")
        return 0, "renewed"

    agent._run.side_effect = run
    lifecycle = agent.CertificateLifecycle()
    lifecycle.renew_once()
    deploy.assert_called_once_with(str(target), "NEW CHAIN\nKEY", mapping)
    summary = lifecycle.snapshot()["certificate_renewal"]
    assert summary["last_error"] is None
    assert summary["last_success"] is not None
    assert summary["results"][0]["renewed"] is True
    assert summary["results"][0]["verification"] == "verified"
    assert "KEY" not in json.dumps(summary)


def test_no_renewal_and_matching_material_does_not_reload(agent, tmp_path, monkeypatch):
    target, _, _ = prepare_mapping(agent, tmp_path, monkeypatch)
    target.write_text("OLD CHAIN\nKEY")
    deploy = Mock()
    monkeypatch.setattr(agent, "_deploy_certificate_pem", deploy)
    agent._run.return_value = (0, "not due")
    lifecycle = agent.CertificateLifecycle()
    lifecycle.renew_once()
    deploy.assert_not_called()
    item = lifecycle.snapshot()["certificate_renewal"]["results"][0]
    assert item["ok"] and not item["renewed"] and not item["deployed"]
    assert item["verification"] == "not_configured"


def test_busy_guard_lock_does_not_invoke_certbot_or_mutate_pem(agent, tmp_path, monkeypatch):
    target, _, _ = prepare_mapping(agent, tmp_path, monkeypatch)
    agent._CERT_OPERATION_LOCK.acquire()
    try:
        lifecycle = agent.CertificateLifecycle()
        lifecycle.renew_once()
    finally:
        agent._CERT_OPERATION_LOCK.release()
    agent._run.assert_not_called()
    assert target.read_text() == "OLD PEM"
    assert "in progress" in lifecycle.snapshot()["certificate_renewal"]["last_error"]


def test_inventory_is_cached_and_keeps_last_good_timestamp_on_failure(agent, monkeypatch):
    metadata = [{"path": "/etc/haproxy/certs/site.pem", "subject_cn": "example.com",
                 "not_after": "2026-12-01", "days_remaining": 28, "sans": ["example.com"]}]
    collect = Mock(side_effect=[(metadata, None), ([], "cannot read certificate")])
    monkeypatch.setattr(agent, "_certificate_inventory", collect)
    lifecycle = agent.CertificateLifecycle()
    lifecycle.refresh_inventory()
    snapshot = lifecycle.snapshot()
    assert isinstance(snapshot["certificate_inventory_at"], float)
    assert snapshot["certificate_inventory_error"] is None
    for _ in range(5):
        assert lifecycle.snapshot()["certificates"] == metadata
    assert collect.call_count == 1
    lifecycle.refresh_inventory()
    failed = lifecycle.snapshot()
    assert failed["certificates"] == metadata
    assert failed["certificate_inventory_at"] == snapshot["certificate_inventory_at"]
    assert failed["certificate_inventory_error"] == "cannot read certificate"


def test_manual_issue_rejects_string_boolean_before_certbot(agent, monkeypatch):
    monkeypatch.setattr(agent, "_certbot_binary", lambda: "mock-certbot")
    ok, message = agent._action_cert_issue({"domains": "example.com", "email": "ops@example.com", "dry_run": "false"})
    assert not ok and "JSON booleans" in message
    agent._run.assert_not_called()


def test_served_fingerprint_verification_uses_tls_identity_and_exact_leaf(agent, monkeypatch):
    der = b"test-leaf-certificate"
    pem = agent.ssl.DER_cert_to_PEM_cert(der)
    connection = MagicMock()
    context = MagicMock()
    context.wrap_socket.return_value.__enter__.return_value.getpeercert.return_value = der
    monkeypatch.setattr(agent.ssl, "create_default_context", lambda: context)
    addresses = [(agent.socket.AF_INET, agent.socket.SOCK_STREAM, 0, "", ("127.0.0.1", 8443))]
    resolver = Mock(return_value=addresses)
    monkeypatch.setattr(agent, "_resolve_verify_addresses", resolver)
    socket_factory = Mock(return_value=connection)
    monkeypatch.setattr(agent.socket, "socket", socket_factory)
    ok, status = agent._real_verify_served_certificate({"verify_host": "127.0.0.1", "server_name": "site.test", "verify_port": 8443}, pem)
    assert ok and status == "verified"
    assert context.wrap_socket.call_args.kwargs["server_hostname"] == "site.test"
    resolver.assert_called_once_with("127.0.0.1", 8443)
    socket_factory.assert_called_once_with(agent.socket.AF_INET, agent.socket.SOCK_STREAM, 0)
    connection.__enter__.return_value.settimeout.assert_called_once_with(5)
    connection.__enter__.return_value.connect.assert_called_once_with(("127.0.0.1", 8443))


def test_no_endpoint_never_claims_served_certificate_verification(agent, monkeypatch):
    connection = Mock()
    monkeypatch.setattr(agent, "_resolve_verify_addresses", connection)
    assert agent._real_verify_served_certificate({}, "not evaluated") == (True, "not_configured")
    connection.assert_not_called()


def test_verification_dns_lookup_is_bounded(agent, monkeypatch):
    # Do not execute a real resolver or wait for the timeout in this regression.
    monkeypatch.setattr(agent.threading, "Thread", MagicMock())
    result = MagicMock()
    result.get.side_effect = agent.queue.Empty
    monkeypatch.setattr(agent.queue, "Queue", Mock(return_value=result))
    with pytest.raises(OSError, match="DNS lookup timed out"):
        agent._resolve_verify_addresses("unresolved.invalid", 443)
    result.get.assert_called_once_with(timeout=5)


def test_inventory_preserves_exact_certificate_expiry(agent, tmp_path, monkeypatch):
    cert_dir = tmp_path / "certs"
    cert_dir.mkdir()
    cert = cert_dir / "site.pem"
    cert.write_text("certificate placeholder only; inspection mocked")
    monkeypatch.setattr(agent.shutil, "which", lambda binary: binary)
    monkeypatch.setattr(agent, "_inspect_cert", Mock(return_value={
        "path": str(cert), "subject_cn": "site.test", "issuer_cn": "issuer",
        "not_after": "2026-12-01", "not_after_full": "2026-12-01T19:24:59+00:00",
        "days_remaining": 28, "sans": ["site.test"],
    }))
    metadata, error = agent._certificate_inventory()
    assert error is None
    assert metadata[0]["not_after"] == "2026-12-01T19:24:59+00:00"


def test_inventory_does_not_treat_backup_or_key_files_as_live_certificates(agent, tmp_path, monkeypatch):
    certs = tmp_path / "certs"
    certs.mkdir()
    (certs / "site.pem").write_text("public metadata inspected via openssl")
    (certs / "site.pem.guard.bak").write_text("expired old certificate")
    (certs / "site.key").write_text("key bytes never inspected or exported")
    cfg = Path(os.environ["HAPROXY_CFG"])
    cfg.write_text("global\n")
    monkeypatch.setattr(agent.shutil, "which", lambda name: "mock-openssl")
    inspect = Mock(return_value={"path": str(certs / "site.pem"), "subject_cn": "site.test",
                                 "issuer_cn": "issuer", "not_after": "2026-12-01", "days_remaining": 28,
                                 "sans": ["site.test"]})
    monkeypatch.setattr(agent, "_inspect_cert", inspect)
    metadata, error = agent._certificate_inventory()
    assert error is None
    assert len(metadata) == 1
    assert inspect.call_count == 1
    assert "key bytes" not in json.dumps(metadata)


def test_unchanged_disk_certificate_can_repair_missed_reload(agent, tmp_path, monkeypatch):
    target, mapping, _ = prepare_mapping(agent, tmp_path, monkeypatch)
    target.write_text("OLD CHAIN\nKEY")
    mapping["verify_host"] = "site.test"
    Path(os.environ["CERT_RENEW_CONFIG"]).write_text(json.dumps({"certificates": [mapping]}))
    agent._verify_served_certificate.return_value = (False, "different served leaf")
    deploy = Mock(return_value=(True, "reloaded", "verified"))
    monkeypatch.setattr(agent, "_deploy_certificate_pem", deploy)
    agent._run.return_value = (0, "not due")
    lifecycle = agent.CertificateLifecycle()
    lifecycle.renew_once()
    deploy.assert_called_once()
    assert lifecycle.snapshot()["certificate_renewal"]["results"][0]["verification"] == "verified"
