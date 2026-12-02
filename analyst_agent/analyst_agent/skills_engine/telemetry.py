"""Observed crash telemetry, kept separate from inferred causes and release claims."""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from analyst_agent.config.models import ActionItem, EvidenceRef, GapComparisonItem, ReferenceProjectContext, TrendFinding
from analyst_agent.security import safe_source_url

WINDOWS = (7, 30, 90)
STATUS_NOTE = "Patch status is reported by the input, not independently verified against a release build."


def number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) and value >= 0 else None


def cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ").replace("`", "'")


def source_file(location: str) -> str:
    return re.sub(r":\d+(?::\d+)?$", "", location)


def reported_status(row: Dict[str, Any]) -> str:
    status = str(row.get("local_code_status") or "").casefold()
    if "partial" in status:
        return "partially_patched"
    if any(word in status for word in ("unfixed", "not fixed", "not patched", "unpatched")):
        return "unfixed"
    if "patched" in status or "fixed in" in status:
        return "patched_pending_verification"
    if "historical" in status or "legacy" in status:
        return "historical"
    return "unknown"


def evidence(rows: List[Dict[str, Any]]) -> List[EvidenceRef]:
    return [EvidenceRef(item_index=row["_meta"]["item_index"], source_url=row["_meta"]["source_url"],
                        content_hash=row["_meta"].get("content_hash")) for row in rows]


def citation(row: Dict[str, Any]) -> str:
    meta = row["_meta"]
    return f"[Item #{meta['item_index']}]({safe_source_url(meta['source_url'])})"


def investigation_steps(rows: List[Dict[str, Any]]):
    """Investigation hypotheses, never asserted root causes or automatic code patches."""
    text = ' '.join(str(row.get(key) or '') for row in rows
                    for key in ('error_message', 'category', 'method', 'local_code_status')).casefold()
    if any(term in text for term in ('handshake', 'socketexception', 'connection closed', 'connection abort', 'network error', 'image stream')):
        return ("A recoverable asynchronous network/image error may be classified as fatal by global error handling.",
                ["Reproduce offline, TLS failure, interrupted download, and corrupted image cases.",
                 "Trace Flutter/platform/zone error handlers and confirm whether the app terminates or only records a fatal event.",
                 "Handle recoverable failures near the operation; preserve reporting of unexpected fatal errors."])
    if 'focusnode' in text or 'focus_manager' in text:
        return ("Focus callbacks may outlive the widget or a disposed FocusNode.",
                ["Reproduce navigation while the keyboard and focused field are active.",
                 "Audit FocusNode ownership, listener removal, unfocus ordering, and disposal; test repeated entry and exit."])
    if 'rangeerror' in text or 'empty' in text and 'selection' in text:
        return ("Selection or indexing may assume a non-empty list after filtering or asynchronous refresh.",
                ["Test an empty list, no search matches, and a list that changes before selection completes.",
                 "Check bounds and selection state before indexing; test empty-state behavior."])
    if 'get.to' in text or '_checkmiddlewares' in text:
        return ("Navigation state may become unavailable while asynchronous middleware is pending.",
                ["Reproduce rapid navigation and app lifecycle changes while middleware awaits.",
                 "Inspect navigator readiness and middleware completion paths; test cancelled or duplicate navigation."])
    if 'null check' in text or 'unmounted' in text or 'context.mounted' in text:
        return ("An asynchronous UI callback may use disposed widget/context state or force-unwrap a nullable error.",
                ["Reproduce a delayed response followed by navigation, sign-out, or widget disposal.",
                 "Inspect each nullable access and context/state use after await; verify guards at the point of use.",
                 "Test absent error messages, repeated taps, and callback completion after disposal."])
    if 'already initialized' in text or 're-assignment' in text or '_initializecompleter' in text:
        return ("Initialization retry or concurrent initialization may write a late field more than once.",
                ["Test simultaneous initialization calls and retry after a partial failure.",
                 "Inspect shared initialization state and ensure retry/cleanup paths are idempotent."])
    if 'jsondecode' in text or 'payload' in text:
        return ("Notification payload decoding may receive an empty or malformed value.",
                ["Test empty, malformed, legacy, and unexpected-type notification payloads.",
                 "Validate payload shape before decoding and handle invalid data without discarding valid notifications."])
    if 'pdf' in text:
        return ("The failure may involve PDF viewer/plugin lifecycle or malformed document input.",
                ["Reproduce with the affected document and dependency version, then exit or interact during rendering.",
                 "Inspect disposal/cancellation boundaries and confirm a minimal reproduction before selecting a fix or dependency change."])
    return ("The supplied error and location identify an investigation target but do not establish a root cause.",
            ["Obtain the full stack trace, affected build, device details, and reproduction steps.",
             "Trace the referenced method, reproduce the failure, and add a regression test before prescribing a code edit."])


@dataclass
class CrashProfile:
    items: List[Dict[str, Any]]

    @property
    def metric(self) -> Optional[str]:
        return next((f"events_{days}d" for days in WINDOWS
                     if any(number(row.get(f"events_{days}d")) is not None for row in self.items)), None)

    def total(self, metric: str, rows=None) -> float:
        return sum(number(row.get(metric)) or 0 for row in (self.items if rows is None else rows))

    @property
    def ranked(self) -> List[Dict[str, Any]]:
        return sorted(self.items, key=lambda row: (-(number(row.get(self.metric)) or 0), row["_meta"]["item_index"]))

    @property
    def groups(self) -> List[Dict[str, Any]]:
        grouped = defaultdict(list)
        for row in self.items:
            grouped[(source_file(str(row.get("location") or "Unknown location")),
                     str(row.get("method") or "Unknown method"), reported_status(row))].append(row)
        groups = []
        for (location, method, status), rows in grouped.items():
            groups.append({"location": location, "method": method, "reported_status": status,
                           "platforms": sorted({str(row.get("platform") or "Unknown") for row in rows}),
                           "events": {f"events_{d}d": self.total(f"events_{d}d", rows) for d in WINDOWS
                                      if any(number(row.get(f"events_{d}d")) is not None for row in rows)},
                           "item_indices": [row["_meta"]["item_index"] for row in rows], "rows": rows})
        return sorted(groups, key=lambda group: (-group["events"].get(self.metric, 0), group["location"]))

    @property
    def limitations(self) -> List[str]:
        gaps = [STATUS_NOTE, "Overall unique affected users cannot be obtained by summing per-issue user counts.",
                "7d/30d/90d totals are overlapping windows; raw totals are not a time series or a growth rate."]
        for key, label in (("issue_id", "stable issue IDs"), ("issue_url", "issue-detail links"),
                           ("stack_trace", "full stack traces"), ("last_seen", "last-seen timestamps")):
            missing = sum(not row.get(key) for row in self.items)
            if missing:
                gaps.append(f"{missing}/{len(self.items)} records lack {label}; coverage and root-cause claims remain limited.")
        if not self.metric:
            gaps.append("No eligible non-negative event counts are available for impact ranking.")
        return gaps

    def as_dict(self) -> Dict[str, Any]:
        return {"profile": "crash_telemetry", "records": len(self.items), "ranking_metric": self.metric,
                "platform_records": dict(Counter(str(row.get("platform") or "Unknown") for row in self.items)),
                "reported_patch_status": dict(Counter(reported_status(row) for row in self.items)),
                "event_totals": {f"events_{d}d": self.total(f"events_{d}d") for d in WINDOWS
                                 if any(number(row.get(f"events_{d}d")) is not None for row in self.items)},
                "groups": [{k: v for k, v in group.items() if k != "rows"} for group in self.groups],
                "limitations": self.limitations}

    def summary(self) -> str:
        platforms = ", ".join(f"{key}: {value}" for key, value in self.as_dict()["platform_records"].items())
        total = self.total(self.metric) if self.metric else 0
        top = self.groups[:2]
        top_events = sum(group["events"].get(self.metric, 0) for group in top)
        concentration = (f"The top {len(top)} location/status groups account for {top_events:g}/{total:g} "
                         f"events ({100 * top_events / total:.1f}%) in {self.metric}. " if total else "")
        return (f"Reviewed {len(self.items)} input records ({platforms}). {concentration}"
                "Review the ranked issues and separate patch verification from new fixes. " + STATUS_NOTE)

    def impact_markdown(self) -> str:
        lines = ["### Ranked crash impact", "", f"Ranking metric: `{self.metric or 'unavailable'}`. " + STATUS_NOTE,
                 "", "| Location / method | Platforms | Events 7d / 30d / 90d | Reported patch status | Evidence |",
                 "| :--- | :--- | :--- | :--- | :--- |"]
        for group in self.groups:
            values = " / ".join(f"{group['events'][f'events_{d}d']:g}" if f"events_{d}d" in group["events"] else "unknown" for d in WINDOWS)
            lines.append(f"| {cell(group['location'])}: {cell(group['method'])} | {cell(', '.join(group['platforms']))} | "
                         f"{values} | {group['reported_status']} | {' '.join(citation(row) for row in group['rows'])} |")
        return "\n".join(lines)

    def trends(self) -> List[TrendFinding]:
        results = []
        for group in self.groups[:5]:
            count = group["events"].get(self.metric)
            results.append(TrendFinding(
                title=f"Impact concentration: {group['location']}", category="hotspot",
                description=(f"{count:g} events in {self.metric}. " if count is not None else "Event impact unavailable. ")
                            + f"Platforms: {', '.join(group['platforms'])}; reported status: {group['reported_status']}. " + STATUS_NOTE,
                impact_level="high" if count and count > 0 else "low", evidence=evidence(group["rows"]),
                metric_field=self.metric, metric_scope="evidence",
                metric_support=(f"sum={count:g}, count={sum(number(row.get(self.metric)) is not None for row in group['rows'])}"
                                if count is not None else None)))
        return results

    def proposals(self, project: Optional[ReferenceProjectContext]):
        actions, gaps = [], []
        for group in self.groups:
            rows = group["rows"]
            code_paths = sorted({path for row in rows for path in
                                 (project.source_matches.get(str(row.get("location")), []) if project else [])})
            status = group["reported_status"]
            if status == "patched_pending_verification":
                task = "Verify reported patch"
                instruction = "Inspect the reported patch, reproduce the original failure, add a regression test, and verify the fix in the intended release build before marking it resolved."
            elif status == "historical":
                task = "Verify historical status"
                instruction = "Check last-seen time and affected builds; confirm whether the issue is absent from the current release before closing it."
            else:
                task = "Investigate and reproduce"
                instruction = "Inspect the referenced method and full stack trace, reproduce the failure, confirm the cause, implement a focused fix, and add a regression test."
            count = group["events"].get(self.metric)
            hypothesis, validation = investigation_steps(rows)
            declared = [str(row.get("severity")) for row in rows if row.get("severity") in {"P0", "P1", "P2"}]
            active = count is None or count > 0
            priority = min(declared) if declared and active and status != "historical" else ("P1" if active else "P2")
            impact = (f"Observed {count:g} events in {self.metric} across {', '.join(group['platforms'])}. " if count is not None
                      else "Event impact is not provided; priority uses reported severity and requires triage validation. ")
            rationale = (impact
                         + f"Input-reported status: {status}. " + ("Priority follows input severity; confirm during triage. " if declared else "Priority is a review suggestion. "))
            actions.append(ActionItem(priority=priority, title=f"{task}: {group['method']}", rationale=rationale,
                                      proposed_action=instruction + " Investigation checks: " + " ".join(validation)
                                      + (" Source context is available, but does not prove root cause or release status." if code_paths else " Relevant source code has not been matched; request it before prescribing a code edit."),
                                      target_module_or_area=group["location"], expected_impact="Validate or reduce this observed crash group; no reduction estimate is asserted.",
                                      evidence=evidence(rows), code_references=code_paths,
                                      verification_status="code_context_available" if code_paths else "source_reported",
                                      hypothesis=hypothesis, validation_steps=validation))
            gaps.append(GapComparisonItem(dimension=f"Crash remediation: {group['method']}",
                                           market_or_scraped_state=rationale,
                                           reference_project_state=("Matched source excerpts: " + ", ".join(code_paths) if code_paths else "No matching source excerpt available.") + " Patch and release status remain unverified.",
                                           gap_severity="moderate" if active else "opportunity", evidence=evidence(rows)))
        return gaps, actions, self.summary()

    def charts(self) -> List[Dict[str, Any]]:
        charts = []
        for days in WINDOWS:
            field = f"events_{days}d"
            ranked = sorted((row for row in self.items if number(row.get(field)) is not None),
                            key=lambda row: (-float(row[field]), row["_meta"]["item_index"]))[:20]
            if not ranked:
                continue
            charts.append({"chart_id": f"top_{field}", "title": f"Highest-impact issues: {field} (all platforms ranked)",
                           "type": "bar", "labels": [f"{row.get('platform', 'Unknown')} | {row.get('method') or row.get('location')} [#{row['_meta']['item_index']}]" for row in ranked],
                           "item_indices": [row["_meta"]["item_index"] for row in ranked],
                           "datasets": [{"label": field, "data": [row[field] for row in ranked], "backgroundColor": "#38bdf8"}]})
        for field, title in (("platform", "Records by platform"), ("reported_status", "Input-reported patch status (not verified)")):
            counts = Counter(reported_status(row) if field == "reported_status" else str(row.get(field) or "Unknown") for row in self.items)
            charts.append({"chart_id": field, "title": title, "type": "bar", "labels": list(counts),
                           "datasets": [{"label": "Records", "data": list(counts.values()), "backgroundColor": "#38bdf8"}]})
        return charts

    def quality_issues(self) -> List[Dict[str, Any]]:
        issues = []
        for row in self.items:
            def flag(field, kind, detail):
                issues.append({"item_index": row["_meta"]["item_index"], "field": field, "issue_type": kind,
                               "repair_action": detail + "; original value retained", "source_url": row["_meta"]["source_url"]})
            for prefix in ("events", "users"):
                previous = None
                for days in WINDOWS:
                    key = f"{prefix}_{days}d"
                    if key not in row or row[key] is None:
                        flag(key, "missing_observation", "Request the missing observation; never impute telemetry counts")
                        continue
                    value = number(row[key])
                    if value is None or not value.is_integer():
                        flag(key, "invalid_count", "Require a finite non-negative integer")
                        continue
                    if previous is not None and value < previous:
                        flag(key, "inconsistent_windows", "Check window dates and filters: longer aligned windows cannot have fewer observations")
                    previous = value
            for days in WINDOWS:
                users, events = number(row.get(f"users_{days}d")), number(row.get(f"events_{days}d"))
                if users is not None and events is not None and users > events:
                    flag(f"users_{days}d", "users_exceed_events", "Verify counts use the same issue, window, and filters")
            for field in ("issue_id", "issue_url", "stack_trace", "last_seen"):
                if not row.get(field):
                    flag(field, "missing_evidence", "Collect evidence before asserting complete coverage, root cause, or release status")
        return issues

    def qa(self) -> List[Dict[str, Any]]:
        return [{"question": f"What is known about {row.get('method') or row.get('location')} on {row.get('platform', 'Unknown')}?",
                 "answer": f"Reported error: {row.get('error_message', 'unknown')}. Location: {row.get('location', 'unknown')}. "
                           f"Reported severity: {row.get('severity', 'unknown')}; affected versions: {row.get('version_range', 'unknown')}. "
                           f"{self.metric}: {row.get(self.metric, 'unknown')}. Input-reported patch status: {row.get('local_code_status', 'unknown')}. " + STATUS_NOTE,
                 "item_index": row["_meta"]["item_index"], "source_url": row["_meta"]["source_url"]} for row in self.ranked]

    def graph(self) -> str:
        def label(value):
            return str(value).replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", " ")[:200]
        lines = ["```mermaid", "flowchart LR"]
        shared = {}
        for row in self.ranked:
            i = row["_meta"]["item_index"]
            nodes = {}
            for suffix, text in (("I", f"Issue record #{i}: {row.get('platform', 'Unknown')}"),
                                 ("F", row.get("location", "Unknown file")), ("M", row.get("method", "Unknown method")),
                                 ("S", f"Reported: {reported_status(row)}"), ("V", f"Affected versions (reported): {row.get('version_range', 'unknown')}")):
                key = (suffix, str(text))
                if key not in shared:
                    shared[key] = f"{suffix}{i}"
                    lines.append(f'  {shared[key]}["{label(text)}"]')
                nodes[suffix] = shared[key]
            lines.extend((f"  {nodes['I']} --> {nodes['F']}", f"  {nodes['I']} --> {nodes['M']}",
                          f"  {nodes['I']} --> {nodes['S']}", f"  {nodes['I']} --> {nodes['V']}"))
        return "\n".join(lines + ["```"])


def crash_profile(items: List[Dict[str, Any]]) -> Optional[CrashProfile]:
    matched = sum(bool(row.get("location")) and ("error_message" in row or "issue_type" in row)
                  and any(f"events_{d}d" in row for d in WINDOWS) for row in items)
    # A mixed dataset must not silently lose non-matching records.
    return CrashProfile(items) if items and matched == len(items) else None
