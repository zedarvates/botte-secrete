#!/usr/bin/env python3
"""Run every Botte Secrète test suite and report a single total.

    python scripts/run_tests.py                  # all suites
    python scripts/run_tests.py --changed         # only suites for changed files
    python scripts/run_tests.py -q                # quiet: one line per suite (detail on failure)
    python scripts/run_tests.py --changed -q      # both

Cross-platform: forces UTF-8 + PYTHONPATH for child processes, so it works on a
default Windows console too. Exit code is non-zero if any suite fails.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from skills.atomic_json import write_json

# Test traffic must never inflate the user's production grounding ledger.
os.environ.setdefault("BOTTE_NN_AUTO_LABELS", "0")

# (label, command, module_prefix) — the e2e script + every module's test_<module>.
# The third field lists file or directory inputs used for --changed matching.
SUITES = [
    ("cardinal", [sys.executable, "-m", "skills.cardinal.test_cardinal"], "skills/cardinal/"),
    ("report_effects", [sys.executable, "-m", "skills.report.test_effects"], "skills/report/"),
    ("prefix_effects", [sys.executable, "-m", "skills.prefix_pruner.test_prefix_effects"], "skills/prefix_"),
    ("e2e", [sys.executable, "skills/test_e2e.py"], ""),
    ("clarification", [sys.executable, "-m", "skills.clarification.test_clarification"], (
        "skills/clarification/", "skills/mousquetaires/prompts/athos.md",
        "skills/mousquetaires/prompts/aramis.md", "skills/cardinal/prompts/rochefort.md",
    )),
    ("completion_proof", [sys.executable, "-m", "skills.completion_proof.test_completion_proof"], "skills/completion_proof/"),
    ("completion_verify", [sys.executable, "-m", "skills.completion_proof.test_verify"], "skills/completion_proof/"),
    ("factory_assurance", [sys.executable, "-m", "skills.factory_assurance.test_factory_assurance"], "skills/factory_assurance/"),
    ("factory_integrations", [sys.executable, "-m", "skills.factory_assurance.test_integrations"], (
        "skills/factory_assurance/", "skills/capabilities/",
    )),
    ("factory_roles", [sys.executable, "-m", "skills.factory_assurance.test_roles"], "skills/factory_assurance/"),
    ("private_holdout", [sys.executable, "-m", "skills.factory_assurance.test_private_holdout"], "skills/factory_assurance/"),
    ("factory_boundaries", [sys.executable, "-m", "skills.factory_assurance.test_boundaries"], (
        "skills/factory_assurance/", "skills/capabilities/",
    )),
    ("runner_exit_verdict", [sys.executable, "scripts/test_runner_exit_verdict.py"], "scripts/"),
    ("readme_runner", [sys.executable, "scripts/test_readme_runner_contract.py"], "scripts/"),
    ("odin_codex_queue", [sys.executable, "scripts/test_odin_codex_queue.py"], (
        "scripts/odin_queue/", "scripts/odin_codex_queue.py", "scripts/test_odin_codex_queue.py",
    )),
    ("response_cache_exact", [sys.executable, "-m", "skills.response_cache.test_exact"], "skills/response_cache/"),
    ("response_cache_lifecycle", [sys.executable, "-m", "skills.response_cache.test_lifecycle"], "skills/response_cache/"),
    ("universal_compressor", [sys.executable, "-m", "skills.universal_compressor.test_universal_compressor"], "skills/universal_compressor/"),
    ("compression_benchmark", [sys.executable, "-m", "skills.universal_compressor.test_benchmark"], "skills/universal_compressor/"),
    ("caveman", [sys.executable, "-m", "skills.caveman.test_caveman"], "skills/caveman/"),
    ("loop_cost_reporting", [sys.executable, "-m", "skills.loop_optimizer.test_cost_reporting"], "skills/loop_optimizer/"),
    ("rsi_graph", [sys.executable, "-m", "skills.rsi_graph.test_runner"], (
        "skills/rsi_graph/", "skills/cli.py", "docs/schemas/rsi-graph-v1.schema.json",
    )),
    ("cli_router", [sys.executable, "-m", "skills.test_cli"], "skills/"),
    ("llm_backends", [sys.executable, "-m", "skills.llm_backends.test_llm_backends"], "skills/llm_backends/"),
    ("adaptive_runtime", [sys.executable, "-m", "skills.llm_backends.test_runtime"], "skills/llm_backends/"),
    ("runtime_acceptance", [sys.executable, "-m", "skills.llm_backends.test_acceptance"], "skills/llm_backends/"),
    ("directives_audit", [sys.executable, "-m", "skills.directives_audit.test_directives_audit"], "skills/directives_audit/"),
    ("committed_rules", [sys.executable, "-m", "skills.directives_audit.test_rules"], (
        "skills/directives_audit/", ".botte/rules.json", ".botte/rsi-rules.md", "scripts/check_committed_rules.py",
    )),
    ("auto_router", [sys.executable, "-m", "skills.auto_router.test_auto_router"], "skills/auto_router/"),
    ("router_outcome", [sys.executable, "-m", "skills.auto_router.test_outcome_adapter"], "skills/auto_router/"),
    ("routing_effects", [sys.executable, "-m", "skills.auto_router.test_routing_effects"], "skills/"),
    ("skill_finder", [sys.executable, "-m", "skills.skill_finder.test_skill_finder"], "skills/skill_finder/"),
    ("skill_review", [sys.executable, "-m", "skills.skill_finder.test_review"], "skills/skill_finder/"),
    ("selection_acceptance", [sys.executable, "-m", "scripts.test_skill_selection_benchmark"], "scripts/"),
    ("project_profiler", [sys.executable, "-m", "skills.skill_project_optimizer.test_profiler"], "skills/skill_project_optimizer/"),
    ("bootstrap", [sys.executable, "-m", "skills.bootstrap.test_bootstrap"], "skills/bootstrap/"),
    ("codex_distribution", [sys.executable, "-m", "skills.plugins.test_distribution"], (
        "plugins/botte-secrete/", ".agents/plugins/marketplace.json", "pyproject.toml",
        "skills/__init__.py", "skills/llm_mcp/", "skills/plugins/", "LICENSE",
        "scripts/run_tests.py", "scripts/test_runner_exit_verdict.py",
    )),
    ("infra_advisor", [sys.executable, "-m", "skills.infra_advisor.test_infra_advisor"], (
        "skills/infra_advisor/", "skills/checkup/mcp.py",
    )),
    ("prompt_improver", [sys.executable, "-m", "skills.prompt_improver.test_prompt_improver"], "skills/prompt_improver/"),
    ("metrics", [sys.executable, "-m", "skills.metrics.test_metrics"], "skills/metrics/"),
    ("preflight", [sys.executable, "-m", "skills.preflight.test_preflight"], "skills/preflight/"),
    ("portfolio_sync", [sys.executable, "-m", "skills.portfolio_sync.test_cli_contract"], "skills/portfolio_sync/"),
    ("parcimonia", [sys.executable, "-m", "skills.preflight.test_parcimonia"], (
        "skills/preflight/", "skills/llm_mcp/server.py", "skills/llm_mcp/test_assessment_tools.py",
        "skills/conductor/preferences.py", "skills/conductor/test_preferences.py",
        "skills/conductor/cli.py", "skills/llm_mcp/test_plan_preferences.py",
        "skills/conductor/selection.py", "skills/conductor/test_selection.py",
        "skills/conductor/handoff.py", "skills/conductor/test_handoff.py",
        "skills/llm_mcp/test_plan_selection.py",
        "skills/conductor/recipes.py", "skills/conductor/test_recipes.py",
        "skills/llm_mcp/test_plan_recipes.py",
        "scripts/plan_validation_pilot.py", "scripts/test_plan_validation_pilot.py",
        "skills/conductor/uncertainty.py", "skills/conductor/test_uncertainty.py",
        "skills/conductor/measurement.py", "skills/conductor/test_measurement.py",
        "skills/llm_mcp/test_plan_uncertainty.py",
        "skills/conductor/replanning.py", "skills/conductor/test_replanning.py",
        "skills/llm_mcp/test_plan_replanning.py",
        "scripts/plan_replanning_pilot.py", "scripts/test_plan_replanning_pilot.py",
        "skills/conductor/synergies.py", "skills/conductor/test_synergies.py",
        "skills/llm_mcp/test_plan_synergies.py",
        "scripts/plan_synergy_pilot.py", "scripts/test_plan_synergy_pilot.py",
        "skills/skill_finder/", "skills/context_budget/", "scripts/run_tests.py",
    )),
    ("checkup", [sys.executable, "-m", "skills.checkup.test_checkup"], (
        "skills/checkup/", "skills/infra_advisor/", "skills/plugins/installer.py",
    )),
    ("ingest", [sys.executable, "-m", "skills.ingest.test_ingest"], "skills/ingest/"),
    ("docgen", [sys.executable, "-m", "skills.docgen.test_docgen"], "skills/docgen/"),
    ("app_test", [sys.executable, "-m", "skills.app_test.test_app_test"], "skills/app_test/"),
    ("verification_workbench", [sys.executable, "-m", "skills.app_test.test_workbench"], (
        "skills/app_test/", "skills/preflight/conformance.py", "skills/preflight/test_conformance.py",
        "skills/memory_hub/",
        "skills/cli.py", "scripts/run_tests.py", "scripts/test_runner_exit_verdict.py",
    )),
    ("capabilities", [sys.executable, "-m", "skills.capabilities.test_capabilities"], "skills/capabilities/"),
    ("capability_effects", [sys.executable, "-m", "skills.capabilities.test_effects"], "skills/capabilities/"),
    ("cluster", [sys.executable, "-m", "skills.cluster.test_cluster"], "skills/cluster/"),
    ("conductor", [sys.executable, "-m", "skills.conductor.test_conductor"], "skills/conductor/"),
    ("conductor_effects", [sys.executable, "-m", "skills.conductor.test_effects"], "skills/conductor/"),
    ("verified_runs", [sys.executable, "-m", "skills.conductor.test_verified"], "skills/conductor/"),
    ("verified_pilots", [sys.executable, "-m", "skills.conductor.test_verified_pilots"], "skills/conductor/"),

    ("effects_review", [sys.executable, "-m", "skills.conductor.test_review"], "skills/"),
    ("effect_details", [sys.executable, "-m", "skills.capabilities.test_details"], "skills/"),
    ("effect_evidence", [sys.executable, "-m", "skills.capabilities.test_evidence"], "skills/"),
    ("effects_operations", [sys.executable, "-m", "skills.capabilities.test_effects_operations"], "skills/capabilities/"),
    ("effect_observations", [sys.executable, "-m", "skills.conductor.test_observations"], "skills/conductor/"),
    ("network_observations", [sys.executable, "-m", "skills.conductor.test_network_observations"], "skills/conductor/"),
    ("control_loop", [sys.executable, "-m", "skills.control_loop.test_control_loop"], "skills/control_loop/"),
    ("control_effects", [sys.executable, "-m", "skills.control_loop.test_effects"], "skills/"),
    ("report", [sys.executable, "-m", "skills.report.test_report"], "skills/report/"),
    ("cost_estimator", [sys.executable, "-m", "skills.cost_estimator.test_cost_estimator"], "skills/cost_estimator/"),
    ("trends", [sys.executable, "-m", "skills.trends.test_trends"], "skills/trends/"),
    ("dashboard", [sys.executable, "-m", "skills.dashboard.test_dashboard"], "skills/dashboard/"),
    ("quality_dashboard", [sys.executable, "-m", "skills.dashboard.test_quality_compass"], "skills/dashboard/"),
    ("fallow_scanner", [sys.executable, "-m", "skills.fallow_like.test_scanner"], "skills/fallow_like/"),
    ("file_duplicates", [sys.executable, "-m", "skills.fallow_like.test_file_duplicates"], "skills/fallow_like/"),
    ("local_links", [sys.executable, "-m", "skills.fallow_like.test_local_links"], (
        "skills/fallow_like/", "scripts/check_docs_links.py",
    )),
    ("local_links_integration", [sys.executable, "-m", "skills.llm_mcp.test_local_links"], (
        "skills/fallow_like/", "skills/preflight/assessment.py", "skills/llm_mcp/", "scripts/check_docs_links.py",
    )),
    ("file_duplicates_integration", [sys.executable, "-m", "skills.llm_mcp.test_file_duplicates"], (
        "skills/fallow_like/", "skills/preflight/assessment.py", "skills/llm_mcp/",
    )),
    ("dead_code", [sys.executable, "-m", "skills.fallow_like.test_dead_code"], "skills/fallow_like/"),
    ("taint", [sys.executable, "-m", "skills.fallow_like.test_taint"], "skills/fallow_like/"),
    ("docs_steward", [sys.executable, "-m", "skills.docs_steward.test_docs_steward"], "skills/docs_steward/"),
    ("context_budget", [sys.executable, "-m", "skills.context_budget.test_context_budget"], "skills/context_budget/"),
    ("context_effects", [sys.executable, "-m", "skills.context_budget.test_effects"], "skills/context_budget/"),
    ("nlp_deterministic", [sys.executable, "-m", "skills.nlp_deterministic.test_nlp_deterministic"], "skills/nlp_deterministic/"),
    ("solvers", [sys.executable, "-m", "skills.solvers.test_solvers"], "skills/solvers/"),
    ("statistics", [sys.executable, "-m", "skills.solvers.test_statistics"], "skills/solvers/"),
    ("statistics_integration", [sys.executable, "-m", "skills.llm_mcp.test_statistics"], (
        "skills/solvers/", "skills/preflight/assessment.py", "skills/llm_mcp/",
    )),
    ("cwe_kb", [sys.executable, "-m", "skills.cwe_kb.test_cwe_kb"], "skills/cwe_kb/"),
    ("botte_nn", [sys.executable, "-m", "skills.botte_nn.test_botte_nn"], "skills/botte_nn/"),
    ("features", [sys.executable, "-m", "skills.botte_nn.test_features"], "skills/botte_nn/"),
    ("error_provenance", [sys.executable, "-m", "skills.botte_nn.test_error_classifier_provenance"], "skills/botte_nn/"),
    ("compressibility_provenance", [sys.executable, "-m", "skills.botte_nn.test_compressibility_provenance"], "skills/botte_nn/"),
    ("auto_labels", [sys.executable, "-m", "skills.botte_nn.test_auto_labels"], "skills/botte_nn/"),
    ("nn_candidates", [sys.executable, "-m", "skills.botte_nn.test_active_learning_candidates"], "skills/botte_nn/"),
    ("meta_harness", [sys.executable, "-m", "skills.meta_harness.test_meta_harness"], "skills/meta_harness/"),
    ("safe_exit", [sys.executable, "-m", "skills.safe_exit.test_safe_exit"], "skills/safe_exit/"),
    ("safe_exit_integration", [sys.executable, "-m", "skills.meta_harness.test_safe_exit_integration"], (
        "skills/meta_harness/", "skills/safe_exit/",
    )),
    ("auto_memory", [sys.executable, "-m", "skills.auto_memory.test_auto_memory"], "skills/auto_memory/"),
    ("local_harness", [sys.executable, "-m", "skills.local_harness.test_verifier"], "skills/local_harness/"),
    ("harness_executor", [sys.executable, "-m", "skills.local_harness.test_executor"], "skills/local_harness/"),
    ("harness_bench", [sys.executable, "-m", "skills.local_harness.test_bench"], "skills/local_harness/"),
    ("worker_benchmark", [sys.executable, "-m", "skills.local_harness.test_worker_benchmark"], "skills/local_harness/"),
    ("execution_contracts", [sys.executable, "-m", "skills.execution_harness.test_execution_harness"], (
        "skills/execution_harness/", "skills/trajectory/", "skills/memory_hub/",
    )),
    ("needle2_advisory", [sys.executable, "-m", "skills.tool_router.test_runner"], (
        "skills/tool_router/", "skills/memory_hub/shared_contract.py", "skills/cli.py",
        "docs/validation/needle2-study-validation-v1.json",
        "docs/validation/needle2-study-protocol-v1.json",
    )),
    ("migration_audit", [sys.executable, "-m", "skills.migration_audit.test_migration_audit"], "skills/migration_audit/"),
    ("memory_quarantine", [sys.executable, "-m", "skills.memory_hub.test_quarantine"], "skills/memory_hub/"),
    ("action_memory", [sys.executable, "-m", "skills.memory_hub.test_action_memory"], "skills/memory_hub/"),
    ("action_memory_pilot", [sys.executable, "-m", "scripts.test_action_memory_pilot"], "scripts/"),
    ("calibration", [sys.executable, "-m", "skills.botte_nn.test_calibration"], "skills/botte_nn/"),
    ("audit_dag", [sys.executable, "-m", "skills.audit_dag.test_audit_dag"], "skills/audit_dag/"),
    ("nn_audit", [sys.executable, "-m", "skills.nn_audit.test_nn_audit"], "skills/nn_audit/"),
    ("hf_provenance", [sys.executable, "-m", "skills.hf_provenance.test_hf_provenance"], "skills/hf_provenance/"),
    ("security_scanner", [sys.executable, "-m", "skills.security_scanner.test_security_scanner"], "skills/security_scanner/"),
    ("code_context_batch", [sys.executable, "-m", "skills.fast_context.test_batch"], (
        "skills/fast_context/", "skills/cli.py")),
    ("code_context_workflow", [sys.executable, "-m", "skills.fast_context.test_workflow"], (
        "skills/fast_context/", "skills/cli.py")),
    ("fast_context", [sys.executable, "-m", "skills.fast_context.test_fast_context"], "skills/fast_context/"),
    ("code_symbols", [sys.executable, "-m", "skills.fast_context.test_symbols"], "skills/fast_context/"),
    ("context_profiler", [sys.executable, "-m", "skills.context_profiler.test_context_profiler"], "skills/context_profiler/"),
    ("lazy_tool_budgets", [sys.executable, "-m", "skills.llm_mcp.test_lazy_budget"], "skills/llm_mcp/"),
    ("lazy_tools", [sys.executable, "-m", "skills.llm_mcp.test_lazy"], "skills/llm_mcp/"),
    ("loop_stats", [sys.executable, "-m", "skills.llm_mcp.test_loop_stats"], "skills/llm_mcp/"),
    ("events", [sys.executable, "-m", "skills.events.test_events"], "skills/events/"),
    ("quality_compass", [sys.executable, "-m", "skills.trajectory.test_quality"], "skills/trajectory/"),
    ("quality_outcomes", [sys.executable, "-m", "skills.trajectory.test_outcome"], "skills/trajectory/"),
    ("agent_run_manifests", [sys.executable, "-m", "skills.trajectory.test_agent_run"], "skills/trajectory/"),
    ("ci_outcomes", [sys.executable, "-m", "skills.trajectory.test_ci"], "skills/trajectory/"),
    ("task_quality_status", [sys.executable, "-m", "skills.trajectory.test_task_status"], "skills/trajectory/"),
    ("quality_routing_benchmark", [sys.executable, "-m", "skills.trajectory.test_benchmark"], "skills/trajectory/"),
    ("asset_quality", [sys.executable, "-m", "skills.asset_quality.test_asset_quality"], "skills/asset_quality/"),
    ("demo", [sys.executable, "-m", "skills.demo.test_demo"], "skills/demo/"),
    ("approx_spatial", [sys.executable, "-m", "skills.approx_spatial.test_approx_spatial"], "skills/approx_spatial/"),
    ("approx_parallax", [sys.executable, "-m", "skills.approx_spatial.test_parallax"], "skills/approx_spatial/"),
    ("bench", [sys.executable, "-m", "skills.bench.test_bench"], "skills/bench/"),
    ("hermes_bridge", [sys.executable, "-m", "skills.hermes_bridge.test_hermes_bridge"], "skills/hermes_bridge/"),
    ("statusline", [sys.executable, "-m", "skills.statusline.test_statusline"], "skills/statusline/"),
]

_RESULT_RE = re.compile(r"(\d+)\s+passed,\s+(\d+)\s+failed")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
TEST_SUMMARY_PATH = REPO / ".botte-cache" / "test-summary.json"


def _git_changed_files(repo: Path) -> list[str]:
    """Return list of changed files relative to repo root (git diff --name-only)."""
    try:
        proc = subprocess.run(
            ["git", "diff", "--name-only", "HEAD"],
            cwd=repo, capture_output=True, text=True, timeout=10,
        )
        if proc.returncode == 0:
            return [l.strip() for l in proc.stdout.splitlines() if l.strip()]
    except (subprocess.TimeoutExpired, OSError, FileNotFoundError):
        pass
    return []


def _suites_for_changes(changed: list[str]) -> set[int]:
    """Return indices of suites affected by the changed files.

    A changed file matches a directory input ending in / or an exact file input.
    Suites may declare one input or a tuple covering their cross-module contracts.
    The e2e suite always runs — it tests cross-cutting concerns.
    """
    affected = {idx for idx, (label, _, _) in enumerate(SUITES) if label == "e2e"}
    for f in changed:
        for idx, (label, cmd, prefix) in enumerate(SUITES):
            if not prefix:  # skip e2e (already handled)
                continue
            inputs = (prefix,) if isinstance(prefix, str) else prefix
            if any(f.startswith(value) if value.endswith("/") else f == value for value in inputs):
                affected.add(idx)
    return affected


def _git_sha(repo: Path) -> str | None:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=10,
        )
        if proc.returncode != 0:
            return None
        return proc.stdout.strip() or None
    except (subprocess.TimeoutExpired, OSError, FileNotFoundError):
        return None


def _write_test_summary(*, passed: int, failed: int, suites: int,
                        partial: bool) -> None:
    """Persist the latest observed test result for local/public dashboards."""
    write_json(TEST_SUMMARY_PATH, {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "git_sha": _git_sha(REPO),
        "passed": passed,
        "failed": failed,
        "suite_count": suites,
        "partial": partial,
        "status": "passed" if failed == 0 else "failed",
    })


def main() -> int:
    p = argparse.ArgumentParser(description="Run Botte Secrète test suites")
    p.add_argument("--changed", action="store_true",
                   help="Only run suites for files changed since last commit")
    p.add_argument("--prioritize", action="store_true",
                   help="Order all selected suites using local observed failure/time history; skip none")
    p.add_argument("-q", "--quiet", action="store_true",
                   help="Compact output: one line per suite, full detail only on failure")
    args = p.parse_args()

    for s in (sys.stdout, sys.stderr):
        rc = getattr(s, "reconfigure", None)
        if rc:
            try:
                rc(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass

    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
           "PYTHONPATH": str(REPO)}

    # Determine which suites to run
    if args.changed:
        changed = _git_changed_files(REPO)
        if not changed:
            print("Botte Secrète — no changed files, nothing to test")
            return 0
        affected = _suites_for_changes(changed)
        active = [(label, cmd) for i, (label, cmd, _) in enumerate(SUITES) if i in affected]
        if args.quiet:
            print(f"Botte Secrète — {len(active)} suite(s) for {len(changed)} changed file(s)\n")
        else:
            print(f"Botte Secrète — {len(active)} suite(s) for {len(changed)} changed file(s)")
            for f in changed[:10]:
                print(f"  M {f}")
            if len(changed) > 10:
                print(f"  ... and {len(changed) - 10} more")
            print()
    else:
        active = [(label, cmd) for label, cmd, _ in SUITES]
        if not args.quiet:
            print("Botte Secrète — test suites\n")

    history = {"schema": "parcimonia.test-history/v1", "runs": []}
    history_valid = True
    history_path = REPO / ".botte-cache" / "test-history.json"
    if args.prioritize:
        from skills.app_test.prioritization import prioritize_checks, validate_history
        try:
            if history_path.exists():
                if not stat.S_ISREG(history_path.stat().st_mode):
                    raise ValueError("history must be a regular file")
                with history_path.open("rb") as stream:
                    raw = stream.read(2 * 1024 * 1024 + 1)
                if len(raw) > 2 * 1024 * 1024:
                    raise ValueError("history exceeds size limit")
                history = json.loads(raw.decode("utf-8"))
                validate_history(history)
        except (OSError, ValueError, RecursionError):
            history = {"schema": "parcimonia.test-history/v1", "runs": []}
            history_valid = False
            print("warning: invalid/unreadable test history; preserving it and using original order", file=sys.stderr)
        ordering = prioritize_checks(active, history)
        by_label = dict(active)
        active = [(row["label"], by_label[row["label"]]) for row in ordering["ordered"]]
        print(f"History ordering: {len(active)} selected suites retained; no skips")

    total_pass = total_fail = 0
    observations = []
    rows = []
    for label, cmd in active:
        started = time.monotonic()
        proc = subprocess.run(cmd, cwd=REPO, env=env, capture_output=True,
                               text=True, encoding="utf-8", errors="replace")
        duration_ms = (time.monotonic() - started) * 1000
        m = None
        for line in (proc.stdout or "").splitlines():
            mm = _RESULT_RE.search(_ANSI_RE.sub("", line))
            if mm:
                m = mm
        p, f = (int(m.group(1)), int(m.group(2))) if m else (0, 1)
        # A passing-looking summary cannot override a failed child process.
        if proc.returncode != 0:
            f = max(f, 1)
        if args.prioritize:
            from skills.app_test.prioritization import command_fingerprint
            outcome = "failed" if m and f else (
                "passed" if m and p > 0 and proc.returncode == 0 else "incomplete")
            observations.append({"label": label, "command_sha256": command_fingerprint(cmd),
                                 "duration_ms": duration_ms, "outcome": outcome})
        total_pass += p
        total_fail += f

        mark = "OK " if f == 0 and (m or proc.returncode == 0) else "FAIL"
        row = f"  [{mark}] {label:<18} {p} passed, {f} failed"
        rows.append((row, f, proc, label))

    # Output
    if args.quiet:
        # Only show failures inline; successes are summarized
        failed_rows = [(r, f, proc, label) for r, f, proc, label in rows if f > 0]
        ok_count = len(rows) - len(failed_rows)
        if ok_count:
            print(f"  [OK ] {ok_count} suite(s) passed")
        for row, f, proc, label in failed_rows:
            print(row)
            if proc.stderr:
                print(f"       stderr: {proc.stderr.strip()[:200]}")
            if proc.stdout and f > 0:
                # Show last 3 lines of output for context
                out_lines = proc.stdout.strip().splitlines()
                for l in out_lines[-3:]:
                    print(f"       {l.strip()[:120]}")
        if not failed_rows:
            print(f"\n  ✅ All {ok_count} suites passed")
    else:
        for row, _, _, _ in rows:
            print(row)

    print(f"\nTOTAL: {total_pass} passed, {total_fail} failed")
    try:
        _write_test_summary(
            passed=total_pass,
            failed=total_fail,
            suites=len(rows),
            partial=args.changed,
        )
    except OSError as exc:
        print(f"warning: could not write dashboard test summary: {exc}", file=sys.stderr)
    if args.prioritize and history_valid:
        from skills.app_test.prioritization import append_observations
        try:
            write_json(history_path, append_observations(history, observations))
        except (OSError, ValueError):
            print("warning: could not persist test-order observations", file=sys.stderr)
    return 0 if total_fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
