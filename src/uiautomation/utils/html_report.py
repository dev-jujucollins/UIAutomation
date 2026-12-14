"""Shared offline results page and inline email summary for Python and Swift."""

from __future__ import annotations

import base64
from collections import Counter
from dataclasses import dataclass
from html import escape
from typing import Any

MAX_EMBEDDED_SCREENSHOT_BYTES = 2 * 1024 * 1024
_LABELS = {"passed": "Passed", "failed": "Failed", "skipped": "Skipped"}


@dataclass(frozen=True)
class Result:
    """One display-ready test, with no raw test parameters or captured logs."""

    suite: str
    name: str
    outcome: str
    duration_seconds: float
    messages: tuple[str, ...] = ()
    location: str | None = None
    screenshot: bytes | None = None
    unit: bool = False


@dataclass(frozen=True)
class Report:
    """Inputs shared by both the HTML attachment and the email body."""

    label: str
    status: str
    manifest: dict[str, Any]
    tests: list[Result]
    duration_seconds: float
    notice: str = ""
    result_bundle: str | None = None

    @property
    def counts(self) -> dict[str, int]:
        """Prefer final totals when only a summary is available."""
        return self.manifest.get("summary") or Counter(test.outcome for test in self.tests)


_CSS = """
:root { color-scheme: light dark; --bg:#f6f7f9; --card:#fff; --text:#1c1e21; --muted:#667085;
  --line:#e4e7ec; --pass:#12805c; --fail:#c0352b; --skip:#8a6d1a; --pass-bg:#e7f6ef;
  --fail-bg:#fdecea; --skip-bg:#fbf3d9; }
@media (prefers-color-scheme: dark) { :root { --bg:#111315; --card:#1b1e21; --text:#e8eaed;
  --muted:#9aa4b2; --line:#2c3136; --pass:#4cc38a; --fail:#ff7b72; --skip:#e3b341;
  --pass-bg:#12261d; --fail-bg:#2d1513; --skip-bg:#2a2410; } }
* { box-sizing: border-box; }
body { margin:0; padding:24px 16px 48px; background:var(--bg); color:var(--text);
  font:15px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
main { max-width:920px; margin:0 auto; overflow-wrap:anywhere; }
h1 { font-size:22px; margin:0 0 4px; } h2 { font-size:17px; margin:32px 0 12px; }
.meta { color:var(--muted); font-size:13px; }
.pill { display:inline-block; padding:2px 10px; border-radius:999px; font-size:12px;
  font-weight:600; letter-spacing:.03em; text-transform:uppercase; vertical-align:middle; }
.passed { color:var(--pass); } .failed, .error { color:var(--fail); } .skipped { color:var(--skip); }
.pill.passed { background:var(--pass-bg); } .pill.failed, .pill.error { background:var(--fail-bg); }
.pill.skipped { background:var(--skip-bg); }
.tiles { display:grid; grid-template-columns:repeat(4, 1fr); gap:12px; margin:20px 0 0; }
.tile, .card { background:var(--card); border:1px solid var(--line); border-radius:10px; }
.tile { padding:12px 14px; } .tile b { display:block; font-size:24px; line-height:1.2; }
.tile span { color:var(--muted); font-size:12px; }
.card { padding:14px 16px; margin:0 0 12px; overflow:hidden; }
.card.failure { border-left:4px solid var(--fail); }
.card h3 { margin:0 0 6px; font-size:15px; }
code, pre { font:13px/1.45 ui-monospace, SFMono-Regular, Menlo, monospace; }
pre { margin:8px 0; padding:10px 12px; background:var(--bg); border-radius:6px;
  white-space:pre-wrap; overflow-wrap:anywhere; }
img { display:block; max-height:520px; max-width:100%; margin-top:10px; border-radius:8px;
  border:1px solid var(--line); }
table { width:100%; border-collapse:collapse; }
td { padding:6px 0; border-top:1px solid var(--line); vertical-align:top; }
td.status { width:76px; font-weight:600; font-size:13px; }
td.time { width:72px; white-space:nowrap; text-align:right; color:var(--muted); font-variant-numeric:tabular-nums; }
.suite { display:flex; justify-content:space-between; align-items:baseline; gap:12px;
  margin-bottom:8px; }
.suite h3 { margin:0; } summary { cursor:pointer; font-weight:600; }
.units[open] summary { margin-bottom:12px; }
.units .card { margin:0; padding:12px 0; border:0; }
.reason { color:var(--muted); font-size:13px; }
footer { margin-top:32px; color:var(--muted); font-size:12px; overflow-wrap:anywhere; }
@media (max-width:560px) { .tiles { grid-template-columns:repeat(2, 1fr); } }
"""


def format_duration(seconds: float) -> str:
    """Render seconds as ``8.2s`` or ``3m 05s``."""
    if 0 < seconds < 0.1:
        return "≤1 ms" if seconds < 0.001 else f"{seconds * 1000:.0f} ms"
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes}m {rest:02d}s"


def _facts(manifest: dict[str, Any], label: str) -> list[str]:
    """Run facts shared by the report header and the email."""
    target = manifest.get("target") or {}
    options = manifest.get("options") or {}
    environment = manifest.get("environment") or {}
    flags = [
        name.removeprefix("run_").replace("_", " ")
        for name in ("run_lifecycle", "run_maps_navigation", "run_diagnostics")
        if options.get(name) is True
    ]
    facts = [label]
    if target.get("device_name") or target.get("platform_version"):
        facts.append(
            f"{target.get('device_name') or 'unknown device'} · iOS {target.get('platform_version') or '?'}"
        )
    if manifest.get("integration"):
        facts.append(f"Opt-ins: {', '.join(flags) if flags else 'none'}")
    if manifest.get("finished_at"):
        facts.append(f"Finished {str(manifest['finished_at'])[:19].replace('T', ' ')} UTC")
    if environment.get("commit"):
        dirty = " (uncommitted changes)" if environment.get("working_tree_dirty") else ""
        facts.append(f"Commit {str(environment['commit'])[:10]}{dirty}")
    return facts


def render_report(report: Report) -> str:
    """Build a self-contained, failure-first HTML attachment."""
    manifest, tests, label = report.manifest, report.tests, report.label
    counts = report.counts
    state = report.status.lower() if report.status in {"PASSED", "FAILED"} else "error"
    parts = [
        "<!doctype html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>UIAutomation {escape(label)}: {escape(report.status)}</title>",
        f"<style>{_CSS}</style></head><body><main>",
        f'<h1>UIAutomation <span class="pill {state}">{escape(report.status.lower())}</span></h1>',
        f'<div class="meta">{" &nbsp;·&nbsp; ".join(escape(fact) for fact in _facts(manifest, label))}</div>',
        '<div class="tiles">',
    ]
    for key, text in _LABELS.items():
        parts.append(
            f'<div class="tile"><b class="{key}">{escape(str(counts.get(key, 0)))}</b><span>{text}</span></div>'
        )
    duration = report.duration_seconds
    parts.append(
        f'<div class="tile"><b>{format_duration(duration)}</b><span>Duration</span></div></div>'
    )
    if manifest.get("simulator_problem"):
        parts.append(
            '<div class="card failure" style="margin-top:20px"><h3>Simulator problem</h3>'
            f'<div class="reason">{escape(str(manifest["simulator_problem"]))}</div></div>'
        )
    if report.notice:
        heading = (
            "Infrastructure error" if manifest.get("infrastructure_error") else "Run incomplete"
        )
        parts.append(
            '<div class="card failure" style="margin-top:20px">'
            f'<h3>{heading}</h3><div class="reason">{escape(report.notice)}</div></div>'
        )
    elif not tests:
        parts.append(
            '<div class="card failure" style="margin-top:20px"><h3>No tests ran</h3>'
            '<div class="reason">Check the local build and test logs.</div></div>'
        )

    failures = [test for test in tests if test.outcome == "failed"]
    if failures:
        parts.append(f"<h2>Failures ({len(failures)})</h2>")
    for test in failures:
        parts.append(
            f'<div class="card failure"><h3>{escape(test.suite)} › '
            f"<code>{escape(test.name)}</code></h3>"
        )
        where = f"{test.location} · " if test.location else ""
        parts.append(
            f'<div class="meta">{escape(where)}{format_duration(test.duration_seconds)}</div>'
        )
        for message in test.messages or ("No failure message recorded.",):
            parts.append(f"<pre>{escape(message)}</pre>")
        image = test.screenshot
        if image and len(image) <= MAX_EMBEDDED_SCREENSHOT_BYTES:
            kind = "png" if image[:8] == b"\x89PNG\r\n\x1a\n" else "jpeg"
            encoded = base64.b64encode(image).decode("ascii")
            parts.append(
                f'<img alt="Screen when {escape(test.name)} failed" '
                f'src="data:image/{kind};base64,{encoded}">'
            )
        elif image:
            parts.append(
                '<div class="reason">Screenshot too large to embed. See local artifacts.</div>'
            )
        parts.append("</div>")

    apps = [test for test in tests if not test.unit and test.outcome != "skipped"]
    units = [test for test in tests if test.unit and test.outcome != "skipped"]
    if apps:
        parts.append("<h2>Results by app</h2>")
        parts.extend(_suite_cards(apps))
    if units:
        expanded = "" if apps else " open"
        passed = sum(test.outcome == "passed" for test in units)
        parts.append(
            f'<details class="card units"{expanded}><summary>Unit tests · '
            f"{passed}/{len(units)} passed</summary>"
        )
        parts.extend(_suite_cards(units))
        parts.append("</details>")

    skipped = [test for test in tests if test.outcome == "skipped"]
    if skipped:
        parts.append(f'<details class="card"><summary>Skipped ({len(skipped)})</summary><table>')
        for test in skipped:
            parts.append(
                f"<tr><td>{escape(test.suite)} › <code>{escape(test.name)}</code>"
                f'<div class="reason">{escape(" · ".join(test.messages))}</div></td></tr>'
            )
        parts.append("</table></details>")

    parts.append(f"<footer>Run {escape(str(manifest.get('run_id') or 'unknown'))}.")
    if report.result_bundle:
        parts.append(
            " For step-by-step logs, screen recordings and accessibility hierarchies, open "
            f"<code>{escape(report.result_bundle)}</code> in Xcode."
        )
    parts.append("</footer></main></body></html>")
    return "\n".join(parts)


def _suite_cards(tests: list[Result]) -> list[str]:
    """Group executed tests, leaving skipped cases in their own section."""
    parts = []
    suites: dict[str, list[Result]] = {}
    for test in tests:
        suites.setdefault(test.suite, []).append(test)
    for suite, members in suites.items():
        failed = sum(test.outcome == "failed" for test in members)
        tally = f"{len(members) - failed}/{len(members)} passed"
        total = format_duration(sum(test.duration_seconds for test in members))
        parts.append(
            f'<div class="card"><div class="suite"><h3>{escape(suite)}</h3>'
            f'<span class="meta"><span class="{"failed" if failed else "passed"}">{tally}</span>'
            f" · {total}</span></div><table>"
        )
        for test in members:
            parts.append(
                f'<tr><td class="status {test.outcome}">{_LABELS[test.outcome]}</td>'
                f"<td><code>{escape(test.name)}</code></td>"
                f'<td class="time">{format_duration(test.duration_seconds)}</td></tr>'
            )
        parts.append("</table></div>")

    return parts


def render_email_html(report: Report, *, attached: bool = True) -> str:
    """Use inline styles and tables so the summary survives mail clients."""
    manifest, tests, label = report.manifest, report.tests, report.label
    colour = "#12805c" if report.status == "PASSED" else "#c0352b"
    counts = report.counts
    duration = format_duration(report.duration_seconds)
    cell = 'style="padding:6px 12px 6px 0;font:14px -apple-system,Segoe UI,Arial,sans-serif"'
    rows = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>UIAutomation {escape(label)}: {escape(report.status)}</title></head><body>",
        '<div style="font:15px -apple-system,Segoe UI,Arial,sans-serif;color:#1c1e21;overflow-wrap:anywhere">',
        f'<p style="font-size:18px;margin:0 0 4px"><strong>UIAutomation: '
        f'<span style="color:{colour}">{escape(report.status)}</span></strong></p>',
        f'<p style="margin:0 0 14px;color:#667085;font-size:13px">'
        f"{' · '.join(escape(fact) for fact in _facts(manifest, label))}</p>",
        '<table cellpadding="0" cellspacing="0" style="border-collapse:collapse"><tr>',
    ]
    if manifest.get("simulator_problem"):
        rows.insert(
            -1,
            '<p style="margin:0 0 14px;padding:10px 12px;background:#fdecea;border-radius:6px">'
            f"<strong>Simulator problem:</strong> {escape(str(manifest['simulator_problem']))}</p>",
        )
    if manifest.get("summary"):
        for key, text in _LABELS.items():
            rows.append(
                f"<td {cell}><strong>{escape(str(counts.get(key, 0)))}</strong> {text.lower()}</td>"
            )
    else:
        rows.append(f"<td {cell}>Final counts unavailable</td>")
    rows.append(f"<td {cell}><strong>{duration}</strong> total</td></tr></table>")
    failures = [test for test in tests if test.outcome == "failed"]
    if failures:
        rows.append('<p style="margin:16px 0 6px"><strong>Failed tests</strong></p><ul>')
        for test in failures[:20]:
            message = escape(test.messages[0][:300]) if test.messages else "No message recorded"
            rows.append(
                f'<li style="margin-bottom:6px">{escape(test.suite)} › '
                f"{escape(test.name)}<br>"
                f'<span style="color:#667085;font-size:13px">{message}</span></li>'
            )
        rows.append("</ul>")
        if len(failures) > 20:
            rows.append(f"<p>… {len(failures) - 20} more failures.</p>")
    if report.notice:
        rows.append(f"<p>{escape(report.notice)}</p>")
    if not attached:
        note = "HTML attachment unavailable. See local run artifacts for details."
    elif any(test.screenshot for test in tests):
        note = "The attached report.html has failure screenshots and test results."
    else:
        note = "The attached report.html has individual test results and timings."
    rows.append(f'<p style="color:#667085;font-size:13px">{note}</p></div></body></html>')
    return "\n".join(rows)
