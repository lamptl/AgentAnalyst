---
name: isolated-bugfix
description: Triage a supplied bug list, investigate related code, and prepare tested repairs in an isolated Git snapshot. Use for code remediation with a reviewable diff and explicit user approval before applying to the original project.
---

# Isolated Bug Repair

Use the `isolated_bugfix` Analyst skill or the standalone repair CLI. The source repository must have an initial Git commit. Authenticate the selected Codex or Gemini connection in the workbench. The local Codex CLI remains required as an offline sandbox for tests, and the project's test tools must be available on macOS or Linux. Gemini repairs do not invoke a Codex model.

## Prepare independently

Accept an existing bug JSON/CSV/JSONL file or an Analyst `analysis.json`. Preserve issue identifiers, source references, reported severity, impact windows, and patch status. Event counts are optional; identify missing impact evidence instead of assigning invented counts.

```bash
analyst-agent repair-prepare \
  --source /absolute/path/to/bugs.json \
  --project /absolute/path/to/project \
  --max-groups 3 \
  --test-command 'flutter test --no-pub'
```

The workbench provides the same flow by selecting **Isolated Bug Repair & Reviewed Apply**, choosing a Git reference project, and configuring the repair options. API/MCP callers select `isolated_bugfix` and pass `remediation`, for example `{"max_groups":3,"test_commands":["flutter test --no-pub"]}`. Selecting all skills without remediation options does not launch a coding agent.

The manager snapshots tracked and non-ignored untracked working files into an independent repository. Existing staged and unstaged changes become its baseline. It never stashes, checks out, commits, or edits the source repository during preparation. Runtime directories, symlinks, and recognized credential files are excluded; these exclusions do not identify every possible secret embedded in source code. Repair storage must be outside the target repository; configure `ANALYST_DATA_DIR` when repairing the Analyst repository itself.

The worker processes selected issue groups, reads relevant code, checks hypotheses, makes focused changes, and adds regression coverage. Baseline and final tests run as independent subprocesses under the coding sandbox. Failed isolation, unavailable tools, unsupported fixes, failed tests, or tests that modify source produce a blocked or failed draft. Never claim a passing process proves all root causes or release inclusion.

With Gemini, source context is bounded and the worker can request eligible files before proposing complete-file edits tied to the supplied hashes. The host applies these edits only to the snapshot, runs independent group tests, and allows bounded correction attempts before the final test gate. Large or unsupported context must remain a blocker; never replace unread source based on an inferred file body.

## Review before applying

```bash
analyst-agent repair-preview REPAIR_DRAFT_ID
```

Show the user the target repository, selected groups, changed files, complete diff, baseline/final test results, blockers, and exact revision. Keep input-reported diagnoses, investigation hypotheses, observed code, and verified test results distinct. Review scope as well as test success; a green test command alone does not prove the patch addresses the reported issue.

Preparation authorizes only the isolated draft. Ask for approval of the concrete revision immediately before changing the original project. Do not infer approval from the request to investigate or prepare a fix.

Once the user explicitly approves that revision, apply it without asking for the same permission again:

```bash
analyst-agent repair-apply REPAIR_DRAFT_ID --revision REVIEWED_REVISION --confirm
```

In the workbench, the user selects **Review repair diff and tests**, then **Apply reviewed patch to project** and confirms. MCP callers use `preview_repair_draft`, then `apply_repair_draft` only after equivalent user approval. Never call Apply automatically from analysis or a coding worker.

Application validates the reviewed patch, candidate content, test evidence, source HEAD/branch, and current target-file content. A conflict requires a newly prepared and reviewed draft; do not force application or overwrite user edits. Successful application leaves uncommitted changes and retains before-apply backups. If an interrupted application reports `recovery_required`, show the backup location and recovery details; do not retry blindly. Commits, pushes, releases, and deployments are outside this workflow.
