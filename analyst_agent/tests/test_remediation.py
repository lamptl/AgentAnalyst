"""Independent repair drafts must not mutate the source until reviewed application."""
import asyncio
import hashlib
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import httpx
import pytest

from analyst_agent.buffer.refinery import RefineryBufferAgent
from analyst_agent.config.models import RemediationOptions
from analyst_agent.config.settings import AnalystSettings
from analyst_agent.remediation import CodexRepairRunner, RepairConflict, RepairDrafts, digest, git, runtime_env
from agent_ai.config import ConnectionPreference, save_preference


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "bug.py").write_text("def add(a, b):\n    return a - b\n")
    (root / "helper.py").write_text("FLAG = False\n")
    (root / "README.md").write_text("Original documentation\n")
    (root / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths = ["tests"]\n')
    (root / ".gitignore").write_text("__pycache__/\n.pytest_cache/\n.repair-runtime/\n")
    (root / "tests").mkdir()
    (root / "tests/test_bug.py").write_text("from bug import add\ndef test_add():\n    assert add(1, 2) == 3\n")
    git(root, "init", "-q")
    git(root, "add", ".")
    git(root, "-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false", "commit", "-qm", "Initial")
    # Deliberately retain both staged and unstaged changes, plus an untracked file.
    (root / "README.md").write_text("Staged user documentation\n")
    git(root, "add", "README.md")
    (root / "README.md").write_text("Staged user documentation\nUnstaged user note\n")
    (root / "notes.txt").write_text("Untracked user work\n")
    return root


@pytest.fixture
def settings(tmp_path):
    return AnalystSettings(_env_file=None, data_dir=tmp_path / "state", output_dir=tmp_path / "outputs")


@pytest.fixture
def issues(tmp_path):
    source = tmp_path / "issues.json"
    source.write_text(json.dumps([{"location": "bug.py:2", "method": "add", "issue_type": "Crash", "error_message": "Incorrect result",
                                  "platform": "Python", "events_7d": 10, "severity": "P1", "local_code_status": "UNFIXED"}]))
    return RefineryBufferAgent().refine_and_summarize([str(source)])[0]


class FixtureRunner:
    """Executes real fixture tests; only the coding step is faked, with no model calls."""
    def probe(self, workspace, log, source_file):
        log.write_text("Fixture-only sandbox probe; no external project writes\n")
        return {"status": "passed", "exit_code": 0, "log": log.name, "log_sha256": digest(log.read_bytes())}

    def repair(self, prompt, workspace, log):
        assert "isolated repository snapshot" in prompt
        (workspace / "bug.py").write_text("def add(a, b):\n    return a + b\n")
        (workspace / "tests/test_regression.py").write_text("from bug import add\ndef test_negative_numbers():\n    assert add(-1, -2) == -3\n")
        log.write_text("Reproduced arithmetic error; repaired and added regression coverage\n")
        return {"status": "passed", "exit_code": 0, "log": log.name, "log_sha256": digest(log.read_bytes())}

    def test(self, command, workspace, log):
        with log.open("wb") as stream:
            result = subprocess.run(command, cwd=workspace, env=runtime_env(workspace), stdout=stream, stderr=subprocess.STDOUT, timeout=30)
        return {"command": command, "status": "passed" if result.returncode == 0 else "failed", "exit_code": result.returncode,
                "log": log.name, "log_sha256": digest(log.read_bytes())}


def gemini_fixture_runner():
    from analyst_agent.gemini_repair import GeminiRepairRunner
    class Runner(GeminiRepairRunner):
        probe = FixtureRunner.probe
        test = FixtureRunner.test
    return Runner("unused", 30, threading.Event())


def test_gemini_repair_runs_real_group_tests_and_reviewed_apply(project, settings, issues, monkeypatch):
    from agent_ai.codex import CodexJSONResult
    calls = []
    save_preference(ConnectionPreference(provider="gemini", model="gemini-test"))
    async def model(model, messages, **kwargs):
        payload = json.loads(messages[1]["content"])
        calls.append(model)
        return CodexJSONResult(data={"hypothesis": "Addition subtracts instead of adding; the baseline test reproduces it.",
            "changes": [{"path": "bug.py", "before_sha256": payload["files"]["bug.py"]["sha256"], "content": "def add(a, b):\n    return a + b\n"},
                        {"path": "tests/test_regression.py", "before_sha256": None, "content": "from bug import add\ndef test_negative():\n    assert add(-1, -2) == -3\n"}]})
    monkeypatch.setattr("agent_ai.gemini.complete_json", model)
    original_index = (project / ".git/index").read_bytes()
    manager, draft = prepare(project, settings, issues, runner=gemini_fixture_runner())
    assert draft["status"] == "ready", draft.get("error")
    assert draft["ai_provider"] == "gemini" and calls == ["antigravity/gemini-test"]
    assert draft["baseline_tests"][0]["status"] == "failed" and draft["tests"][0]["status"] == "passed"
    worker = json.loads((manager.directory(draft["draft_id"]) / "agent_0.log").read_text())
    assert worker[-1]["independent_group_tests"][0]["status"] == "passed"
    assert "return a - b" in (project / "bug.py").read_text()
    with pytest.raises(ValueError, match="confirmation"):
        manager.apply(draft["draft_id"], draft["revision"], False)
    assert manager.apply(draft["draft_id"], draft["revision"], True)["status"] == "applied"
    assert (project / ".git/index").read_bytes() == original_index
    assert "return a + b" in (project / "bug.py").read_text()


@pytest.mark.parametrize("bad_edit", ["escape", "wrong_revision", "credential", "test_mutation"])
def test_gemini_repair_blocks_unverified_or_unsafe_edits(project, settings, issues, monkeypatch, bad_edit):
    from agent_ai.codex import CodexJSONResult
    save_preference(ConnectionPreference(provider="gemini"))
    async def model(model, messages, **kwargs):
        payload = json.loads(messages[1]["content"])
        change = {"path": "bug.py", "before_sha256": payload["files"]["bug.py"]["sha256"], "content": "def add(a, b):\n    return a + b\n"}
        if bad_edit == "escape":
            change.update(path="../escaped.py", before_sha256=None)
        elif bad_edit == "wrong_revision":
            change["before_sha256"] = "0" * 64
        elif bad_edit == "credential":
            change.update(path=".gemini/oauth_creds.json", before_sha256=None)
        return CodexJSONResult(data={"hypothesis": "Arithmetic regression", "changes": [change]})
    monkeypatch.setattr("agent_ai.gemini.complete_json", model)
    runner = gemini_fixture_runner()
    if bad_edit == "test_mutation":
        real_test = runner.test
        def mutating_test(command, workspace, log):
            result = real_test(command, workspace, log)
            if log.name.startswith("agent_"):
                (workspace / "helper.py").write_text("FLAG = True\n")
            return result
        runner.test = mutating_test
    manager, draft = prepare(project, settings, issues, runner=runner)
    assert draft["status"] == "blocked", draft
    assert "return a - b" in (project / "bug.py").read_text()
    assert not (manager.directory(draft["draft_id"]) / "escaped.py").exists()
    with pytest.raises(RepairConflict):
        manager.apply(draft["draft_id"], "0" * 64, True)


def prepare(project, settings, issues, runner=None):
    manager = RepairDrafts(settings, runner=runner or FixtureRunner())
    draft = manager.prepare(str(project), issues, "Repair addition and add a regression test", RemediationOptions(max_groups=1), settings.output_dir / "review")
    return manager, draft


def test_draft_then_apply_preserves_dirty_worktree_and_index(project, settings, issues):
    index_before = (project / ".git/index").read_bytes()
    head = git(project, "rev-parse", "HEAD").stdout
    manager, draft = prepare(project, settings, issues)
    assert draft["status"] == "ready", draft.get("error")
    assert draft["baseline_tests"][0]["status"] == "failed"
    assert draft["tests"][0]["status"] == "passed"
    assert "return a - b" in (project / "bug.py").read_text()
    assert not (project / "tests/test_regression.py").exists()
    assert (project / ".git/index").read_bytes() == index_before
    assert set(change["path"] for change in draft["changes"]) == {"bug.py", "tests/test_regression.py"}
    assert "test_negative_numbers" in draft["diff"]
    with pytest.raises(ValueError, match="confirmation"):
        manager.apply(draft["draft_id"], draft["revision"], False)
    with pytest.raises(RepairConflict):
        manager.apply(draft["draft_id"], "0" * 64, True)
    result = manager.apply(draft["draft_id"], draft["revision"], True)
    assert result["status"] == "applied"
    assert "return a + b" in (project / "bug.py").read_text()
    assert (project / "tests/test_regression.py").is_file()
    assert (project / "README.md").read_text() == "Staged user documentation\nUnstaged user note\n"
    assert (project / "notes.txt").read_text() == "Untracked user work\n"
    assert (project / ".git/index").read_bytes() == index_before
    assert git(project, "rev-parse", "HEAD").stdout == head
    assert (Path(result["backup_directory"]) / "bug.py").read_text() == "def add(a, b):\n    return a - b\n"
    with pytest.raises(RepairConflict):
        manager.apply(draft["draft_id"], draft["revision"], True)


@pytest.mark.parametrize("mutation", ["source", "new_file", "candidate", "patch", "test_log", "branch", "symlink"])
def test_apply_rejects_stale_or_changed_review_without_overwriting(project, settings, issues, tmp_path, mutation):
    manager, draft = prepare(project, settings, issues)
    assert draft["status"] == "ready", draft.get("error")
    directory = manager.directory(draft["draft_id"])
    if mutation == "source":
        (project / "bug.py").write_text("USER_CHANGED_AFTER_REVIEW\n")
    elif mutation == "new_file":
        (project / "tests/test_regression.py").write_text("USER_CREATED_AFTER_REVIEW\n")
    elif mutation == "candidate":
        (directory / "candidate/bug.py").write_text("TAMPERED_CANDIDATE\n")
    elif mutation == "patch":
        (directory / "changes.patch").write_text("TAMPERED_DIFF\n")
    elif mutation == "test_log":
        (directory / draft["tests"][0]["log"]).write_text("TAMPERED_EVIDENCE\n")
    elif mutation == "branch":
        git(project, "checkout", "-qb", "another-branch")
    else:
        outside = tmp_path / "outside.py"
        outside.write_text("OUTSIDE_MUST_SURVIVE\n")
        (project / "bug.py").unlink()
        (project / "bug.py").symlink_to(outside)
    before = (project / "bug.py").read_text()
    with pytest.raises(RepairConflict):
        manager.apply(draft["draft_id"], draft["revision"], True)
    assert (project / "bug.py").read_text() == before
    if mutation == "new_file":
        assert (project / "tests/test_regression.py").read_text() == "USER_CREATED_AFTER_REVIEW\n"


def test_failed_tests_never_produce_an_applicable_draft(project, settings, issues):
    class NoFix(FixtureRunner):
        def repair(self, prompt, workspace, log):
            log.write_text("No supported fix found\n")
            return {"status": "passed", "exit_code": 0, "log": log.name, "log_sha256": digest(log.read_bytes())}
    manager, draft = prepare(project, settings, issues, NoFix())
    assert draft["status"] == "tests_failed"
    with pytest.raises(RepairConflict):
        manager.apply(draft["draft_id"], draft["revision"], True)


def test_tests_cannot_change_an_unchanged_source_file(project, settings, issues):
    class MutatingTests(FixtureRunner):
        def test(self, command, workspace, log):
            result = super().test(command, workspace, log)
            if log.name.startswith("test_"):
                (workspace / "helper.py").write_text("FLAG = True\n")
            return result
    manager, draft = prepare(project, settings, issues, MutatingTests())
    assert draft["status"] == "blocked"
    assert "modified source inputs" in draft["error"]
    assert (project / "helper.py").read_text() == "FLAG = False\n"


def test_apply_failure_rolls_back_its_own_partial_writes(project, settings, issues, monkeypatch):
    manager, draft = prepare(project, settings, issues)
    replace = os.replace
    def fail_second_file(source, destination):
        if str(destination) == str(project / "tests/test_regression.py"):
            raise OSError("Simulated second-file failure")
        return replace(source, destination)
    monkeypatch.setattr(os, "replace", fail_second_file)
    with pytest.raises(OSError, match="second-file"):
        manager.apply(draft["draft_id"], draft["revision"], True)
    assert (project / "bug.py").read_text() == "def add(a, b):\n    return a - b\n"
    assert not (project / "tests/test_regression.py").exists()
    assert manager.load(draft["draft_id"])["status"] == "apply_failed"


def test_runner_deadline_includes_large_prompt_delivery(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    runner = CodexRepairRunner("unused", 0.2, threading.Event())
    result = runner.run([sys.executable, "-c", "import time; time.sleep(5)"], workspace, tmp_path / "run.log", prompt="x" * 1000000)
    assert result["status"] == "timeout"
    assert result["duration_s"] < 3


def test_generic_bug_list_does_not_require_or_invent_event_counts(project, settings, issues):
    generic = [{"title": "Incorrect addition", "description": "Adding 1 and 2 returns -1", "file": "bug.py",
                "priority": "P1", "_meta": issues[0]["_meta"]}]
    _, draft = prepare(project, settings, generic)
    assert draft["status"] == "ready", draft.get("error")
    assert draft["groups"][0]["events"] == {}
    assert "impact is not provided" in draft["groups"][0]["plan"]["rationale"]


def test_credential_files_are_excluded_without_modifying_them(project, settings, issues):
    for name in (".env", ".npmrc", ".netrc", ".pypirc"):
        (project / name).write_text("CREDENTIAL_TEST_PROBE\n")
    manager, draft = prepare(project, settings, issues)
    assert draft["status"] == "ready", draft.get("error")
    for name in (".env", ".npmrc", ".netrc", ".pypirc"):
        assert name in draft["excluded_paths"]
        assert not (manager.directory(draft["draft_id"]) / "workspace" / name).exists()
        assert (project / name).read_text() == "CREDENTIAL_TEST_PROBE\n"


def test_rollback_failure_keeps_backups_and_persists_recovery_state(project, settings, issues, monkeypatch):
    manager, draft = prepare(project, settings, issues)
    replace, write = os.replace, Path.write_bytes
    def fail_apply(source, destination):
        if str(destination) == str(project / "tests/test_regression.py"):
            raise OSError("Simulated application failure")
        return replace(source, destination)
    def fail_restore(path, data):
        if path == project / "bug.py":
            raise OSError("Simulated restoration failure")
        return write(path, data)
    monkeypatch.setattr(os, "replace", fail_apply)
    monkeypatch.setattr(Path, "write_bytes", fail_restore)
    with pytest.raises(RepairConflict, match="recovery"):
        manager.apply(draft["draft_id"], draft["revision"], True)
    saved = manager.load(draft["draft_id"])
    assert saved["status"] == "recovery_required"
    assert saved["recovery_errors"]
    assert (Path(saved["backup_directory"]) / "bug.py").read_text() == "def add(a, b):\n    return a - b\n"


def test_concurrent_apply_only_applies_once(project, settings, issues):
    from concurrent.futures import ThreadPoolExecutor
    manager, draft = prepare(project, settings, issues)
    def apply():
        try:
            return manager.apply(draft["draft_id"], draft["revision"], True)["status"]
        except RepairConflict:
            return "conflict"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: apply(), range(2)))
    assert sorted(results) == ["applied", "conflict"]


def test_cancelled_runner_terminates_its_child(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    cancel = threading.Event()
    runner = CodexRepairRunner("unused", 20, cancel)
    timer = threading.Timer(0.2, cancel.set)
    timer.start()
    try:
        with pytest.raises(RuntimeError, match="cancelled"):
            runner.run([sys.executable, "-c", "import time; time.sleep(20)"], workspace, tmp_path / "cancel.log")
    finally:
        timer.cancel()


@pytest.mark.asyncio
async def test_skill_prepare_exports_reviewable_draft_without_applying(project, settings, tmp_path, monkeypatch):
    from analyst_agent.agent import DataAnalystAgent
    from analyst_agent.config.models import AnalysisMode, AnalysisRequest
    from analyst_agent import remediation
    monkeypatch.setattr(remediation, "CodexRepairRunner", lambda *args, **kwargs: FixtureRunner())
    source = tmp_path / "generic_bugs.json"
    source.write_text(json.dumps([{"title": "Addition result is wrong", "description": "1 + 2 returns -1", "file": "bug.py", "priority": "P1"}]))
    report = await DataAnalystAgent(settings=settings).run(AnalysisRequest(
        data_sources=[str(source)], skills=["isolated_bugfix"], mode=AnalysisMode.DETERMINISTIC_ONLY,
        reference_project_path=str(project), remediation=RemediationOptions(max_groups=1)))
    result = report.skill_results["isolated_bugfix"]
    assert result.structured_data["status"] == "ready", result.markdown_content
    assert result.structured_data["revision"]
    assert Path(result.artifact_files["repair_patch"]).exists()
    assert Path(result.artifact_files["repair_draft_json"]).exists()
    assert "Not provided" in result.markdown_content
    assert "return a - b" in (project / "bug.py").read_text()


@pytest.mark.asyncio
async def test_api_requires_auth_confirmation_revision_and_approved_root(project, settings, issues, monkeypatch):
    from analyst_agent import api
    manager, draft = prepare(project, settings, issues)
    settings.allowed_reference_roots = [project]
    monkeypatch.setattr(api, "settings", settings)
    url = "/api/remediations/" + draft["draft_id"]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://127.0.0.1") as client:
        assert (await client.get(url)).status_code == 401
        await client.get("/")
        preview = await client.get(url)
        assert preview.status_code == 200
        assert "diff" in preview.json() and "baseline" not in preview.json()
        assert (await client.post(url + "/apply", json={"confirm": False, "revision": draft["revision"]})).status_code == 400
        assert (await client.post(url + "/apply", json={"confirm": True, "revision": "0" * 64})).status_code == 409
        settings.allowed_reference_roots = []
        assert (await client.post(url + "/apply", json={"confirm": True, "revision": draft["revision"]})).status_code == 404
        settings.allowed_reference_roots = [project]
        response = await client.post(url + "/apply", json={"confirm": True, "revision": draft["revision"]})
        assert response.status_code == 200
        assert response.json()["status"] == "applied"


def test_disabled_ai_blocks_repair_before_snapshot_or_worker(project, settings, issues, monkeypatch):
    save_preference(ConnectionPreference(provider="none"))
    manager = RepairDrafts(settings)
    def unexpected(*args):
        pytest.fail("Disabled AI must not snapshot the project or start a coding worker")
    monkeypatch.setattr(manager, "_snapshot", unexpected)
    with pytest.raises(ValueError, match="AI calls are disabled"):
        manager.prepare(str(project), issues, "Fix arithmetic", RemediationOptions(), settings.output_dir)
    assert list(manager.store.glob("repair_*")) == []


@pytest.mark.asyncio
async def test_local_project_grant_allows_review_but_apply_still_needs_confirmation(project, settings, issues, monkeypatch):
    from analyst_agent import api
    manager, draft = prepare(project, settings, issues)
    monkeypatch.setattr(api, 'settings', settings)
    url = '/api/remediations/' + draft['draft_id']
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url='http://127.0.0.1') as client:
        await client.get('/')
        assert (await client.get(url)).status_code == 404
        approved = await client.post('/api/reference-projects', json={'path': str(project), 'confirm': True})
        assert approved.status_code == 200
        assert settings.allowed_reference_roots == []
        assert (await client.get(url)).status_code == 200
        assert (await client.post(url + '/apply', json={'confirm': False, 'revision': draft['revision']})).status_code == 400
        assert 'return a - b' in (project / 'bug.py').read_text()
        result = await client.post(url + '/apply', json={'confirm': True, 'revision': draft['revision']})
        assert result.status_code == 200
        assert 'return a + b' in (project / 'bug.py').read_text()
