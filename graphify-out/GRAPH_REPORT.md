# Graph Report - HaproxyGuard  (2026-11-03)

## Corpus Check
- cluster-only mode — file stats not available

## Summary
- 1432 nodes · 3603 edges · 85 communities (46 shown, 39 thin omitted)
- Extraction: 90% EXTRACTED · 10% INFERRED · 0% AMBIGUOUS · INFERRED: 347 edges (avg confidence: 0.91)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `38b5dd7e`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- Community 0
- Community 1
- Community 2
- Community 3
- Community 4
- Community 5
- Community 6
- Community 7
- Community 8
- Community 9
- Community 10
- Community 11
- Community 12
- Community 13
- Community 14
- Community 15
- Community 18
- Community 19
- Community 20
- Community 21
- Community 22
- Community 23
- Community 24
- Community 25
- Community 26
- Community 27
- Community 28
- Community 29
- Community 30
- Community 31
- Community 32
- Community 33
- Community 34
- Community 35
- Community 36
- Community 37
- Community 38
- Community 39
- Community 40
- Community 42
- Community 46
- Community 48
- Community 49
- Community 50
- Community 56
- Community 60
- Community 61
- Community 62
- Community 63
- Community 64
- Community 66
- Community 67
- Community 68
- Community 69
- Community 70
- Community 71
- Community 72
- Community 73
- Community 74
- Community 75
- Community 76
- Community 77

## God Nodes (most connected - your core abstractions)
1. `HaproxyConfig` - 88 edges
2. `Finding` - 74 edges
3. `rule()` - 66 edges
4. `parse_config()` - 64 edges
5. `MonitoringService` - 38 edges
6. `analyze()` - 36 edges
7. `frontend_like()` - 31 edges
8. `require()` - 28 edges
9. `backend_like()` - 26 edges
10. `ClusterRegistry` - 25 edges

## Surprising Connections (you probably didn't know these)
- `add_missing_timeouts()` --uses--> `Finding`  [INFERRED]
  backend/app/autofix/fixes.py → backend/app/analyzer/registry.py
- `add_redispatch()` --uses--> `Finding`  [INFERRED]
  backend/app/autofix/fixes.py → backend/app/analyzer/registry.py
- `enable_logging()` --uses--> `Finding`  [INFERRED]
  backend/app/autofix/fixes.py → backend/app/analyzer/registry.py
- `pin_tls_min_version()` --uses--> `Finding`  [INFERRED]
  backend/app/autofix/fixes.py → backend/app/analyzer/registry.py
- `remove_forced_legacy_protocol()` --uses--> `Finding`  [INFERRED]
  backend/app/autofix/fixes.py → backend/app/analyzer/registry.py

## Import Cycles
- 3-file cycle: `backend/app/autofix/__init__.py -> backend/app/autofix/engine.py -> backend/app/autofix/fixes.py -> backend/app/autofix/__init__.py`

## Communities (85 total, 39 thin omitted)

### Community 0 - "Community 0"
Cohesion: 0.05
Nodes (95): all_proxies(), backend_like(), defaults_directives(), effective_mode(), Finding, frontend_like(), global_has(), has_directive() (+87 more)

### Community 1 - "Community 1"
Cohesion: 0.16
Nodes (33): analyze(), analyze_config(), cluster_deploy_check(), parse_config(), _ids(), test_all_backup_servers(), test_all_findings_have_category(), test_backend_tls_not_verified() (+25 more)

### Community 2 - "Community 2"
Cohesion: 0.06
Nodes (26): FixEngine, _row_to_version(), add_missing_timeouts(), add_redispatch(), enable_logging(), _insert_into_section(), pin_tls_min_version(), remove_forced_legacy_protocol() (+18 more)

### Community 3 - "Community 3"
Cohesion: 0.09
Nodes (29): ClusterOverview, DeployCheck, DeployCheckInput, DeployInput, Deployment, DeployResult, EnrollInput, EnrollResponse (+21 more)

### Community 4 - "Community 4"
Cohesion: 0.08
Nodes (36): assess_bind(), _opt_str(), _worse(), analyze_pem(), _global_min_ver(), _load_reference(), scan(), CertEntry (+28 more)

### Community 5 - "Community 5"
Cohesion: 0.10
Nodes (36): _admin_protection(), catalog(), _concurrent_conn(), _connection_rate(), ControlDef, EmitParts, _error_rate(), _geo_block() (+28 more)

### Community 6 - "Community 6"
Cohesion: 0.11
Nodes (13): parse_show_info(), parse_show_stat(), StatsClientError, StatsSocketClient, MetricsCollector, _trim_row(), test_client_against_fake_server(), test_client_connection_refused() (+5 more)

### Community 7 - "Community 7"
Cohesion: 0.13
Nodes (18): AuditEntry, Principal, PrincipalCreated, PrincipalInput, AuditLog, has_at_least(), _hash(), PrincipalRegistry (+10 more)

### Community 8 - "Community 8"
Cohesion: 0.13
Nodes (21): analyze_deployment(), _dedupe(), _log_score(), _metric_score(), _risk_level(), _summarize(), analyze_logs(), AssistantReport (+13 more)

### Community 9 - "Community 9"
Cohesion: 0.05
Nodes (39): dependencies, react, react-dom, @xyflow/react, devDependencies, eslint, @eslint/js, eslint-plugin-react-hooks (+31 more)

### Community 10 - "Community 10"
Cohesion: 0.05
Nodes (59): build_payload(), ChannelRegistry, _eligible(), _row_to_channel(), send(), _send_email(), smtp_configured(), AcknowledgeInput (+51 more)

### Community 12 - "Community 12"
Cohesion: 0.10
Nodes (18): agent_heartbeat(), AnalysisResult, assistant_analyze(), AssistantInput, _auth_agent(), CertInput, cluster_rollback(), ConfigInput (+10 more)

### Community 13 - "Community 13"
Cohesion: 0.11
Nodes (19): agent_script(), assistant_status(), cluster_deployments(), cluster_node(), cluster_nodes(), cluster_overview(), fix_rollback(), haproxy_info() (+11 more)

### Community 14 - "Community 14"
Cohesion: 0.07
Nodes (8): test_action_result_survives_failed_heartbeat(), test_docker_exec_helper(), test_docker_mode_functions_exist(), test_heartbeat_url_construction(), test_main_accepts_minimal_env(), test_main_requires_env_vars(), test_systemd_mode_functions_are_assigned(), test_systemd_validate_valid_config()

### Community 15 - "Community 15"
Cohesion: 0.19
Nodes (5): archive(), build(), main(), members(), test_debs_contain_installable_linux_payloads()

### Community 18 - "Community 18"
Cohesion: 0.11
Nodes (19): AnalysisResult, fetchAnalysis(), fetchTopology(), loadLocalConfig(), post(), TopologyGraph, FindingsPanel(), SEVERITY_COLOR (+11 more)

### Community 19 - "Community 19"
Cohesion: 0.43
Nodes (6): applyFixes(), FixProposal, previewFixes(), rollbackFix(), FixBar(), Props

### Community 20 - "Community 20"
Cohesion: 0.20
Nodes (18): agentHeartbeat(), clusterDeploy(), clusterDeployCheck(), clusterEnroll(), clusterRollback(), nodeAction(), NodeCert, postJson() (+10 more)

### Community 21 - "Community 21"
Cohesion: 0.11
Nodes (18): compilerOptions, allowImportingTsExtensions, erasableSyntaxOnly, jsx, lib, module, moduleDetection, moduleResolution (+10 more)

### Community 22 - "Community 22"
Cohesion: 0.13
Nodes (17): ConfigContentRow, ConfigVersionRow, ConfigVersion, DiffResult, SaveVersionInput, VersionContent, _hash(), _parse_id() (+9 more)

### Community 23 - "Community 23"
Cohesion: 0.11
Nodes (17): compilerOptions, allowImportingTsExtensions, erasableSyntaxOnly, lib, module, moduleDetection, moduleResolution, noEmit (+9 more)

### Community 24 - "Community 24"
Cohesion: 0.22
Nodes (16): BALANCES, Bind, BuilderPanel(), defaultSections(), generate(), hasBinds(), hasServers(), HELP (+8 more)

### Community 26 - "Community 26"
Cohesion: 0.15
Nodes (16): alerts_add_channel(), alerts_channels(), alerts_remove_channel(), cluster_deploy(), cluster_node_action(), cluster_remove(), create_principal(), delete_principal() (+8 more)

### Community 27 - "Community 27"
Cohesion: 0.09
Nodes (24): AppliedFix, authHeaders(), CertEntry, CertReference, ChannelSendResult, ClusterDeployment, clusterRemove(), ControlStatus (+16 more)

### Community 28 - "Community 28"
Cohesion: 0.11
Nodes (33): acknowledgeIncident(), addAlertChannel(), addMonitoringSilence(), Alert, AlertChannel, alertChannels(), alertsDispatch(), alertsEvaluate() (+25 more)

### Community 29 - "Community 29"
Cohesion: 0.27
Nodes (5): Base, ClusterNodeRow, migrate(), test_production_migrations_match_orm_and_preserve_existing_node(), verify()

### Community 30 - "Community 30"
Cohesion: 0.11
Nodes (8): agent(), prepare_mapping(), test_bad_mapping_fails_before_certbot(), test_busy_guard_lock_does_not_invoke_certbot_or_mutate_pem(), test_mapping_preserves_exact_custom_target_and_rejects_duplicate(), test_no_renewal_and_matching_material_does_not_reload(), test_renewal_deploys_only_actual_material_and_reports_metadata(), test_unchanged_disk_certificate_can_repair_missed_reload()

### Community 32 - "Community 32"
Cohesion: 0.15
Nodes (8): _action_cert_issue(), _bounded_env_seconds(), _certificate_operation(), CertificateLifecycle, decide(), find_stats_socket(), handle_action(), main()

### Community 33 - "Community 33"
Cohesion: 0.17
Nodes (4): client(), db(), engine(), session_factory()

### Community 34 - "Community 34"
Cohesion: 0.36
Nodes (8): banner(), die(), info(), ok(), port_in_use(), set_env(), install.sh script, warn()

### Community 35 - "Community 35"
Cohesion: 0.15
Nodes (21): _tokenize(), _action_restart(), _action_start(), _action_stop(), _certbot_binary(), _deploy_certificate_pem(), _docker_apply(), _docker_certificate_visible() (+13 more)

### Community 36 - "Community 36"
Cohesion: 0.26
Nodes (11): ClusterNode, clusterNodes(), clusterOverview, ClusterNodesCard(), Dashboard(), NODE_STATUS_COLOR, NODE_SVC_COLOR, Snapshot (+3 more)

### Community 37 - "Community 37"
Cohesion: 0.33
Nodes (8): fetchSecurityCatalog(), GeneratedConfig, generateSecurity(), SecurityCatalog, securityPosture, CATEGORY_COLOR, scoreColor(), SecurityPanel()

### Community 38 - "Community 38"
Cohesion: 0.16
Nodes (9): initialize(), _action_cert_delete(), _action_cert_upload(), _action_config_bundle(), _action_config_get(), _certificate_renewal_mappings(), _is_allowed(), _read_b64() (+1 more)

### Community 39 - "Community 39"
Cohesion: 0.23
Nodes (6): upgrade(), upgrade(), upgrade(), _columns(), downgrade(), upgrade()

### Community 40 - "Community 40"
Cohesion: 0.11
Nodes (11): collect_metrics(), parse_stat_csv(), _stats_raw(), Hook, main(), api(), backend_incident(), heartbeat() (+3 more)

### Community 42 - "Community 42"
Cohesion: 0.25
Nodes (10): analyzeCert(), CertificateInfo, CipherAssessment, scanSsl(), SslReport, CertCard(), CipherRow(), EXPIRY_COLOR (+2 more)

### Community 46 - "Community 46"
Cohesion: 0.19
Nodes (8): available(), narrate(), auto_enroll(), heartbeat(), _http_post(), _load_state(), _parse_labels(), _save_state()

### Community 48 - "Community 48"
Cohesion: 0.17
Nodes (4): close_db(), get_db(), init_db(), lifespan()

### Community 62 - "Community 62"
Cohesion: 0.18
Nodes (7): _action_cert_list(), _certificate_inventory(), _cn_from(), _extract_file_refs(), _inspect_cert(), _inventory_candidate(), parse_cert_openssl()

### Community 63 - "Community 63"
Cohesion: 0.31
Nodes (8): assistantAnalyze(), AssistantReport, assistantStatus(), RootCause, AssistantPanel(), CauseRow(), RISK_COLOR, SEV_COLOR

### Community 64 - "Community 64"
Cohesion: 0.24
Nodes (4): config_hash(), _pem_leaf_fingerprint(), _resolve_verify_addresses(), _verify_served_certificate()

### Community 66 - "Community 66"
Cohesion: 0.39
Nodes (7): ConfigVersion, listVersions(), restoreVersion(), saveVersion(), versionDiff(), Props, VersionsPanel()

### Community 67 - "Community 67"
Cohesion: 0.33
Nodes (3): get_audit(), versions_list(), versions_save()

### Community 69 - "Community 69"
Cohesion: 0.40
Nodes (3): fix_apply(), fix_preview(), FixInput

### Community 70 - "Community 70"
Cohesion: 0.50
Nodes (3): alerts_dispatch(), alerts_evaluate(), _evaluate_alerts()

## Knowledge Gaps
- **5 isolated node(s):** `haproxy-guard`, `@types/node`, `@types/react`, `@types/react-dom`, `typescript`
  These have ≤1 connection - possible missing edges. (Counts symbols only; 437 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **39 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `HaproxyConfig` connect `Community 0` to `Community 1`, `Community 4`, `Community 5`, `Community 12`, `Community 13`?**
  _High betweenness centrality (0.074) - this node is a cross-community bridge._
- **Are the 69 inferred relationships involving `HaproxyConfig` (e.g. with `all_proxies()` and `analyze()`) actually correct?**
  _`HaproxyConfig` has 69 INFERRED edges - model-reasoned connections that need verification._
- **What connects `haproxy-guard`, `@types/node`, `@types/react` to the rest of the system?**
  _5 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `Community 0` be split into smaller, more focused modules?**
  _Cohesion score 0.05040792540792541 - nodes in this community are weakly interconnected._
- **Why does `parse_config()` connect `Community 1` to `Community 0`, `Community 2`, `Community 3`, `Community 35`, `Community 5`, `Community 4`, `Community 8`, `Community 10`, `Community 12`, `Community 13`?**
  _High betweenness centrality (0.052) - this node is a cross-community bridge._
- **Are the 60 inferred relationships involving `Finding` (e.g. with `bare_httpchk()` and `deprecated_directives()`) actually correct?**
  _`Finding` has 60 INFERRED edges - model-reasoned connections that need verification._
- **Should `Community 2` be split into smaller, more focused modules?**
  _Cohesion score 0.05970149253731343 - nodes in this community are weakly interconnected._