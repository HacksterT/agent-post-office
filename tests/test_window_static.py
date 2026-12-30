"""Static checks for the window page: sinks, palette, and the CSP."""

import re
from pathlib import Path

from starlette.testclient import TestClient

from postoffice import window

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "postoffice" / "window"
KEY = "test-launch-key"
PORT = 7312
BASE = f"http://127.0.0.1:{PORT}"
FORBIDDEN = (
    "innerHTML",
    "outerHTML",
    "insertAdjacentHTML",
    "document.write",
    "eval(",
    "new Function",
    "DOMParser",
    "createContextualFragment",
    "href",
    ".src",
    "javascript:",
    "PUT",
    "PATCH",
    "DELETE",
)
JS_STRINGS = (
    "textContent",
    "5000",
    "60000",
    "No mail.",
    "HANDLED",
    "Enclosure",
    "unacked",
    " in line",
    "No one in line",
    "Session ended: open the link postoffice window printed.",
    "The window server stopped answering.",
    "The page could not draw the mail. Reload to try again.",
    "envelope-sealed",
    "envelope-opened",
    "envelope-handled",
    "/api/session",
    "can_send",
    "Refused.",
    "Re: ",
    "in_reply_to",
    "flag-mark",
    "flag-rules",
    "unscreened-mark",
    "Flagged",
    "Unscreened",
    "flagged by the postmaster",
    "Postmaster",
    "Reason",
    "/api/ack",
    "Fair flag",
    "Too strict",
    "Was the flag right?",
    "Reviewed: ",
)
ROOT_VALUES = {
    "--wood": "#3b2618",
    "--wood-ink": "#f3eee4",
    "--brass": "#d4b36a",
    "--brass-ink": "#1a1208",
    "--paper": "#f3eee4",
    "--ink": "#1c140c",
    "--stamp-red": "#8e1c2c",
    "--certified-green": "#1e5631",
    "--marble": "#cfc8bc",
    "--column-min": "16rem",
    "--hall": "2in",
    "--drop-ms": "200ms",
    "--font": ('"Iowan Old Style", Palatino, "Palatino Linotype", Georgia, serif'),
    "--sign-font": (
        '"Avenir Next Condensed", "Helvetica Neue", "Arial Narrow", sans-serif'
    ),
}
BANNED_COLOURS = ("rgb(", "rgba(", "hsl(", "hsla(", "hwb(", "color-mix(")
TIMER = re.compile(r"""set(?:Timeout|Interval)\s*\(\s*(['"`])""")


def _read(name: str) -> str:
    return (STATIC / name).read_text()


def test_window_js_has_no_forbidden_sinks():
    javascript = _read("window.js")
    for sink in FORBIDDEN:
        assert sink not in javascript
    assert "http:" not in javascript.lower()
    assert "https:" not in javascript.lower()
    assert re.search(r"\bimport\b", javascript) is None
    assert re.search(r"\bexport\b", javascript) is None
    assert TIMER.search(javascript) is None
    assert 'fetch("/api/boxes")' in javascript
    assert javascript.count("POST") == 2
    assert javascript.count('method: "POST"') == 2
    assert javascript.count("method:") == 2
    assert 'fetch("/api/send"' in javascript
    assert '"X-Window-CSRF"' in javascript


def test_window_js_admin_writes_go_through_one_helper():
    javascript = _read("window.js")
    helper = _function_body(javascript, "adminPost")
    assert 'method: "POST"' in helper
    assert '"Content-Type": "application/json"' in helper
    assert '"X-Window-CSRF": csrf' in helper
    assert "JSON.stringify(payload)" in helper
    assert helper.index("csrf === null") < helper.index("fetch(")
    send = _function_body(javascript, "sendLetter")
    assert 'method: "POST"' in send
    assert 'fetch("/api/send"' in send


def test_window_js_has_the_admin_page():
    javascript = _read("window.js")
    for text in (
        '"/api/admin/repos"',
        '"/api/admin/boxes"',
        '"/api/admin/tokens"',
        'location.assign("/admin")',
        'location.assign("/")',
        "encodeURIComponent",
        '"X-Window-CSRF"',
        '"Content-Type": "application/json"',
        "row-inactive",
        "row-revoked",
    ):
        assert text in javascript
    assert re.search(r"\b(alert|confirm|prompt)\s*\(", javascript) is None
    assert javascript.count("setInterval(") == 2
    assert javascript.count('"/api/admin/tokens"') == 2
    assert len(re.findall(r"(?<!function )loadTokens\(\)", javascript)) == 3
    for name in ("showAdmin", "revokeToken", "issueToken"):
        assert "loadTokens()" in _function_body(javascript, name)
    boot = _function_body(javascript, "boot")
    admin = boot.index('location.pathname === "/admin"')
    assert admin < boot.index("showAdmin()") < boot.index("loadFirst()")
    show = _function_body(javascript, "showAdmin")
    for call in ("loadFirst", "setInterval", "setTimeout"):
        assert call not in show
    row = _function_body(javascript, "boxRow")
    assert 'active && boxId === "troy"' in row
    sync = _function_body(javascript, "syncTokenFile")
    assert "file.checked = false" in sync
    assert "file.disabled = troy" in sync


def test_index_html_has_the_admin_page():
    html = _read("index.html")
    for text in (
        'id="admin-open"',
        'id="admin-close"',
        'id="admin"',
        'id="admin-confirm"',
        'placeholder="/Users/&lt;you&gt;/Projects/&lt;repo&gt;"',
    ):
        assert text in html
    assert html.count("href=") == 1
    controls = re.findall(r'<(?:input|select)\b[^>]*\bid="([^"]+)"', html)
    assert "repo-path" in controls
    assert "token-file" in controls
    for control in controls:
        assert f'<label for="{control}">' in html, control


def test_admin_boxes_table_shows_the_door_read_only():
    html = _read("index.html")
    headers = re.findall(
        r'<th scope="col">([^<]+)</th>', html[html.index('id="boxes-title"') :]
    )
    assert headers[:5] == ["Id", "Name", "Status", "Door", "Live credentials"]
    row = _function_body(_read("window.js"), "boxRow")
    status = row.index("addCell(row, statusWord(active));")
    door = row.index("addCell(row, asText(box.door));")
    assert status < door < row.index("addCell(row, asText(box.live_credentials));")
    assert "innerHTML" not in row
    javascript = _read("window.js")
    assert "/door" not in javascript
    assert "allowed_recipients" not in javascript


def test_window_js_handles_repo_required():
    javascript = _read("window.js")
    assert "Array.isArray(answer.repos)" in javascript
    assert "fillRepos(repoList)" in javascript
    assert 'getElementById("compose-repo").focus()' in javascript


def _function_body(javascript: str, name: str) -> str:
    match = re.search(rf"  (?:async )?function {name}\(", javascript)
    assert match is not None
    end = javascript.index("\n  }\n", match.start())
    return javascript[match.start() : end]


def test_index_html_has_the_to_checkbox_group():
    html = _read("index.html")
    form = re.search(r'<form id="compose-form".*?</form>', html, re.DOTALL)
    assert form is not None
    group = re.search(
        r'<fieldset id="compose-to"[^>]*>(.*?)</fieldset>', form[0], re.DOTALL
    )
    assert group is not None
    assert "<legend>To</legend>" in group[1]
    after = form[0][group.end() :].lstrip()
    assert after.startswith('<p id="compose-to-error" role="alert" hidden></p>')
    assert '<select id="compose-to"' not in html


def test_window_js_builds_the_to_checkboxes():
    javascript = _read("window.js")
    add = _function_body(javascript, "addRecipient")
    assert 'document.createElement("input")' in add
    assert 'box.type = "checkbox"' in add
    assert "name.textContent = text" in add
    assert 'document.createElement("label")' in add
    fill = _function_body(javascript, "fillBoxes")
    assert 'const label = asText(box.display_name) + " (" + boxId + ")"' in fill
    assert "addRecipient(group, boxId, label, false)" in fill


def test_window_js_declares_each_function_once():
    names = re.findall(r"\bfunction (\w+)\(", _read("window.js"))
    assert len(names) == len(set(names))


def test_window_js_needs_a_ticked_box_before_sending():
    send = _function_body(_read("window.js"), "sendLetter")
    check = send.index("if (to.length === 0)")
    refusal = send.index('showToError("Choose at least one box.")')
    assert check < refusal < send.index("return;", refusal)
    assert send.index("return;", refusal) < send.index('fetch("/api/send"')
    assert "to: to," in send


def test_window_js_reply_ticks_only_the_sender():
    javascript = _read("window.js")
    prefill = _function_body(javascript, "applyPrefill")
    assert "tickOnly(prefill.to)" in prefill
    tick = _function_body(javascript, "tickOnly")
    assert "inputs[index].checked = inputs[index].value === value" in tick
    assert "if (!found) {" in tick
    assert (
        'addRecipient(document.getElementById("compose-to"), value, value, true)'
        in tick
    )
    reset = _function_body(javascript, "resetCompose")
    assert "clearToError()" in reset


def test_index_html_offers_three_kinds():
    html = _read("index.html")
    kinds = re.search(r'<select id="compose-kind">(.*?)</select>', html, re.DOTALL)
    assert kinds is not None
    assert re.findall(r'<option value="([^"]+)">([^<]+)</option>', kinds[1]) == [
        ("note", "Note"),
        ("task", "Task"),
        ("admin", "Admin"),
    ]


def test_window_js_admin_kind_empties_and_disables_repo():
    javascript = _read("window.js")
    sync = _function_body(javascript, "syncRepoToKind")
    assert 'getElementById("compose-kind").value === "admin"' in sync
    assert 'repo.value = ""' in sync
    assert "repo.disabled = isAdmin" in sync
    assert (
        'getElementById("compose-kind").addEventListener("change", syncRepoToKind)'
        in _function_body(javascript, "bindCompose")
    )
    reset = _function_body(javascript, "resetCompose").rstrip()
    assert reset.endswith("syncRepoToKind();")
    prefill = _function_body(javascript, "applyPrefill")
    kind_set = prefill.index('getElementById("compose-kind").value = prefill.kind')
    assert prefill.index("syncRepoToKind()") > kind_set


def test_window_js_restores_the_repo_after_admin_kind():
    javascript = _read("window.js")
    assert javascript.count("let repoBeforeAdmin = null;") == 1
    sync = _function_body(javascript, "syncRepoToKind")
    enter = sync.index("if (isAdmin && !repo.disabled) {")
    leave = sync.index("} else if (!isAdmin && repo.disabled) {")
    assert enter < sync.index("repoBeforeAdmin = repo.value;") < leave
    restore = sync[leave : sync.index('if (isAdmin) repo.value = "";')]
    assert 'let restore = "";' in restore
    assert "repo.options[index].value === repoBeforeAdmin" in restore
    assert "restore = repoBeforeAdmin;" in restore
    assert "repo.value = restore;" in restore
    assert restore.index("repo.value = restore;") < restore.index(
        "repoBeforeAdmin = null;"
    )
    assert "addOption" not in sync
    assert "chooseOption" not in sync


def test_window_js_reset_forgets_the_repo_before_admin():
    reset = _function_body(_read("window.js"), "resetCompose").rstrip()
    assert reset.endswith("syncRepoToKind();")
    assert reset.index("repoBeforeAdmin = null;") < reset.index("syncRepoToKind();")


def test_index_html_has_the_repo_note():
    html = _read("index.html")
    assert (
        '<select id="compose-repo" aria-describedby="compose-repo-note"></select>\n'
        '<p id="compose-repo-note" hidden></p>\n'
    ) in html
    assert html.count('id="compose-repo-note"') == 1
    assert "style=" not in html
    assert re.search(r"<script(?![^>]*\ssrc=)[^>]*>", html) is None


def test_window_js_shows_the_repo_note_only_for_admin():
    sync = _function_body(_read("window.js"), "syncRepoToKind")
    assert 'const note = document.getElementById("compose-repo-note");' in sync
    assert 'note.textContent = "Admin letters carry no repo.";' in sync
    assert "note.hidden = !isAdmin;" in sync


def test_window_css_styles_the_repo_note():
    css = _read("window.css")
    start = css.index('[id="compose-reply"],')
    rows = css[start : css.index("}", start)]
    assert '[id="compose-repo-note"],' in rows
    assert "grid-column: 1 / -1;" in rows
    start = css.index('[id="compose-repo-note"] {')
    rule = css[start : css.index("}", start)]
    assert "color: var(--ink);" in rule
    assert "font-family: var(--font);" in rule
    assert "font-size: 0.85rem;" in rule
    assert "--stamp-red" not in rule
    assert "border" not in rule


def test_window_js_sends_only_the_selected_repo():
    send = _function_body(_read("window.js"), "sendLetter")
    assert 'const repo = document.getElementById("compose-repo").value;' in send
    assert 'repo: repo === "" ? null : repo,' in send
    assert "repoBeforeAdmin" not in send


def test_window_js_reply_keeps_task_and_admin():
    reply = _function_body(_read("window.js"), "replyFrom")
    assert (
        'kind: message.kind === "task" || message.kind === "admin" ? message.kind'
        ' : "note"'
    ) in reply


def test_window_js_shows_admin_mail():
    javascript = _read("window.js")
    assert 'const KIND_WORDS = { note: "Note", task: "Task", admin: "Admin" };' in (
        javascript
    )
    envelope = _function_body(javascript, "fillEnvelope")
    assert 'tag("kind-tag kind-" + asText(row.kind), kindWord(row.kind))' in envelope
    letter = _function_body(javascript, "renderLetter")
    assert 'addField(fields, "Kind", kindWord(message.kind));' in letter
    # A letter with no repo shows no Repo line at all.
    assert (
        'if (message.repo_id != null) addField(fields, "Repo", asText(message.repo_id));'
    ) in letter
    lines = _function_body(javascript, "toLines")
    assert (
        '(delivery.recipient_repo == null ? "" : "@" + asText(delivery.recipient_repo))'
    ) in lines
    assert ".kind-tag {" in _read("window.css")


def test_window_js_marks_flagged_and_unscreened_letters():
    javascript = _read("window.js")
    envelope = _function_body(javascript, "fillEnvelope")
    assert "screeningLabel(screening)" in envelope
    assert 'flag.className = "flag-mark";' in envelope
    assert 'flag.textContent = "Flagged";' in envelope
    assert 'rules.className = "flag-rules";' in envelope
    assert "rules.textContent = screening.rules;" in envelope
    assert 'quiet.className = "unscreened-mark";' in envelope
    assert 'quiet.textContent = "Unscreened";' in envelope
    label = _function_body(javascript, "screeningLabel")
    assert 'if (!screening.flagged) return ", unscreened";' in label
    assert 'let label = ", flagged by the postmaster";' in label
    assert 'label += ": " + screening.rules;' in label
    status = _function_body(javascript, "screeningOf")
    assert 'screening.status !== "flagged" && screening.status !== "unscreened"' in (
        status
    )
    assert 'rules.map(asText).join(", ")' in status
    letter = _function_body(javascript, "renderLetter")
    assert 'addField(fields, "Postmaster", verdict);' in letter
    assert 'addField(fields, "Reason", screening.reason);' in letter
    assert 'screening.flagged ? "Flagged" : "Unscreened"' in letter


MARKS = (
    ".postmark",
    ".kind-tag",
    ".repo-tag",
    ".task-state",
    ".flag-mark",
    ".flag-rules",
    ".unscreened-mark",
    ".clip",
    ".owed-tag",
    ".answered-tag",
)
# The marks that sit in the envelope's grid; the rule ids ride inside the flag,
# and the answered tag shares the owed tag's area (a letter shows one of them).
AREA_MARKS = tuple(
    name for name in MARKS if name not in (".flag-rules", ".answered-tag")
)


def _own_rule(css: str, *names: str) -> str:
    """Return the one top-level rule whose selector list is exactly `names`."""
    bodies = [
        body
        for media, selectors, body in _css_rules(css)
        if media is None and tuple(selectors) == names
    ]
    assert len(bodies) == 1, names
    return bodies[0]


def _mark_rules(css: str) -> list[str]:
    names = {*MARKS, ".tag", ".sender", ".summary", ".envelope", ".handled-mark"}
    return [body for _media, selectors, body in _css_rules(css) if names & {*selectors}]


def test_window_css_styles_the_marks_with_the_palette():
    css = _read("window.css")
    rules = _mark_rules(css)
    assert len(rules) >= len(MARKS)
    for rule in rules:
        for variable in re.findall(r"var\((--[a-z0-9-]+)\)", rule):
            assert variable in ROOT_VALUES
        assert "#" not in rule
        assert "url(" not in rule
    assert "var(--stamp-red)" in _own_rule(css, ".flag-mark")
    assert "--stamp-red" not in _own_rule(css, ".unscreened-mark")


def test_window_css_clamps_the_summary_to_two_lines():
    css = _read("window.css")
    rule = _own_rule(css, ".summary")
    for declaration in (
        "display: -webkit-box;",
        "-webkit-box-orient: vertical;",
        "-webkit-line-clamp: 2;",
        "white-space: normal;",
        "overflow: hidden;",
        "overflow-wrap: anywhere;",
    ):
        assert declaration in rule
    assert "nowrap" not in rule
    assert "-webkit-line-clamp: 1;" in _own_rule(css, ".stub .summary")


def test_window_js_labels_the_envelope_with_the_full_summary():
    envelope = _function_body(_read("window.js"), "fillEnvelope")
    assert (
        """button.setAttribute(
      "aria-label",
      "From " +
        asText(row.sender_box) +
        ": " +
        asText(row.summary) +
        (row.read_at == null ? ", unopened" : ", opened") +
        screeningLabel(screening) +
        replyLabel(row),
    );"""
    ) in envelope
    assert 'summary.className = "summary";' in envelope
    assert "summary.textContent = asText(row.summary);" in envelope


def test_window_css_lays_the_envelope_out_on_a_grid():
    rule = _own_rule(_read("window.css"), ".envelope")
    assert "display: grid;" in rule
    assert "grid-template-areas:" in rule
    assert "grid-template-columns: minmax(0, 1fr) auto;" in rule
    # The postmark (sender and time) leads top left, the kind tag top right.
    assert re.search(r'"postmark +kind"', rule)
    assert re.search(r'"summary +summary"', rule)


def test_window_css_places_each_mark_in_its_own_area():
    css = _read("window.css")
    areas = {}
    for name in AREA_MARKS:
        match = re.search(r"grid-area: ([a-z-]+);", _own_rule(css, name))
        assert match is not None, name
        areas[name] = match.group(1)
    assert len(set(areas.values())) == len(areas)
    template = _own_rule(css, ".envelope")
    for area in areas.values():
        assert re.search(rf'"[^"]*\b{area}\b[^"]*"', template), area
    for _media, selectors, body in _css_rules(css):
        if len({*selectors} & {*MARKS}) > 1:
            assert "inline-block" not in body


def test_window_css_gives_each_mark_its_look():
    css = _read("window.css")
    # Postmark, kind and repo share one perforated tag shape.
    tag = _own_rule(css, ".postmark", ".tag")
    for prefix in ("-webkit-mask:", "\n  mask:"):
        start = tag.index(prefix)
        mask = tag[start : tag.index(";", start)]
        assert "radial-gradient(" in mask
        assert set(re.findall(r"var\((--[a-z-]+)\)", mask)) == {"--ink"}
        assert "url(" not in mask
    assert "font-size: 0.72rem;" in tag
    assert "font-variant: small-caps;" in _own_rule(css, ".repo-tag")
    assert "var(--stamp-red)" in _own_rule(css, ".kind-tag")
    assert "font-weight: bold;" in _own_rule(css, ".postmark-sender")
    flag = _own_rule(css, ".flag-mark")
    assert "transform: rotate(-6deg);" in flag
    assert "var(--stamp-red)" in flag
    quiet = _own_rule(css, ".unscreened-mark")
    assert "dashed" in quiet
    assert "--stamp-red" not in quiet
    envelope = _function_body(_read("window.js"), "fillEnvelope")
    assert 'clip.setAttribute("aria-hidden", "true");' in envelope
    assert "postmark(row.sender_box, row.created_at)" in envelope


def test_window_js_names_unread_and_unacked_times():
    javascript = _read("window.js")
    lines = _function_body(javascript, "toLines")
    assert 'delivery.read_at == null ? "unopened"' in lines
    assert 'delivery.acked_at == null ? "waiting"' in lines
    assert '"opened " + absoluteTime(delivery.read_at)' in lines
    assert '"handled " + absoluteTime(delivery.acked_at)' in lines
    assert 'line.className = "to-row"' in lines
    assert "line.textContent =" in lines
    assert 'if (value == null) return "";' in _function_body(javascript, "absoluteTime")


def test_window_js_hides_an_empty_task_state():
    letter = _function_body(_read("window.js"), "renderLetter")
    assert letter.count('"Task state"') == 1
    kind = letter.index('addField(fields, "Kind",')
    guard = letter.index("if (message.task_state != null) {")
    call = letter.index('addField(fields, "Task state", asText(message.task_state));')
    close = letter.index("\n    }\n", guard)
    sent = letter.index('addField(fields, "Sent",')
    assert kind < guard < call < close < sent


def test_window_js_hides_an_empty_in_reply_to():
    letter = _function_body(_read("window.js"), "renderLetter")
    # The ids sit in the signature line under the body.
    assert letter.count("in reply to") == 1
    assert (
        'if (message.in_reply_to != null) ids += " · in reply to "'
        " + asText(message.in_reply_to);"
    ) in letter
    body = letter.index("appendPart(body, parts[index]);")
    signature = letter.index('signature.className = "letter-signature";')
    assert body < signature
    assert "Thread" not in letter


def test_window_css_dims_a_disabled_compose_select():
    css = _read("window.css")
    start = css.index('[id="compose-open"]:disabled,')
    rule = css[start : css.index("}", start)]
    assert '[id="compose-form"] select:disabled,' in rule
    assert "opacity: 0.55;" in rule
    assert "cursor: not-allowed;" in rule


def test_window_js_retries_the_first_load():
    javascript = _read("window.js")
    assert javascript.count("setTimeout(loadFirst, 5000)") == 1
    assert len(re.findall(r"setTimeout\([^)]*loadFirst", javascript)) == 1
    assert javascript.count("setInterval(") == 2
    assert javascript.count("setInterval(tickSince, 5000)") == 1
    assert javascript.count("setInterval(tickFull, 60000)") == 1


def test_window_js_first_load_401_does_not_retry():
    first = _function_body(_read("window.js"), "paintFirst")
    start = first.index("if (isDenied(")
    branch = first[start : first.index("}", start) + 1]
    assert "showSession()" in branch
    assert "setTimeout" not in branch


def test_window_js_first_load_starts_once():
    javascript = _read("window.js")
    assert "let started = false;" in javascript
    first = _function_body(javascript, "paintFirst")
    assert first.index("started = true") < first.index("buildColumns(")
    load = _function_body(javascript, "loadFirst")
    assert load.index("started") < load.index("fetch(")


def test_window_js_first_retry_skips_a_started_page():
    retry = _function_body(_read("window.js"), "retryFirst")
    assert retry.index("started") < retry.index("showStopped()")


def test_window_js_first_draw_failure_is_not_an_outage():
    first = _function_body(_read("window.js"), "paintFirst")
    assert "showStopped" not in first
    start = first.index("try {")
    catch = first.index("catch", start)
    assert start < first.index("buildColumns(") < catch
    assert start < first.index("reconcile(") < catch
    handler = first[catch : first.index("}", catch) + 1]
    assert "showBanner(NOT_DRAWN)" in handler
    for call in ("retryFirst", "loadFirst", "setTimeout"):
        assert call not in handler


def test_window_js_first_draw_failure_still_polls():
    first = _function_body(_read("window.js"), "paintFirst")
    catch = first.index("catch", first.index("try {"))
    end = first.index("}", catch)
    assert end < first.index("setInterval(tickSince, 5000)")
    assert end < first.index("setInterval(tickFull, 60000)")


def test_window_js_poll_draw_failure_is_not_an_outage():
    apply = _function_body(_read("window.js"), "applyResponse")
    start = apply.index("try {")
    catch = apply.index("catch", start)
    assert start < apply.index("reconcile(") < catch
    assert start < apply.index("applySince(") < catch
    handler = apply[catch : apply.index("}", catch) + 1]
    assert "showBanner(NOT_DRAWN)" in handler
    for call in ("showStopped", "setTimeout", "setInterval", "throw"):
        assert call not in handler


def test_window_js_poll_outage_still_shows_stopped():
    javascript = _read("window.js")
    apply = _function_body(javascript, "applyResponse")
    assert apply.index("response.json()") < apply.index("try {")
    denied = apply.index("if (response.status === 401)")
    assert "showSession()" in apply[denied : apply.index("}", denied) + 1]
    failed = apply.index("if (!response.ok)")
    branch = apply[failed : apply.index("}", failed) + 1]
    assert "showStopped()" in branch
    assert apply.count("showStopped") == branch.count("showStopped") == 1
    assert branch.index("return;") > branch.index("showStopped()")
    for name in ("runSince", "runFull"):
        run = _function_body(javascript, name)
        catch = run.index(".catch(")
        assert "showStopped()" in run[catch : run.index("})", catch)]
        assert run.rstrip().endswith(".finally(finish);")


def test_window_js_poll_draw_failure_still_polls():
    javascript = _read("window.js")
    finish = _function_body(javascript, "finish")
    assert "busy = false;" in finish
    assert "if (fullWaiting) runFull();" in finish
    for name in ("runSince", "runFull"):
        run = _function_body(javascript, name)
        assert run.count(".finally(finish)") == 1
    assert javascript.count("setInterval(") == 2
    assert javascript.count("setTimeout(") == 2


def test_window_js_poll_stale_rule_unchanged():
    apply = _function_body(_read("window.js"), "applyResponse")
    assert apply.count("seen !== epoch") == 2
    first = apply.index("seen !== epoch")
    second = apply.index("seen !== epoch", first + 1)
    assert first < apply.index("response.status === 401")
    assert apply.index("response.json()") < second
    assert second < apply.index("clearBanner()")
    assert second < apply.index("try {")


def test_window_js_poll_draw_clears_the_banner():
    apply = _function_body(_read("window.js"), "applyResponse")
    second = apply.rindex("seen !== epoch")
    assert second < apply.index("clearBanner()") < apply.index("try {")


def test_window_js_retries_the_session_load():
    javascript = _read("window.js")
    assert javascript.count("setTimeout(loadSession, 5000)") == 1
    assert len(re.findall(r"setTimeout\([^)]*loadSession", javascript)) == 1
    assert javascript.count("setTimeout(") == 2


def test_window_js_session_401_does_not_retry():
    session = _function_body(_read("window.js"), "loadSession")
    start = session.index("if (response.status === 401)")
    branch = session[start : session.index("}", start) + 1]
    assert "showSession()" in branch
    assert "setTimeout" not in branch
    assert "retrySession" not in branch


def test_window_js_session_loads_once():
    javascript = _read("window.js")
    assert "let sessionLoaded = false;" in javascript
    session = _function_body(javascript, "loadSession")
    assert session.index("sessionLoaded") < session.index("fetch(")
    assert session.index("applySendState") < session.index("sessionLoaded = true")


def test_window_js_retry_session_schedules_one_attempt():
    retry = _function_body(_read("window.js"), "retrySession")
    assert "showStopped()" in retry
    assert retry.index("sessionLoaded") < retry.index("setTimeout(")
    assert "setTimeout(loadSession, 5000)" in retry


def test_window_js_boot_defers_to_load_first():
    boot = _function_body(_read("window.js"), "boot")
    assert "loadFirst()" in boot
    assert 'fetch("/api/boxes")' not in boot


def test_window_js_has_the_page_strings():
    javascript = _read("window.js")
    for text in JS_STRINGS:
        assert text in javascript
    assert "prefers-reduced-motion" not in javascript


def _css_rule(css: str, selector: str) -> str:
    start = css.index(f"\n{selector} {{") + 1
    return css[start : css.index("}", start)]


def test_window_js_has_the_handled_drawer():
    javascript = _read("window.js")
    for text in (
        "handled-drawer",
        "aria-expanded",
        "aria-controls",
        " handled · ",
        '"show"',
        '"hide"',
        "HANDLED ",
    ):
        assert text in javascript
    build = _function_body(javascript, "buildColumns")
    assert 'toggle.type = "button"' in build
    assert 'toggle.setAttribute("aria-expanded", "false")' in build
    assert 'toggle.setAttribute("aria-controls", stubList.id)' in build
    assert "stubList.hidden = true" in build
    assert "open: false" in build
    sync = _function_body(javascript, "syncColumn")
    assert "column.empty.hidden = column.keys.length + handled !== 0" in sync
    assert "column.stubList.hidden = !column.open" in sync
    stub = _function_body(javascript, "fillStub")
    for name in ("repo-tag", "clip", "task-stamp", "admin-stamp", "flag-mark"):
        assert name not in stub
    label = _function_body(javascript, "stampStub")
    assert "screeningLabel(screeningOf(row))" in label
    assert '", handled "' in label
    assert "relativeLabel(row.acked_at)" in label
    collapse = _function_body(javascript, "collapse")
    assert '"animationend"' in collapse
    assert 'getComputedStyle(button).animationName === "none"' in collapse


def test_window_css_styles_the_handled_drawer():
    css = _read("window.css")
    assert "\n.handled-drawer {" in css
    mark = _css_rule(css, ".handled-mark")
    size = re.search(r"font-size: ([0-9.]+)rem;", mark)
    assert size is not None
    assert float(size[1]) >= 0.8
    collapse = _css_rule(css, ".envelope-collapse")
    assert "animation-duration: var(--drop-ms);" in collapse
    motion = css[css.index("@media (prefers-reduced-motion: reduce) {") :]
    rule = motion[: motion.index("}")]
    assert ".envelope-collapse" in rule
    assert "animation: none;" in rule


def test_index_html_is_static_and_local():
    html = _read("index.html")
    assert "<style" not in html
    assert "style=" not in html
    assert re.search(r"\son[a-zA-Z]+\s*=", html) is None
    assert "http:" not in html.lower()
    assert "https:" not in html.lower()
    assert html.count("<script") == 1
    assert 'src="/static/window.js"' in html
    assert 'href="/static/window.css"' in html
    assert html.count("href=") == 1
    for text in (
        'id="columns"',
        'id="banner"',
        'id="letter"',
        'id="compose"',
        'id="compose-open"',
        "Write a letter",
        'id="letter-reply"',
        'maxlength="200"',
        "0/200",
        'role="dialog"',
        'aria-modal="true"',
        "Agent Post Office",
    ):
        assert text in html


def test_page_files_use_no_data_uris():
    for name in ("index.html", "window.css", "window.js"):
        assert "data:" not in _read(name).lower()


def _root_and_rest(css: str) -> tuple[str, str]:
    match = re.search(r":root\s*\{", css)
    assert match is not None
    end = css.index("}", match.end())
    return css[match.start() : end + 1], css[end + 1 :]


def test_window_css_locks_the_palette():
    css = _read("window.css")
    assert "http:" not in css.lower()
    assert "https:" not in css.lower()
    assert "@import" not in css.lower()
    assert "url(" not in css.lower()
    for name in BANNED_COLOURS:
        assert name not in css
    for text in ("prefers-reduced-motion", "text-overflow", "nowrap", "overflow-x"):
        assert text in css
    block, rest = _root_and_rest(css)
    assert re.search(r"#[0-9a-fA-F]", rest) is None
    declarations = dict(re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;]+);", block))
    assert declarations == ROOT_VALUES
    for name, value in ROOT_VALUES.items():
        assert f"{name}: {value}" in block


def test_static_routes_send_the_csp(tmp_path: Path):
    app = window.build_window_app(tmp_path, KEY, PORT)
    with TestClient(app, base_url=BASE, follow_redirects=False) as client:
        admitted = client.get("/", params={"key": KEY})
        assert admitted.status_code == 303
        client.cookies.set("po_window", admitted.cookies["po_window"])
        for path in ("/", "/admin", "/static/window.js", "/static/window.css"):
            response = client.get(path)
            assert response.status_code == 200
            assert (
                response.headers["content-security-policy"]
                == window.SECURITY_HEADERS["content-security-policy"]
            )
        admin = client.get("/admin")
        assert admin.headers["content-type"].startswith("text/html")
        assert admin.content == client.get("/").content


def test_plate_names_the_band_under_the_title():
    html = _read("index.html")
    plate = re.search(r'<header id="plate">.*?</header>', html, re.DOTALL)
    assert plate is not None
    assert (
        '<div id="masthead">\n<h1>Agent Post Office</h1>\n'
        '<p id="band">Gideon’s Band</p>\n</div>' in plate[0]
    )
    rule = _own_rule(_read("window.css"), '[id="band"]')
    assert "font-family: var(--font);" in rule


def test_index_html_has_the_postmaster_column_and_release_dialog():
    html = _read("index.html")
    plate = re.search(r'<header id="plate">.*?</header>', html, re.DOTALL)
    assert plate is not None
    assert (
        '<p id="certified-count" role="status">'
        '<span id="certified-pill" hidden></span></p>' in plate[0]
    )
    assert '<nav id="attention" aria-label="Needs attention">' in plate[0]
    assert '<p id="attention-clear">Nothing needs you.</p>' in plate[0]
    assert "Certified 0" not in html
    assert 'id="tray"' not in html
    columns = html.index('<div id="columns"')
    postmaster = html.index('<section id="postmaster"')
    assert columns < postmaster < html.index('<div id="idle"')
    for text in (
        '<h2 id="certified-title" class="door-name" tabindex="-1">Postmaster</h2>',
        'id="certified-sign"',
        'id="certified-message"',
        '<p id="certified-empty" class="empty" hidden>Nothing to sign.</p>',
        'id="certified-list"',
        '<p id="flagged-empty" class="empty">No flagged letters.</p>',
        'id="flagged-list"',
    ):
        assert text in html
    dialog = re.search(r'<dialog id="release".*?</dialog>', html, re.DOTALL)
    assert dialog is not None
    opening = dialog[0][: dialog[0].index(">") + 1]
    assert 'aria-labelledby="release-title"' in opening
    assert 'aria-describedby="release-letter"' in opening
    heading = (
        '<h2 id="release-title">Sign for this letter</h2>\n<p id="release-letter"></p>'
    )
    assert heading in dialog[0]
    field = re.search(r'<input [^>]*id="release-pin"[^>]*>', dialog[0])
    assert field is not None
    form = re.search(r'<form id="release-form".*?</form>', dialog[0], re.DOTALL)
    assert form is not None
    signature = '<p id="release-signature">Your PIN is your signature.</p>'
    assert form[0].index(field[0]) < form[0].index(signature)
    assert form[0].index(signature) < form[0].index('id="release-message"')
    for attribute in (
        'type="password"',
        'inputmode="numeric"',
        'autocomplete="off"',
        'maxlength="4"',
        'pattern="[0-9]{4}"',
        "required",
    ):
        assert attribute in field[0]
    for text in ('id="release-message"', 'id="release-yes"', 'id="release-cancel"'):
        assert text in dialog[0]
    letter = re.search(r'<dialog id="letter".*?</dialog>', html, re.DOTALL)
    assert letter is not None
    assert (
        '<button type="button" id="letter-ack" hidden disabled>Ack</button>'
        in (letter[0])
    )
    assert '<p id="letter-message" role="status" hidden></p>' in letter[0]


def test_window_js_has_the_postmaster_column():
    javascript = _read("window.js")
    assert javascript.count('"/api/admin/certified"') == 1
    entry = _function_body(javascript, "certifiedEntry")
    assert "innerHTML" not in entry
    for label in ("Rules:", "Reason:", "Message id:"):
        assert f'addField(item, "{label}"' in entry
    assert 'askConfirm(\n        reject,\n        "certified"' in entry
    load = _function_body(javascript, "loadCertified")
    assert 'const pill = document.getElementById("certified-pill");' in load
    assert 'pill.textContent = "Certified " + list.length;' in load
    assert "pill.hidden = list.length === 0;" in load
    assert load.index("if (list === null) return;") < load.index("pill.textContent")
    release = _function_body(javascript, "openRelease")
    assert 'getElementById("release-letter").textContent =' in release
    assert '"Letter " + messageId + " from " + sender' in release
    assert "release-title" not in javascript
    assert "certified-empty" in load
    assert "loadCertified()" in _function_body(javascript, "tickFull")
    boot = _function_body(javascript, "boot")
    assert boot.index("showAdmin()") < boot.index("loadCertified()")
    show = _function_body(javascript, "showAdmin")
    assert 'getElementById("attention").hidden = true' in show
    assert 'getElementById("idle").hidden = true' in show
    assert "loadCertified" not in show
    assert '"Nothing to sign" : list.length + " to sign"' in load
    assert "certifiedCount = list.length;" in load


def test_window_js_release_dialog_clears_the_pin():
    javascript = _read("window.js")
    release = _function_body(javascript, "releaseLetter")
    assert "adminPost(" in release
    assert "{ pin: field.value }" in release
    assert release.index("adminPost(") < release.index('field.value = "";')
    assert release.index('field.value = "";') < release.index("if (answer === null)")
    assert "loadCertified()" in release and "tickFull()" in release
    bind = _function_body(javascript, "bindRelease")
    close = bind[bind.index('dialog.addEventListener("close"') :]
    assert 'getElementById("release-pin").value = "";' in close
    assert javascript.count("release-pin") == 3
    reject = _function_body(javascript, "rejectLetter")
    assert 'adminPost("certified", button, path, {})' in reject
    assert "loadCertified()" in reject


def _css_rules(css: str) -> list[tuple[str | None, list[str], str]]:
    """Each rule as (its @media prelude or None, its selectors, its body)."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    rules: list[tuple[str | None, list[str], str]] = []
    media: str | None = None
    start = 0
    for match in re.finditer(r"[{}]", css):
        if match[0] == "{":
            prelude = css[start : match.start()].strip()
            if prelude.startswith("@"):
                media = prelude
                start = match.end()
            continue
        head = css[start : match.start()]
        if "{" in head:
            prelude, body = head.split("{", 1)
            selectors = [part.strip() for part in prelude.split(",")]
            rules.append((media, selectors, body))
        elif media is not None:
            media = None
        start = match.end()
    return rules


def _declarations(body: str) -> dict[str, str]:
    return {
        name.strip(): value.strip()
        for name, value in re.findall(r"([a-z-]+)\s*:\s*([^;]+);", body)
    }


def _rule(css: str, selector: str, media: str | None) -> dict[str, str]:
    found = [
        _declarations(body)
        for at, selectors, body in _css_rules(css)
        if at == media and selector in selectors
    ]
    assert len(found) == 1
    return found[0]


def _luminance(colour: str) -> float:
    channels = [int(colour[index : index + 2], 16) / 255 for index in (1, 3, 5)]
    linear = [
        value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
        for value in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(first: str, second: str) -> float:
    light, dark = sorted(
        (_luminance(ROOT_VALUES[first]), _luminance(ROOT_VALUES[second])),
        reverse=True,
    )
    return (light + 0.05) / (dark + 0.05)


def _ring_colour(declarations: dict[str, str]) -> str:
    match = re.fullmatch(r"2px solid var\((--[a-z-]+)\)", declarations["outline"])
    assert match is not None
    assert declarations["outline-offset"] == "2px"
    return match[1]


SMALL = "@media (max-width: 40rem)"
PAPER_AND_BRASS = (
    ".admin-section",
    '[id="plate"]',
    "#plate",
    '[id="letter"]',
    "#letter",
    '[id="compose"]',
    "#compose",
    '[id="release"]',
    "#release",
    '[id="counter-dialog"]',
    "#counter-dialog",
    '[id="admin-confirm"]',
    "#admin-confirm",
)


def test_window_css_rings_wood_in_paper():
    css = _read("window.css")
    wood = [
        _declarations(body)
        for media, selectors, body in _css_rules(css)
        if media is None
        and '[id="columns"]:focus-visible' in selectors
        and ".column :focus-visible" in selectors
    ]
    assert len(wood) == 1
    colour = _ring_colour(wood[0])
    assert colour in ("--paper", "--brass")
    assert _contrast(colour, "--wood") >= 3.0


def test_window_css_rings_paper_and_brass_in_ink():
    css = _read("window.css")
    colour = _ring_colour(_rule(css, ":focus-visible", None))
    assert colour in ("--brass-ink", "--ink")
    assert _contrast(colour, "--paper") >= 3.0
    assert _contrast(colour, "--brass") >= 3.0
    for _media, selectors, body in _css_rules(css):
        for selector in selectors:
            if ":focus-visible" not in selector:
                continue
            if selector.startswith(PAPER_AND_BRASS):
                assert "var(--brass)" not in body
                assert "var(--paper)" not in body


def test_window_css_fills_wide_screens_with_a_grid():
    css = _read("window.css")
    columns = _rule(css, '[id="columns"]', None)
    assert columns["display"] == "grid"
    assert columns["grid-template-columns"] == (
        "repeat(auto-fill, minmax(var(--column-min), 1fr))"
    )
    column = _rule(css, ".column", None)
    for name in ("width", "max-width"):
        assert column.get(name) != "var(--column-min)"


def test_window_css_keeps_the_sideways_row_on_small_screens():
    css = _read("window.css")
    columns = _rule(css, '[id="columns"]', SMALL)
    assert columns["display"] == "flex"
    assert columns["flex-wrap"] == "nowrap"
    assert columns["overflow-x"] == "auto"
    column = _rule(css, ".column", SMALL)
    assert column["flex-shrink"] == "0"
    for name in ("width", "min-width", "max-width"):
        assert column[name] == "var(--column-min)"
    for selector in ('[id="compose-form"]', ".compose-line", ".admin-form"):
        _rule(css, selector, SMALL)


def test_window_js_orders_columns_by_unacked_then_box_id():
    javascript = _read("window.js")
    order = _function_body(javascript, "orderColumns")
    assert "if (a.unacked !== b.unacked) return b.unacked - a.unacked;" in order
    assert "if (a.boxId < b.boxId) return -1;" in order
    assert "if (a.boxId > b.boxId) return 1;" in order
    # The Postmaster column keeps the first place in the busy row.
    assert "busyRow.children[index + 1] !== busy[index].section" in order
    assert "idleRow.children[index] !== idle[index].section" in order
    assert "focus({ preventScroll: true })" in order
    assert order.index("if (!changed) return;") < order.index("busyRow.append(")
    assert "Window " not in javascript
    for text in ("dialog", "inert", "showModal", "close("):
        assert text not in order
    reconcile = _function_body(javascript, "reconcile")
    assert reconcile.index("syncColumns();") < reconcile.index("orderColumns();")
    # A 5-second tick moves only a box that went busy or idle.
    since = _function_body(javascript, "applySince")
    assert "if (placeWaiting) orderColumns();" in since
    assert len(re.findall(r"(?<!function )orderColumns\(\)", javascript)) == 2
    sync = _function_body(javascript, "syncColumn")
    assert "column.unacked = unacked;" in sync
    assert 'column.section.classList.toggle("column-idle", idle);' in sync
    assert "placeWaiting = true;" in sync
    build = _function_body(javascript, "buildColumns")
    for text in ("boxId: box.box_id,", "section: column,", "unacked: 0,"):
        assert text in build


SIGN_SELECTORS = (
    ".door-count",
    ".door-name",
    '[id="attention-clear"]',
    ".attention-item",
    ".postmaster-caption",
)
PAGE_FILES = ("index.html", "window.css", "window.js")


def test_window_js_builds_teller_window_headers():
    javascript = _read("window.js")
    build = _function_body(javascript, "buildColumns")
    # The holder's name, then the box id in parentheses, in smaller type.
    assert 'const name = document.createElement("h2");' in build
    assert 'name.textContent = asText(box.display_name) + " ";' in build
    assert 'idLine.textContent = "(" + asText(box.box_id) + ")";' in build
    assert "name.append(idLine);" in build
    assert 'count.textContent = "No one in line";' in build
    assert "door.append(name, count);" in build
    for text in ("lamp", "serving", "Window "):
        assert text not in build
    assert '" unacked"' not in javascript
    sync = _function_body(javascript, "syncColumn")
    assert (
        'column.count.textContent = unacked === 0 ? "No one in line"'
        ' : unacked + " in line";'
    ) in sync
    assert "Now serving" not in javascript


def test_window_css_styles_the_teller_sign():
    css = _read("window.css")
    assert "@font-face" not in css.lower()
    ledge = _rule(css, ".door::after", None)
    assert ledge["height"] == "10px"
    assert ledge["background"] == "var(--marble)"
    assert ledge["border-top"] == "1px solid var(--paper)"
    door_id = _rule(css, ".door-id", None)
    assert door_id["font-family"] == "var(--font)"
    assert door_id["font-size"] == "0.8rem"
    signed = [
        selectors
        for _media, selectors, body in _css_rules(css)
        if "var(--sign-font)" in body
    ]
    assert signed
    for selectors in signed:
        for selector in selectors:
            assert selector in SIGN_SELECTORS, selector
    for _media, selectors, body in _css_rules(css):
        if any(".door" in selector for selector in selectors):
            assert "gradient" not in body
    assert ".lamp" not in css and "--lamp" not in css
    assert "var(--font)" in _rule(css, ".door", None)["font-family"]


def test_index_html_names_the_back_office():
    html = _read("index.html")
    assert 'id="admin-open">Back office</button>' in html
    assert ">Admin</button>" not in html
    assert '<option value="admin">Admin</option>' in html
    javascript = _read("window.js")
    show = _function_body(javascript, "showAdmin")
    assert 'document.title = "Back office · Agent Post Office";' in show
    assert 'admin: "Admin"' in javascript


def test_page_files_carry_no_postal_service_mark():
    for name in PAGE_FILES:
        text = _read(name).lower()
        for word in ("usps", "eagle", "postal service", "<img", "<svg"):
            assert word not in text, (name, word)


def test_window_css_certified_green_has_text_contrast_on_paper():
    block, _ = _root_and_rest(_read("window.css"))
    declarations = dict(re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;]+);", block))
    light, dark = sorted(
        (
            _luminance(declarations["--certified-green"]),
            _luminance(declarations["--paper"]),
        ),
        reverse=True,
    )
    assert (light + 0.05) / (dark + 0.05) >= 4.5


def test_window_css_styles_the_postmaster_column_and_pill_green():
    css = _read("window.css")
    frame = _rule(css, ".column.column-postmaster", None)
    assert frame["border"] == "6px double var(--certified-green)"
    sign = _rule(css, ".door.door-postmaster", None)
    assert sign["background"] == "var(--certified-green)"
    assert sign["color"] == "var(--paper)"
    letter = _rule(css, ".certified-letter", None)
    assert letter["border-top"] == "0.4rem solid var(--certified-green)"
    for declarations in (frame, sign):
        assert "var(--stamp-red)" not in declarations.values()
    pill = _rule(css, '[id="certified-pill"]', None)
    assert pill["background"] == "var(--certified-green)"
    assert pill["color"] == "var(--paper)"
    assert "border-radius" in pill and "padding" in pill
    assert _rule(css, '[id="certified-pill"][hidden]', None)["display"] == "none"
    signature = _rule(css, '[id="release-signature"]', None)
    assert signature["border-top"] == "1px solid var(--ink)"
    assert signature["color"] == "var(--ink)"


def test_index_html_has_the_counter_control_and_dialog():
    html = _read("index.html")
    plate = re.search(r'<header id="plate">.*?</header>', html, re.DOTALL)
    assert plate is not None
    control = re.search(r'<div id="counter">.*?</div>', plate[0], re.DOTALL)
    assert control is not None
    assert plate[0].index('id="certified-count"') < plate[0].index('id="counter"')
    for text in (
        '<p id="counter-status" role="status"><span id="counter-pill" hidden></span></p>',
        '<button type="button" id="counter-open">Open counter</button>',
        '<button type="button" id="counter-close" hidden>Close counter</button>',
        '<p id="counter-message" class="admin-message" role="status" hidden></p>',
    ):
        assert text in control[0]
    dialog = re.search(r'<dialog id="counter-dialog".*?</dialog>', html, re.DOTALL)
    assert dialog is not None
    opening = dialog[0][: dialog[0].index(">") + 1]
    for attribute in (
        'role="dialog"',
        'aria-modal="true"',
        'aria-labelledby="counter-title"',
        'aria-describedby="counter-warning"',
    ):
        assert attribute in opening
    assert '<h2 id="counter-title">Open the counter for 60 minutes</h2>' in dialog[0]
    assert (
        '<p id="counter-warning">Tunnel mail will be delivered before the postmaster'
        " reads it.</p>" in dialog[0]
    )
    form = re.search(
        r'<form id="counter-form" method="dialog">.*?</form>', dialog[0], re.DOTALL
    )
    assert form is not None
    field = re.search(r'<input [^>]*id="counter-pin"[^>]*>', form[0])
    assert field is not None
    for attribute in (
        'type="password"',
        'inputmode="numeric"',
        'autocomplete="off"',
        'maxlength="4"',
        'pattern="[0-9]{4}"',
        "required",
    ):
        assert attribute in field[0]
    assert '<label for="counter-pin">PIN</label>' in form[0]
    signature = '<p id="counter-signature">Your PIN is your signature.</p>'
    message = '<p id="counter-dialog-message" role="alert" hidden></p>'
    assert form[0].index(field[0]) < form[0].index(signature) < form[0].index(message)
    assert '<button type="submit" id="counter-yes">Open</button>' in form[0]
    assert '<button type="button" id="counter-cancel">Cancel</button>' in form[0]


def test_window_js_has_the_counter():
    javascript = _read("window.js")
    for text in (
        '"/api/counter"',
        '"/api/admin/counter/open"',
        '"/api/admin/counter/close"',
        '"Counter open"',
        '"Open until "',
        '" min left"',
    ):
        assert text in javascript
    assert javascript.count("setInterval(") == 2
    assert re.search(r"\b(alert|confirm|prompt)\s*\(", javascript) is None
    render = _function_body(javascript, "renderCounter")
    assert "pill.textContent = " in render
    assert "toLocaleTimeString(" in render
    assert "Math.max(1, Math.ceil(" in render
    assert "pill.title = absoluteTime(until);" in render
    assert 'getElementById("counter-open").hidden = open;' in render
    assert 'getElementById("counter-close").hidden = !open;' in render
    assert "syncAttention();" in render
    load = _function_body(javascript, "loadCounter")
    assert 'fetch("/api/counter")' in load
    assert "showSession();" in load
    opening = _function_body(javascript, "openCounter")
    assert 'adminPost("counter-dialog", button, "/api/admin/counter/open"' in opening
    assert "pin: field.value" in opening
    assert opening.index("adminPost(") < opening.index('field.value = "";')
    assert opening.index('field.value = "";') < opening.index("if (answer === null)")
    assert "renderCounter(answer.open_until)" in opening
    closing = _function_body(javascript, "closeCounter")
    assert 'adminPost("counter", button, "/api/admin/counter/close", {})' in closing
    assert "loadCounter();" in closing
    assert 'getElementById("counter-open").focus()' in closing
    dialog = _function_body(javascript, "openCounterDialog")
    assert dialog.index('"plate").inert = true') < dialog.index("showModal()")
    assert 'getElementById("counter-pin").focus()' in dialog
    bind = _function_body(javascript, "bindCounter")
    close = bind[bind.index('dialog.addEventListener("close"') :]
    assert 'getElementById("counter-pin").value = "";' in close
    assert 'setMessage("counter-dialog", "");' in close
    assert '"plate").inert = false' in close
    assert "trapTab(dialog);" in bind
    assert "bindCounter();" in _function_body(javascript, "bindAdmin")
    tick = _function_body(javascript, "tickSince")
    assert tick.index("loadCounter();") < tick.index("if (busy) return;")
    boot = _function_body(javascript, "boot")
    assert boot.index("showAdmin()") < boot.index("loadCounter()")
    show = _function_body(javascript, "showAdmin")
    assert 'getElementById("counter").hidden = true' in show
    assert "loadCounter" not in show


def test_window_js_lists_the_open_counter_first_in_the_strip():
    javascript = _read("window.js")
    sync = _function_body(javascript, "syncAttention")
    assert sync.index('"Counter open"') < sync.index('"To sign"')
    assert 'attentionItem("Counter open", null' in sync
    assert '"counter-close"' in sync
    assert (
        'getElementById("attention-clear").hidden = list.children.length > 0;' in sync
    )
    item = _function_body(javascript, "attentionItem")
    assert "count === null" in item
    assert 'button.setAttribute("aria-label", label);' in item
    assert 'target.tagName === "BUTTON"' in item


def test_window_js_marks_owed_letters_and_lists_owed_replies():
    javascript = _read("window.js")
    envelope = _function_body(javascript, "fillEnvelope")
    assert 'if (row.owed === true) button.append(tag("owed-tag", "Reply owed"));' in (
        envelope
    )
    stub = _function_body(javascript, "fillStub")
    assert 'tag("owed-tag", "Reply owed")' in stub
    assert "owedLabel(row)" in _function_body(javascript, "stampStub")
    assert '", reply owed"' in _function_body(javascript, "owedLabel")
    sync = _function_body(javascript, "syncAttention")
    assert sync.index('"Flagged"') < sync.index('"Owed replies"')
    assert 'attentionItem("Owed replies", owedCount' in sync
    assert "if (owedCount > 0)" in sync
    load = _function_body(javascript, "loadOwed")
    assert 'fetch("/api/owed")' in load
    assert "syncAttention();" in load
    assert "loadOwed();" in _function_body(javascript, "tickFull")
    assert "loadOwed();" in _function_body(javascript, "boot")
    assert "loadOwed" not in _function_body(javascript, "showAdmin")
    css = _read("window.css")
    assert "order: 2;" in _own_rule(css, ".stub .owed-tag")


def test_window_js_marks_answered_letters_and_lists_troys_answers():
    javascript = _read("window.js")
    envelope = _function_body(javascript, "fillEnvelope")
    owed = envelope.index('if (row.owed === true) button.append(tag("owed-tag"')
    answered = envelope.index(
        'else if (isAnswered(row)) button.append(tag("answered-tag", "Answered"));'
    )
    assert owed < answered
    assert "Reply wanted" not in envelope
    assert "answered-tag" not in _function_body(javascript, "fillStub")
    assert (
        "return row.response_expected === true && row.owed !== true;"
        in _function_body(javascript, "isAnswered")
    )
    label = _function_body(javascript, "replyLabel")
    assert 'return isAnswered(row) ? ", answered" : owedLabel(row);' in label
    sync = _function_body(javascript, "syncAttention")
    needs = sync.index('attentionItem("Needs your answer", toAnswerCount')
    assert sync.index('"Counter open"') < needs < sync.index('"To sign"')
    assert 'const troyColumn = columnByBox.get("troy");' in sync
    assert "troyColumn.section" in sync
    load = _function_body(javascript, "loadOwed")
    assert 'if (typeof answer.to_answer !== "number") return;' in load
    assert "toAnswerCount = answer.to_answer;" in load
    css = _read("window.css")
    tag = _own_rule(css, ".answered-tag")
    assert "grid-area: owed;" in tag
    assert "background: var(--marble);" in tag
    assert "--stamp-red" not in tag


def test_compose_offers_reply_wanted_unticked():
    # The exact tag carries no `checked`.
    html = _read("index.html")
    form = re.search(r'<form id="compose-form".*?</form>', html, re.DOTALL)
    assert form is not None
    assert (
        '<input type="checkbox" id="compose-reply-wanted">\n'
        '<label for="compose-reply-wanted">Reply wanted</label>'
    ) in form[0]
    javascript = _read("window.js")
    send = _function_body(javascript, "sendLetter")
    assert (
        'response_expected: document.getElementById("compose-reply-wanted").checked,'
        in send
    )
    ok = send.index("if (response.ok) {")
    assert send.index("tickFull();", ok) < send.index("return;", ok)
    # The form reset unticks it; a reply never ticks it.
    assert 'getElementById("compose-form").reset();' in _function_body(
        javascript, "resetCompose"
    )
    assert "reply-wanted" not in _function_body(javascript, "applyPrefill")
    assert "reply-wanted" not in _function_body(javascript, "replyFrom")


def test_window_css_styles_the_counter_pill_red():
    css = _read("window.css")
    pill = _rule(css, '[id="counter-pill"]', None)
    assert pill["background"] == "var(--stamp-red)"
    assert pill["color"] == "var(--paper)"
    assert "border-radius" in pill and "padding" in pill
    assert "var(--certified-green)" not in pill.values()
    for selector in ('[id="counter"]', '[id="counter-pill"]'):
        assert _rule(css, f"{selector}[hidden]", None)["display"] == "none"
    row = _rule(css, '[id="counter"]', None)
    assert row["flex-basis"] == "100%"
    assert int(row["order"]) < int(_rule(css, '[id="attention"]', None)["order"])
    button = _rule(css, '[id="counter-open"]', None)
    assert button == _rule(css, '[id="compose-open"]', None)
    assert '[id="counter-close"]' in next(
        selectors
        for _at, selectors, _body in _css_rules(css)
        if '[id="counter-open"]' in selectors and '[id="compose-open"]' in selectors
    )
