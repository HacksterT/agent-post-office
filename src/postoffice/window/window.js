"use strict";

(function () {
  const columnByBox = new Map();
  const rows = new Map();
  const buttons = new Map();
  const collapsing = new Set();
  let newest = null;
  let busy = false;
  let fullWaiting = false;
  let epoch = 0;
  let opener = null;
  let letterToken = 0;
  let currentLetter = null;
  let csrf = null;
  let canSend = false;
  let sendReason = "";
  let inReplyTo = null;
  let composeOpener = null;
  let composeToken = 0;
  let sending = false;
  let started = false;
  let sessionLoaded = false;
  let confirmAction = null;
  let confirmOpener = null;
  let confirmSection = null;
  let confirmGo = false;
  let repoBeforeAdmin = null;
  let releaseId = null;
  let certifiedCount = 0;
  let placeWaiting = false;
  let flaggedCount = 0;
  let owedCount = 0;
  let owedByBox = {};
  let toAnswerCount = 0;
  let releaseOpener = null;
  let counterUntil = null;

  function asText(value) {
    if (value == null) return "";
    return String(value);
  }

  function fileWord(value) {
    if (value == null) return "unknown";
    return String(value);
  }

  function keyOf(row) {
    return row.message_id + "\n" + row.recipient_box;
  }

  function clearChildren(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function showBanner(text) {
    const banner = document.getElementById("banner");
    banner.textContent = text;
    banner.hidden = false;
  }

  const SESSION_ENDED = "Session ended: open the link postoffice window printed.";
  const STOPPED = "The window server stopped answering.";
  const NOT_DRAWN = "The page could not draw the mail. Reload to try again.";
  const SUMMARY_MAX = 200;
  const NO_SESSION = "The page has no session yet. Reload to try again.";
  const DESTINATION_WORDS = {
    keychain: "the Keychain",
    token_file: "the token file",
  };

  function showSession() {
    showBanner(SESSION_ENDED);
  }

  function showStopped() {
    showBanner(STOPPED);
  }

  function clearBanner() {
    const banner = document.getElementById("banner");
    banner.textContent = "";
    banner.hidden = true;
  }

  function absoluteTime(value) {
    if (value == null) return "";
    const parsed = new Date(value);
    if (Number.isNaN(parsed.getTime())) return String(value);
    return parsed.toLocaleString();
  }

  function relativeLabel(value) {
    if (value == null) return { text: "", title: "" };
    const parsed = new Date(value);
    if (Number.isNaN(parsed.getTime())) {
      const raw = String(value);
      return { text: raw, title: raw };
    }
    const title = parsed.toLocaleString();
    const elapsed = Date.now() - parsed.getTime();
    if (elapsed < 60000) return { text: "just now", title: title };
    const minutes = Math.floor(elapsed / 60000);
    if (minutes < 60) return { text: minutes + "m ago", title: title };
    const hours = Math.floor(elapsed / 3600000);
    if (hours < 24) return { text: hours + "h ago", title: title };
    const days = Math.floor(elapsed / 86400000);
    return { text: days + "d ago", title: title };
  }

  function stateName(row) {
    if (row.acked_at != null) return "envelope-handled";
    if (row.read_at != null) return "envelope-opened";
    return "envelope-sealed";
  }

  function screeningOf(item) {
    const screening = item.screening;
    if (screening == null) return null;
    if (screening.status !== "flagged" && screening.status !== "unscreened") {
      return null;
    }
    const rules = Array.isArray(screening.rules) ? screening.rules : [];
    return {
      flagged: screening.status === "flagged",
      rules: rules.map(asText).join(", "),
      reason: asText(screening.reason),
      review: typeof screening.review === "string" ? screening.review : null,
    };
  }

  function screeningLabel(screening) {
    if (screening == null) return "";
    if (!screening.flagged) return ", unscreened";
    let label = ", flagged by the postmaster";
    if (screening.rules !== "") label += ": " + screening.rules;
    return label;
  }

  const KIND_WORDS = { note: "Note", task: "Task", admin: "Admin" };

  function kindWord(kind) {
    return KIND_WORDS[kind] || asText(kind);
  }

  // The postmark carries who sent the letter and when, in one small box.
  function postmark(sender, created) {
    const mark = document.createElement("span");
    mark.className = "postmark";
    const from = document.createElement("span");
    from.className = "postmark-sender";
    from.textContent = asText(sender);
    const when = document.createElement("time");
    when.className = "when";
    const rel = relativeLabel(created);
    when.textContent = rel.text;
    when.title = rel.title;
    mark.append(from, document.createTextNode(" · "), when);
    return mark;
  }

  // Kind and repo share one tag shape, so every letter reads the same way.
  function tag(className, text) {
    const node = document.createElement("span");
    node.className = "tag " + className;
    node.textContent = text;
    return node;
  }

  function fillEnvelope(button, row, dropIn) {
    const screening = screeningOf(row);
    button.className = "envelope " + stateName(row);
    if (dropIn) button.className += " envelope-drop";
    button.setAttribute(
      "aria-label",
      "From " +
        asText(row.sender_box) +
        ": " +
        asText(row.summary) +
        (row.read_at == null ? ", unopened" : ", opened") +
        screeningLabel(screening) +
        replyLabel(row),
    );
    clearChildren(button);

    const summary = document.createElement("span");
    summary.className = "summary";
    summary.textContent = asText(row.summary);

    button.append(
      postmark(row.sender_box, row.created_at),
      tag("kind-tag kind-" + asText(row.kind), kindWord(row.kind)),
      summary,
    );

    if (typeof row.recipient_repo === "string") {
      button.append(tag("repo-tag", row.recipient_repo));
    }
    if (row.kind === "task" && typeof row.task_state === "string") {
      const state = document.createElement("span");
      state.className = "task-state";
      state.textContent = row.task_state;
      button.append(state);
    }
    if (row.has_files === true) {
      const clip = document.createElement("span");
      clip.className = "clip";
      clip.setAttribute("aria-hidden", "true");
      clip.textContent = "📎";
      button.append(clip);
    }
    if (screening != null && screening.flagged) {
      const flag = document.createElement("span");
      flag.className = "flag-mark";
      flag.textContent = "Flagged";
      if (screening.rules !== "") {
        const rules = document.createElement("span");
        rules.className = "flag-rules";
        rules.textContent = screening.rules;
        flag.append(rules);
      }
      button.append(flag);
    }
    if (screening != null && !screening.flagged) {
      const quiet = document.createElement("span");
      quiet.className = "unscreened-mark";
      quiet.textContent = "Unscreened";
      button.append(quiet);
    }
    if (row.owed === true) button.append(tag("owed-tag", "Reply owed"));
    else if (isAnswered(row)) button.append(tag("answered-tag", "Answered"));
  }

  // A letter that asked for a reply its recipient has not sent yet.
  function owedLabel(row) {
    return row.owed === true ? ", reply owed" : "";
  }

  // A letter that asked for a reply its recipient has since sent.
  function isAnswered(row) {
    return row.response_expected === true && row.owed !== true;
  }

  // An envelope's reply state: still owed, or answered.
  function replyLabel(row) {
    return isAnswered(row) ? ", answered" : owedLabel(row);
  }

  // A stub is an acked letter's one-line receipt in its column's drawer.
  function fillStub(button, row) {
    button.className = "stub";
    clearChildren(button);

    const sender = document.createElement("span");
    sender.className = "sender";
    sender.textContent = asText(row.sender_box);

    const summary = document.createElement("span");
    summary.className = "summary";
    summary.textContent = asText(row.summary);

    const mark = document.createElement("span");
    mark.className = "handled-mark";
    mark.textContent = "HANDLED ";
    const when = document.createElement("time");
    when.className = "handled-when";
    mark.append(when);

    button.append(sender, summary, mark);
    if (row.owed === true) button.append(tag("owed-tag", "Reply owed"));
    stampStub(button, row);
  }

  function stampStub(button, row) {
    const rel = relativeLabel(row.acked_at);
    const when = button.querySelector(".handled-when");
    when.textContent = rel.text;
    when.title = rel.title;
    button.setAttribute(
      "aria-label",
      "From " +
        asText(row.sender_box) +
        ": " +
        asText(row.summary) +
        screeningLabel(screeningOf(row)) +
        owedLabel(row) +
        ", handled " +
        rel.text,
    );
  }

  function isStub(key) {
    return buttons.get(key).classList.contains("stub");
  }

  function createLetter(key, row, dropIn) {
    const button = document.createElement("button");
    button.type = "button";
    button.addEventListener("click", function () {
      opener = button;
      loadLetter(rows.get(key).message_id);
    });
    rows.set(key, row);
    buttons.set(key, button);
    if (row.acked_at != null) fillStub(button, row);
    else fillEnvelope(button, row, dropIn);
    return button;
  }

  function placeKey(boxId, key) {
    if (isStub(key)) addStub(boxId, key);
    else addKey(boxId, key);
  }

  // Envelopes run oldest first.
  function addKey(boxId, key) {
    const column = columnByBox.get(boxId);
    const id = rows.get(key).message_id;
    let index = 0;
    while (
      index < column.keys.length &&
      rows.get(column.keys[index]).message_id <= id
    ) {
      index += 1;
    }
    column.keys.splice(index, 0, key);
    const before = column.list.children[index] || null;
    column.list.insertBefore(buttons.get(key), before);
  }

  function stubBefore(row, other) {
    if (row.acked_at !== other.acked_at) return row.acked_at > other.acked_at;
    return row.message_id > other.message_id;
  }

  // Stubs run newest acked first.
  function addStub(boxId, key) {
    const column = columnByBox.get(boxId);
    const row = rows.get(key);
    let index = 0;
    while (
      index < column.stubKeys.length &&
      stubBefore(rows.get(column.stubKeys[index]), row)
    ) {
      index += 1;
    }
    column.stubKeys.splice(index, 0, key);
    const before = column.stubList.children[index] || null;
    column.stubList.insertBefore(buttons.get(key), before);
  }

  function dropFromColumn(column, key) {
    let index = column.keys.indexOf(key);
    if (index !== -1) column.keys.splice(index, 1);
    index = column.stubKeys.indexOf(key);
    if (index !== -1) column.stubKeys.splice(index, 1);
  }

  function removeKey(key) {
    const row = rows.get(key);
    dropFromColumn(columnByBox.get(row.recipient_box), key);
    collapsing.delete(key);
    buttons.get(key).remove();
    buttons.delete(key);
    rows.delete(key);
  }

  // An envelope whose letter was acked collapses, then becomes a stub. With no
  // animation (reduced motion) it moves at once; a collapse still running at
  // the next full refresh is settled there.
  function collapse(key) {
    const button = buttons.get(key);
    const row = rows.get(key);
    collapsing.add(key);
    button.className = "envelope " + stateName(row) + " envelope-collapse";
    function done() {
      if (collapsing.has(key) && buttons.get(key) === button) settle(key);
    }
    button.addEventListener("animationend", done, { once: true });
    button.addEventListener("animationcancel", done, { once: true });
    if (getComputedStyle(button).animationName === "none") settle(key);
  }

  function settle(key) {
    collapsing.delete(key);
    const button = buttons.get(key);
    const row = rows.get(key);
    const column = columnByBox.get(row.recipient_box);
    dropFromColumn(column, key);
    fillStub(button, row);
    addStub(row.recipient_box, key);
    if (opener === button && !column.open) opener = column.toggle;
    syncColumn(row.recipient_box);
  }

  function syncColumn(boxId) {
    const column = columnByBox.get(boxId);
    let unacked = 0;
    for (let index = 0; index < column.keys.length; index += 1) {
      if (rows.get(column.keys[index]).acked_at == null) unacked += 1;
    }
    column.unacked = unacked;
    column.count.textContent = unacked === 0 ? "No one in line" : unacked + " in line";
    // A box with no one in line shrinks to its sign and moves to the idle row.
    const idle = unacked === 0;
    if (column.section.classList.contains("column-idle") !== idle) {
      column.section.classList.toggle("column-idle", idle);
      placeWaiting = true;
    }
    const handled = column.stubKeys.length;
    column.empty.hidden = column.keys.length + handled !== 0;
    column.drawer.hidden = handled === 0;
    column.toggle.textContent =
      handled + " handled · " + (column.open ? "hide" : "show");
    column.toggle.setAttribute("aria-expanded", column.open ? "true" : "false");
    column.stubList.hidden = !column.open;
  }

  function syncColumns() {
    for (const boxId of columnByBox.keys()) syncColumn(boxId);
    syncAttention();
  }

  // The Postmaster column stays first; boxes with letters in line follow by
  // unacked count, highest first, then box id. Boxes with no one in line sit
  // in the idle row by box id. Focus inside either row survives the move.
  function orderColumns() {
    placeWaiting = false;
    const busyRow = document.getElementById("columns");
    const idleRow = document.getElementById("idle");
    const order = Array.from(columnByBox.values());
    order.sort(function (a, b) {
      if (a.unacked !== b.unacked) return b.unacked - a.unacked;
      if (a.boxId < b.boxId) return -1;
      if (a.boxId > b.boxId) return 1;
      return 0;
    });
    const busy = order.filter(function (column) {
      return column.unacked > 0;
    });
    const idle = order.filter(function (column) {
      return column.unacked === 0;
    });
    let changed = false;
    for (let index = 0; index < busy.length; index += 1) {
      if (busyRow.children[index + 1] !== busy[index].section) changed = true;
    }
    for (let index = 0; index < idle.length; index += 1) {
      if (idleRow.children[index] !== idle[index].section) changed = true;
    }
    if (!changed) return;
    const focused = document.activeElement;
    const inside =
      focused !== null && (busyRow.contains(focused) || idleRow.contains(focused));
    for (let index = 0; index < busy.length; index += 1) {
      busyRow.append(busy[index].section);
    }
    for (let index = 0; index < idle.length; index += 1) {
      idleRow.append(idle[index].section);
    }
    if (inside && document.activeElement !== focused) {
      focused.focus({ preventScroll: true });
    }
    idleRow.hidden = idle.length === 0;
  }

  // The Postmaster column lists each flagged letter on the counter once, for
  // the owner's information; the letter itself stays in its recipients' boxes.
  function syncFlagged() {
    const letters = new Map();
    for (const row of rows.values()) {
      const screening = screeningOf(row);
      if (screening === null || !screening.flagged || screening.review !== null) continue;
      const entry = letters.get(row.message_id);
      if (entry === undefined) {
        letters.set(row.message_id, { row: row, to: [row.recipient_box], rules: screening.rules });
      } else {
        entry.to.push(row.recipient_box);
      }
    }
    const ordered = Array.from(letters.values());
    ordered.sort(function (a, b) {
      if (a.row.message_id > b.row.message_id) return -1;
      if (a.row.message_id < b.row.message_id) return 1;
      return 0;
    });
    const list = document.getElementById("flagged-list");
    clearChildren(list);
    for (let index = 0; index < ordered.length; index += 1) {
      const entry = ordered[index];
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "stub flagged-stub";
      const line = document.createElement("span");
      line.className = "sender";
      line.textContent = asText(entry.row.sender_box) + " to " + entry.to.sort().join(", ");
      const summary = document.createElement("span");
      summary.className = "summary";
      summary.textContent = asText(entry.row.summary);
      const rules = document.createElement("span");
      rules.className = "flag-rules";
      rules.textContent = entry.rules === "" ? "Flagged" : "Flagged: " + entry.rules;
      button.append(line, summary, rules);
      button.setAttribute(
        "aria-label",
        "Flagged letter from " + asText(entry.row.sender_box) + ": " + asText(entry.row.summary),
      );
      const messageId = entry.row.message_id;
      button.addEventListener("click", function () {
        opener = button;
        loadLetter(messageId);
      });
      item.append(button);
      list.append(item);
    }
    document.getElementById("flagged-empty").hidden = ordered.length > 0;
    flaggedCount = ordered.length;
    syncAttention();
  }

  // The strip under the plate: only what is waiting, each with a red light.
  // Each item jumps to its column; one with no count (the open counter) has
  // a button as its target and focuses it.
  function attentionItem(label, count, target) {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "attention-item";
    const light = document.createElement("span");
    light.className = "attention-light";
    light.setAttribute("aria-hidden", "true");
    const name = document.createElement("span");
    name.className = "attention-name";
    name.textContent = label;
    button.append(light, name);
    if (count === null) {
      button.setAttribute("aria-label", label);
    } else {
      const number = document.createElement("span");
      number.className = "attention-count";
      number.textContent = String(count);
      button.append(number);
      button.setAttribute("aria-label", label + ": " + count);
    }
    button.addEventListener("click", function () {
      if (target.tagName === "BUTTON") {
        target.focus();
        return;
      }
      target.scrollIntoView({ block: "start", behavior: "smooth" });
      const focusable = target.querySelector("h2");
      if (focusable !== null) {
        focusable.tabIndex = -1;
        focusable.focus({ preventScroll: true });
      }
    });
    item.append(button);
    return item;
  }

  function syncAttention() {
    const list = document.getElementById("attention-list");
    clearChildren(list);
    const postmaster = document.getElementById("postmaster");
    if (counterUntil !== null) {
      list.append(
        attentionItem("Counter open", null, document.getElementById("counter-close"))
      );
    }
    const troyColumn = columnByBox.get("troy");
    if (toAnswerCount > 0 && troyColumn !== undefined) {
      list.append(attentionItem("Needs your answer", toAnswerCount, troyColumn.section));
    }
    if (certifiedCount > 0) list.append(attentionItem("To sign", certifiedCount, postmaster));
    if (flaggedCount > 0) list.append(attentionItem("Flagged", flaggedCount, postmaster));
    if (owedCount > 0) {
      list.append(attentionItem("Owed replies", owedCount, owedTarget() || postmaster));
    }
    const waiting = Array.from(columnByBox.values()).filter(function (column) {
      return column.unacked > 0;
    });
    waiting.sort(function (a, b) {
      if (a.unacked !== b.unacked) return b.unacked - a.unacked;
      return a.boxId < b.boxId ? -1 : 1;
    });
    for (let index = 0; index < waiting.length; index += 1) {
      const column = waiting[index];
      list.append(attentionItem(column.name, column.unacked, column.section));
    }
    document.getElementById("attention-clear").hidden = list.children.length > 0;
  }

  // The column of the box that owes the most overdue replies (then by box id).
  function owedTarget() {
    let best = null;
    for (const [boxId, count] of Object.entries(owedByBox)) {
      const column = columnByBox.get(boxId);
      if (column === undefined || typeof count !== "number" || count < 1) continue;
      const better =
        best === null || count > best.count || (count === best.count && boxId < best.boxId);
      if (better) best = { boxId: boxId, count: count, section: column.section };
    }
    return best === null ? null : best.section;
  }

  // Overdue owed replies and the letters waiting on troy's answer, the same
  // counts glance prints. A failed read leaves the strip as it was.
  async function loadOwed() {
    let response = null;
    try {
      response = await fetch("/api/owed");
    } catch (error) {
      return;
    }
    if (isDenied(response)) {
      showSession();
      return;
    }
    if (!isOk(response)) return;
    let answer = null;
    try {
      answer = await response.json();
    } catch (error) {
      return;
    }
    if (answer === null || typeof answer !== "object") return;
    if (typeof answer.owed !== "number") return;
    if (answer.boxes === null || typeof answer.boxes !== "object") return;
    if (typeof answer.to_answer !== "number") return;
    owedCount = answer.owed;
    owedByBox = answer.boxes;
    toAnswerCount = answer.to_answer;
    syncAttention();
  }

  function refreshTimes() {
    for (const [key, button] of buttons) {
      if (isStub(key)) {
        stampStub(button, rows.get(key));
        continue;
      }
      const when = button.querySelector(".when");
      const rel = relativeLabel(rows.get(key).created_at);
      when.textContent = rel.text;
      when.title = rel.title;
    }
  }

  function maxMessageId(mailRows) {
    let max = null;
    for (let index = 0; index < mailRows.length; index += 1) {
      const id = mailRows[index].message_id;
      if (max === null || id > max) max = id;
    }
    return max;
  }

  function buildColumns(boxList) {
    const row = document.getElementById("columns");
    for (let index = 0; index < boxList.length; index += 1) {
      const box = boxList[index];
      const column = document.createElement("section");
      column.className = "column";

      const door = document.createElement("div");
      door.className = "door";

      const name = document.createElement("h2");
      name.className = "door-name";
      name.textContent = asText(box.display_name) + " ";
      const idLine = document.createElement("span");
      idLine.className = "door-id";
      idLine.textContent = "(" + asText(box.box_id) + ")";
      name.append(idLine);
      column.id = "box-" + asText(box.box_id);

      const count = document.createElement("span");
      count.className = "door-count";
      count.textContent = "No one in line";

      door.append(name, count);

      const empty = document.createElement("p");
      empty.className = "empty";
      empty.textContent = "No mail.";

      const list = document.createElement("div");
      list.className = "envelopes";

      const drawer = document.createElement("div");
      drawer.className = "handled-drawer";
      drawer.hidden = true;

      const stubList = document.createElement("div");
      stubList.className = "stubs";
      stubList.id = "handled-" + (index + 1);
      stubList.hidden = true;

      const toggle = document.createElement("button");
      toggle.type = "button";
      toggle.className = "handled-toggle";
      toggle.setAttribute("aria-expanded", "false");
      toggle.setAttribute("aria-controls", stubList.id);

      drawer.append(toggle, stubList);
      column.append(door, empty, list, drawer);
      row.append(column);
      const entry = {
        boxId: box.box_id,
        name: asText(box.display_name),
        section: column,
        unacked: 0,
        keys: [],
        stubKeys: [],
        count: count,
        empty: empty,
        list: list,
        drawer: drawer,
        toggle: toggle,
        stubList: stubList,
        open: false,
      };
      toggle.addEventListener("click", function () {
        entry.open = !entry.open;
        syncColumn(box.box_id);
      });
      columnByBox.set(box.box_id, entry);
    }
  }

  function reconcile(mailRows) {
    for (const key of Array.from(collapsing)) settle(key);
    const incoming = new Map();
    for (let index = 0; index < mailRows.length; index += 1) {
      const row = mailRows[index];
      if (!columnByBox.has(row.recipient_box)) continue;
      incoming.set(keyOf(row), row);
    }
    for (const key of Array.from(buttons.keys())) {
      if (!incoming.has(key)) removeKey(key);
    }
    for (const [key, row] of incoming) {
      if (!buttons.has(key)) {
        createLetter(key, row, false);
        placeKey(row.recipient_box, key);
        continue;
      }
      const button = buttons.get(key);
      const before = rows.get(key);
      rows.set(key, row);
      if (!isStub(key)) {
        if (row.acked_at != null) collapse(key);
        else fillEnvelope(button, row, false);
        continue;
      }
      if (row.acked_at == null) {
        dropFromColumn(columnByBox.get(row.recipient_box), key);
        fillEnvelope(button, row, false);
        addKey(row.recipient_box, key);
        continue;
      }
      fillStub(button, row);
      if (row.acked_at !== before.acked_at) {
        dropFromColumn(columnByBox.get(row.recipient_box), key);
        addStub(row.recipient_box, key);
      }
    }
    newest = mailRows.length === 0 ? null : maxMessageId(mailRows);
    refreshTimes();
    syncColumns();
    orderColumns();
    syncFlagged();
  }

  function applySince(mailRows) {
    const fresh = [];
    for (let index = 0; index < mailRows.length; index += 1) {
      const row = mailRows[index];
      if (!columnByBox.has(row.recipient_box)) continue;
      if (buttons.has(keyOf(row))) continue;
      fresh.push(row);
    }
    fresh.sort(function (a, b) {
      if (a.message_id < b.message_id) return -1;
      if (a.message_id > b.message_id) return 1;
      if (a.recipient_box < b.recipient_box) return -1;
      if (a.recipient_box > b.recipient_box) return 1;
      return 0;
    });
    for (let index = 0; index < fresh.length; index += 1) {
      const row = fresh[index];
      const key = keyOf(row);
      createLetter(key, row, row.acked_at == null);
      placeKey(row.recipient_box, key);
    }
    const top = maxMessageId(mailRows);
    if (top !== null && (newest === null || top > newest)) newest = top;
    refreshTimes();
    syncColumns();
    if (placeWaiting) orderColumns();
    syncFlagged();
  }

  // A since response that began before a full reload was scheduled is dropped.
  async function applyResponse(response, isFull, seen) {
    if (!isFull && seen !== epoch) return;
    if (response.status === 401) {
      showSession();
      return;
    }
    if (!response.ok) {
      showStopped();
      return;
    }
    const mailRows = await response.json();
    if (!isFull && seen !== epoch) return;
    clearBanner();
    try {
      if (isFull) reconcile(mailRows);
      else applySince(mailRows);
    } catch {
      showBanner(NOT_DRAWN);
    }
  }

  function finish() {
    busy = false;
    if (fullWaiting) runFull();
  }

  function runSince() {
    busy = true;
    const seen = epoch;
    const url =
      newest === null
        ? "/api/mail"
        : "/api/mail?" + new URLSearchParams({ since: newest }).toString();
    fetch(url)
      .then(function (response) {
        return applyResponse(response, false, seen);
      })
      .catch(function () {
        showStopped();
      })
      .finally(finish);
  }

  function runFull() {
    fullWaiting = false;
    busy = true;
    fetch("/api/mail")
      .then(function (response) {
        return applyResponse(response, true, epoch);
      })
      .catch(function () {
        showStopped();
      })
      .finally(finish);
  }

  function tickSince() {
    loadCounter();
    if (busy) return;
    if (fullWaiting) {
      runFull();
      return;
    }
    runSince();
  }

  function tickFull() {
    epoch += 1;
    fullWaiting = true;
    if (!busy) runFull();
    loadCertified();
    loadOwed();
  }

  function addField(parent, label, value) {
    const row = document.createElement("div");
    row.className = "field";
    const name = document.createElement("span");
    name.className = "field-label";
    name.textContent = label;
    const cell = document.createElement("div");
    cell.className = "field-value";
    cell.textContent = value;
    row.append(name, cell);
    parent.append(row);
  }

  function toLines(deliveries) {
    const wrap = document.createElement("div");
    const list = deliveries || [];
    for (let index = 0; index < list.length; index += 1) {
      const delivery = list[index];
      const line = document.createElement("div");
      line.className = "to-row";
      line.textContent =
        asText(delivery.recipient_box) +
        (delivery.recipient_repo == null ? "" : "@" + asText(delivery.recipient_repo)) +
        ", " +
        (delivery.read_at == null ? "unopened" : "opened " + absoluteTime(delivery.read_at)) +
        ", " +
        (delivery.acked_at == null ? "waiting" : "handled " + absoluteTime(delivery.acked_at));
      wrap.append(line);
    }
    return wrap;
  }

  function addFieldNode(parent, label, node) {
    const row = document.createElement("div");
    row.className = "field";
    const name = document.createElement("span");
    name.className = "field-label";
    name.textContent = label;
    const cell = document.createElement("div");
    cell.className = "field-value";
    cell.append(node);
    row.append(name, cell);
    parent.append(row);
  }

  function appendPart(body, part) {
    if (Object.prototype.hasOwnProperty.call(part, "text")) {
      const pre = document.createElement("pre");
      pre.textContent = asText(part.text);
      body.append(pre);
      return;
    }
    if (Object.prototype.hasOwnProperty.call(part, "data")) {
      const pre = document.createElement("pre");
      pre.textContent = JSON.stringify(part.data, null, 2);
      body.append(pre);
      return;
    }
    if (Object.prototype.hasOwnProperty.call(part, "file")) {
      const file = part.file == null ? {} : part.file;
      const line = document.createElement("p");
      line.className = "enclosure";
      line.textContent =
        "Enclosure: " +
        fileWord(file.filename) +
        ", " +
        fileWord(file.media_type) +
        ", " +
        fileWord(file.size_bytes) +
        " bytes";
      body.append(line);
    }
  }

  function threadButton(item, currentId) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "thread-item";
    if (item.message_id === currentId) {
      button.setAttribute("aria-current", "true");
    }
    const sender = document.createElement("span");
    sender.className = "thread-sender";
    sender.textContent = asText(item.sender_box);
    const summary = document.createElement("span");
    summary.className = "thread-summary";
    summary.textContent = asText(item.summary);
    const when = document.createElement("span");
    when.className = "thread-when";
    when.textContent = absoluteTime(item.created_at);
    button.append(
      sender,
      document.createTextNode(" "),
      summary,
      document.createTextNode(" "),
      when,
    );
    button.addEventListener("click", function () {
      loadLetter(item.message_id);
    });
    return button;
  }

  // The window acks as troy only, so Ack shows only on troy's unacked copy.
  function troyWaiting(message) {
    const list = message.deliveries || [];
    for (let index = 0; index < list.length; index += 1) {
      const delivery = list[index];
      if (delivery.recipient_box === "troy" && delivery.acked_at == null) return true;
    }
    return false;
  }

  function renderLetter(message) {
    currentLetter = message;
    const dialog = document.getElementById("letter");
    if (dialog.open) document.getElementById("letter-close").focus();
    document.getElementById("letter-title").textContent = asText(message.summary);
    document.getElementById("letter-ack").hidden = !troyWaiting(message);
    setMessage("letter", "");
    const body = document.getElementById("letter-body");
    clearChildren(body);

    const fields = document.createElement("div");
    fields.className = "letter-fields";
    addField(fields, "From", asText(message.sender_box));
    addFieldNode(fields, "To", toLines(message.deliveries));
    addField(fields, "Kind", kindWord(message.kind));
    if (message.repo_id != null) addField(fields, "Repo", asText(message.repo_id));
    if (message.task_state != null) {
      addField(fields, "Task state", asText(message.task_state));
    }
    addField(fields, "Sent", absoluteTime(message.created_at));
    const screening = screeningOf(message);
    if (screening != null) {
      let verdict = screening.flagged ? "Flagged" : "Unscreened";
      if (screening.flagged && screening.rules !== "") {
        verdict += ": " + screening.rules;
      }
      addField(fields, "Postmaster", verdict);
      addField(fields, "Reason", screening.reason);
    }
    body.append(fields);
    if (screening != null && screening.flagged) body.append(reviewBar(message, screening));

    const parts = message.parts || [];
    for (let index = 0; index < parts.length; index += 1) {
      appendPart(body, parts[index]);
    }

    // The ids sit under the letter like a signature, out of the way.
    const signature = document.createElement("p");
    signature.className = "letter-signature";
    let ids = "Message " + asText(message.message_id) + " · thread " + asText(message.thread_id);
    if (message.in_reply_to != null) ids += " · in reply to " + asText(message.in_reply_to);
    signature.textContent = ids;
    body.append(signature);

    const thread = message.thread || [];
    if (thread.length < 2) return;
    const caption = document.createElement("h3");
    caption.className = "thread-caption";
    caption.textContent = "In this thread";
    const list = document.createElement("ul");
    list.className = "thread-list";
    for (let index = 0; index < thread.length; index += 1) {
      const item = thread[index];
      const li = document.createElement("li");
      li.append(threadButton(item, message.message_id));
      list.append(li);
    }
    body.append(caption, list);

    if (dialog.open) {
      const current = list.querySelector(".thread-item[aria-current='true']");
      if (current) current.focus();
    }
  }

  const REVIEW_WORDS = { agree: "fair flag", "too-strict": "too strict" };

  // A flagged letter leaves the Postmaster window once Troy marks the flag.
  function reviewBar(message, screening) {
    const bar = document.createElement("div");
    bar.className = "review-bar";
    if (screening.review !== null) {
      bar.textContent = "Reviewed: " + (REVIEW_WORDS[screening.review] || screening.review) + ".";
      return bar;
    }
    const label = document.createElement("span");
    label.textContent = "Was the flag right?";
    bar.append(label);
    const marks = [
      ["agree", "Fair flag"],
      ["too-strict", "Too strict"],
    ];
    for (let index = 0; index < marks.length; index += 1) {
      const mark = marks[index][0];
      const button = document.createElement("button");
      button.type = "button";
      button.className = "review-button";
      button.textContent = marks[index][1];
      button.addEventListener("click", function () {
        reviewLetter(button, message.message_id, mark);
      });
      bar.append(button);
    }
    return bar;
  }

  async function reviewLetter(button, messageId, mark) {
    const path = "/api/admin/screenings/" + encodeURIComponent(messageId) + "/review";
    const answer = await adminPost("letter", button, path, { mark: mark });
    if (answer === null) return;
    tickFull();
    loadLetter(messageId);
  }

  async function ackLetter() {
    if (currentLetter === null) return;
    const messageId = currentLetter.message_id;
    const button = document.getElementById("letter-ack");
    const answer = await adminPost("letter", button, "/api/ack", { message_id: messageId });
    if (answer === null) return;
    document.getElementById("letter").close();
    tickFull();
  }

  async function loadLetter(messageId) {
    const token = ++letterToken;
    let response;
    try {
      response = await fetch(
        "/api/messages/" + encodeURIComponent(messageId),
      );
    } catch (error) {
      if (token !== letterToken) return;
      showStopped();
      return;
    }
    if (token !== letterToken) return;
    if (response.status === 401) {
      showSession();
      return;
    }
    if (!response.ok) {
      showStopped();
      return;
    }
    let message;
    try {
      message = await response.json();
    } catch (error) {
      if (token !== letterToken) return;
      showStopped();
      return;
    }
    if (token !== letterToken) return;
    clearBanner();
    renderLetter(message);
    const dialog = document.getElementById("letter");
    if (!dialog.open) {
      document.getElementById("columns").inert = true;
      document.getElementById("plate").inert = true;
      dialog.showModal();
    }
  }

  function focusableControls(dialog) {
    const nodes = dialog.querySelectorAll("button, input, select, textarea");
    const items = [];
    for (let index = 0; index < nodes.length; index += 1) {
      if (!nodes[index].disabled) items.push(nodes[index]);
    }
    return items;
  }

  function trapTab(dialog) {
    dialog.addEventListener("keydown", function (event) {
      if (event.key !== "Tab" || !dialog.open) return;
      const items = focusableControls(dialog);
      if (items.length === 0) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    });
  }

  function bindDialog() {
    const dialog = document.getElementById("letter");
    document.getElementById("letter-close").addEventListener("click", function () {
      dialog.close();
    });
    document.getElementById("letter-ack").addEventListener("click", ackLetter);
    document.getElementById("letter-reply").addEventListener("click", function () {
      if (currentLetter === null) return;
      const prefill = replyFrom(currentLetter);
      composeOpener = opener;
      dialog.close();
      openCompose(prefill);
    });
    dialog.addEventListener("close", function () {
      document.getElementById("columns").inert = false;
      document.getElementById("plate").inert = false;
      setMessage("letter", "");
      letterToken += 1;
      const target =
        opener !== null && opener.isConnected
          ? opener
          : document.getElementById("columns");
      target.focus();
    });
    trapTab(dialog);
  }

  function syncPen() {
    const text = canSend ? "" : sendReason;
    const write = document.getElementById("compose-open");
    const reply = document.getElementById("letter-reply");
    const ack = document.getElementById("letter-ack");
    write.disabled = !canSend;
    reply.disabled = !canSend;
    ack.disabled = !canSend;
    ack.title = canSend ? "" : sendReason;
    write.title = text;
    reply.title = text;
    const reason = document.getElementById("compose-reason");
    reason.textContent = text;
    reason.hidden = text === "";
  }

  function applySendState(state) {
    csrf = typeof state.csrf === "string" && state.csrf !== "" ? state.csrf : null;
    canSend = csrf !== null && state.can_send === true;
    sendReason = typeof state.reason === "string" ? state.reason : "";
    syncPen();
  }

  function retrySession() {
    showStopped();
    if (sessionLoaded) return;
    setTimeout(loadSession, 5000);
  }

  function loadSession() {
    if (sessionLoaded) return;
    fetch("/api/session")
      .then(function (response) {
        if (response.status === 401) {
          showSession();
          return null;
        }
        if (!response.ok) {
          retrySession();
          return null;
        }
        return response.json().then(function (state) {
          applySendState(state);
          sessionLoaded = true;
        });
      })
      .catch(function () {
        retrySession();
      });
  }

  function codePoints(value) {
    return Array.from(value);
  }

  function replyFrom(message) {
    const summary = "Re: " + asText(message.summary);
    return {
      to: asText(message.sender_box),
      repo: typeof message.repo_id === "string" ? message.repo_id : "",
      kind: message.kind === "task" || message.kind === "admin" ? message.kind : "note",
      summary: codePoints(summary).slice(0, SUMMARY_MAX).join(""),
      inReplyTo: asText(message.message_id),
    };
  }

  function addOption(select, value, label) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    select.append(option);
  }

  // A value the lists lack (an inactive sender, say) is added, never
  // silently swapped for the first choice; the server judges it.
  function chooseOption(select, value) {
    for (let index = 0; index < select.options.length; index += 1) {
      if (select.options[index].value === value) {
        select.value = value;
        return;
      }
    }
    addOption(select, value, value);
    select.value = value;
  }

  function addRecipient(group, value, text, checked) {
    const box = document.createElement("input");
    box.type = "checkbox";
    box.value = value;
    box.checked = checked;
    const name = document.createElement("span");
    name.textContent = text;
    const label = document.createElement("label");
    label.append(box, name);
    group.append(label);
  }

  function boxInputs() {
    return document.getElementById("compose-to").querySelectorAll("input");
  }

  function fillBoxes(boxList) {
    const group = document.getElementById("compose-to");
    const labels = group.querySelectorAll("label");
    for (let index = 0; index < labels.length; index += 1) {
      labels[index].remove();
    }
    for (let index = 0; index < boxList.length; index += 1) {
      const box = boxList[index];
      const boxId = asText(box.box_id);
      const label = asText(box.display_name) + " (" + boxId + ")";
      addRecipient(group, boxId, label, false);
    }
  }

  // A reply ticks only the sender. A sender the list lacks (an inactive box)
  // is added ticked, as chooseOption does; the server judges it.
  function tickOnly(value) {
    const inputs = boxInputs();
    let found = false;
    for (let index = 0; index < inputs.length; index += 1) {
      inputs[index].checked = inputs[index].value === value;
      if (inputs[index].checked) found = true;
    }
    if (!found) {
      addRecipient(document.getElementById("compose-to"), value, value, true);
    }
  }

  function tickedBoxes() {
    const inputs = boxInputs();
    const ticked = [];
    for (let index = 0; index < inputs.length; index += 1) {
      if (inputs[index].checked) ticked.push(inputs[index].value);
    }
    return ticked;
  }

  function fillRepos(repoList) {
    const select = document.getElementById("compose-repo");
    clearChildren(select);
    addOption(select, "", "none");
    for (let index = 0; index < repoList.length; index += 1) {
      const repo = repoList[index];
      const repoId = asText(repo.repo_id);
      const about = asText(repo.description);
      addOption(select, repoId, about === "" ? repoId : repoId + " (" + about + ")");
    }
  }

  function updateCount() {
    const summary = document.getElementById("compose-summary");
    document.getElementById("compose-count").textContent =
      codePoints(summary.value).length + "/" + SUMMARY_MAX;
  }

  function showComposeError(text) {
    const error = document.getElementById("compose-error");
    error.textContent = text;
    error.hidden = false;
  }

  function clearComposeError() {
    const error = document.getElementById("compose-error");
    error.textContent = "";
    error.hidden = true;
  }

  function showToError(text) {
    const error = document.getElementById("compose-to-error");
    error.textContent = text;
    error.hidden = false;
  }

  function clearToError() {
    const error = document.getElementById("compose-to-error");
    error.textContent = "";
    error.hidden = true;
  }

  // Admin mail never carries a repo: choosing Admin empties and disables Repo,
  // and leaving Admin restores the repo chosen before if it is still listed.
  function syncRepoToKind() {
    const repo = document.getElementById("compose-repo");
    const isAdmin = document.getElementById("compose-kind").value === "admin";
    if (isAdmin && !repo.disabled) {
      repoBeforeAdmin = repo.value;
    } else if (!isAdmin && repo.disabled) {
      let restore = "";
      for (let index = 0; index < repo.options.length; index += 1) {
        if (repo.options[index].value === repoBeforeAdmin) {
          restore = repoBeforeAdmin;
        }
      }
      repo.value = restore;
      repoBeforeAdmin = null;
    }
    if (isAdmin) repo.value = "";
    repo.disabled = isAdmin;
    const note = document.getElementById("compose-repo-note");
    note.textContent = "Admin letters carry no repo.";
    note.hidden = !isAdmin;
  }

  function resetCompose() {
    document.getElementById("compose-form").reset();
    inReplyTo = null;
    const line = document.getElementById("compose-reply");
    line.textContent = "";
    line.hidden = true;
    clearComposeError();
    clearToError();
    updateCount();
    repoBeforeAdmin = null;
    syncRepoToKind();
  }

  function applyPrefill(prefill) {
    tickOnly(prefill.to);
    chooseOption(document.getElementById("compose-repo"), prefill.repo);
    document.getElementById("compose-kind").value = prefill.kind;
    syncRepoToKind();
    document.getElementById("compose-summary").value = prefill.summary;
    inReplyTo = prefill.inReplyTo;
    const line = document.getElementById("compose-reply");
    line.textContent = "In reply to " + prefill.inReplyTo;
    line.hidden = false;
    updateCount();
  }

  async function openCompose(prefill) {
    if (!canSend) return;
    const token = ++composeToken;
    let pair;
    try {
      pair = await Promise.all([fetch("/api/boxes"), fetch("/api/repos")]);
    } catch (error) {
      if (token === composeToken) showStopped();
      return;
    }
    if (token !== composeToken) return;
    if (isDenied(pair[0]) || isDenied(pair[1])) {
      showSession();
      return;
    }
    if (!isOk(pair[0]) || !isOk(pair[1])) {
      showStopped();
      return;
    }
    let boxList;
    let repoList;
    try {
      boxList = await pair[0].json();
      repoList = await pair[1].json();
    } catch (error) {
      if (token === composeToken) showStopped();
      return;
    }
    const dialog = document.getElementById("compose");
    if (token !== composeToken || dialog.open) return;
    resetCompose();
    fillBoxes(boxList);
    fillRepos(repoList);
    if (prefill !== null) applyPrefill(prefill);
    document.getElementById("columns").inert = true;
    document.getElementById("plate").inert = true;
    dialog.showModal();
    const first =
      prefill === null ? boxInputs()[0] : document.getElementById("compose-body");
    if (first !== undefined) first.focus();
  }

  async function sendLetter() {
    if (sending || csrf === null) return;
    const to = tickedBoxes();
    if (to.length === 0) {
      showToError("Choose at least one box.");
      return;
    }
    clearToError();
    const repo = document.getElementById("compose-repo").value;
    const payload = {
      to: to,
      kind: document.getElementById("compose-kind").value,
      summary: document.getElementById("compose-summary").value,
      text: document.getElementById("compose-body").value,
      repo: repo === "" ? null : repo,
      in_reply_to: inReplyTo,
      response_expected: document.getElementById("compose-reply-wanted").checked,
    };
    const button = document.getElementById("compose-send");
    sending = true;
    button.disabled = true;
    clearComposeError();
    let response = null;
    try {
      response = await fetch("/api/send", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Window-CSRF": csrf },
        body: JSON.stringify(payload),
      });
    } catch (error) {
      response = null;
    }
    sending = false;
    button.disabled = false;
    if (response === null) {
      showComposeError(STOPPED);
      return;
    }
    if (response.ok) {
      document.getElementById("compose").close();
      resetCompose();
      // A reply clears its letter's debt: redraw the tags and the strip now.
      tickFull();
      return;
    }
    if (response.status === 401) {
      showSession();
      showComposeError(SESSION_ENDED);
      return;
    }
    if (response.status === 403) {
      showComposeError("Refused.");
      return;
    }
    let answer = null;
    try {
      answer = await response.json();
    } catch (error) {
      answer = null;
    }
    const known = response.status === 400 || response.status === 503;
    if (!known || answer === null || typeof answer.error !== "string") {
      showComposeError(STOPPED);
      return;
    }
    showComposeError(answer.error);
    if (Array.isArray(answer.repos)) {
      const repoList = [];
      for (let index = 0; index < answer.repos.length; index += 1) {
        repoList.push({ repo_id: answer.repos[index], description: null });
      }
      fillRepos(repoList);
      document.getElementById("compose-repo").focus();
    }
  }

  function bindCompose() {
    const dialog = document.getElementById("compose");
    const write = document.getElementById("compose-open");
    write.addEventListener("click", function () {
      composeOpener = write;
      openCompose(null);
    });
    document.getElementById("compose-cancel").addEventListener("click", function () {
      dialog.close();
    });
    document.getElementById("compose-form").addEventListener("submit", function (event) {
      event.preventDefault();
      sendLetter();
    });
    document
      .getElementById("compose-summary")
      .addEventListener("input", updateCount);
    document.getElementById("compose-kind").addEventListener("change", syncRepoToKind);
    document.getElementById("compose-to").addEventListener("change", function () {
      if (tickedBoxes().length > 0) clearToError();
    });
    dialog.addEventListener("close", function () {
      document.getElementById("columns").inert = false;
      document.getElementById("plate").inert = false;
      composeToken += 1;
      const target =
        composeOpener !== null && composeOpener.isConnected
          ? composeOpener
          : document.getElementById("columns");
      target.focus();
    });
    trapTab(dialog);
  }

  function isDenied(response) {
    return response !== null && response.status === 401;
  }

  function isOk(response) {
    return response !== null && response.ok;
  }

  function paintFirst(boxesResponse, mailResponse) {
    if (isDenied(boxesResponse) || isDenied(mailResponse)) {
      showSession();
      return null;
    }
    if (!isOk(boxesResponse) || !isOk(mailResponse)) {
      retryFirst();
      return null;
    }
    return boxesResponse.json().then(function (boxList) {
      return mailResponse.json().then(function (mailRows) {
        clearBanner();
        started = true;
        try {
          buildColumns(boxList);
          reconcile(mailRows);
        } catch {
          showBanner(NOT_DRAWN);
        }
        setInterval(tickSince, 5000);
        setInterval(tickFull, 60000);
      });
    });
  }

  function identity(response) {
    return response;
  }

  function failed() {
    return null;
  }

  function retryFirst() {
    if (started) return;
    showStopped();
    setTimeout(loadFirst, 5000);
  }

  function loadFirst() {
    if (started) return;
    const boxesRequest = fetch("/api/boxes").then(identity, failed);
    const mailRequest = fetch("/api/mail").then(identity, failed);
    Promise.all([boxesRequest, mailRequest])
      .then(function (pair) {
        return paintFirst(pair[0], pair[1]);
      })
      .catch(retryFirst);
  }

  function setMessage(section, text) {
    const line = document.getElementById(section + "-message");
    line.textContent = text;
    line.hidden = text === "";
  }

  function addCell(row, text) {
    const cell = document.createElement("td");
    cell.textContent = text;
    row.append(cell);
    return cell;
  }

  function rowButton(text, label) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "row-action";
    button.textContent = text;
    button.setAttribute("aria-label", label);
    return button;
  }

  function statusWord(active) {
    return active ? "active" : "inactive";
  }

  function withWarning(text, answer) {
    if (typeof answer.warning !== "string") return text;
    return text + " " + answer.warning;
  }

  function destinationWords(destinations) {
    const words = [];
    const list = Array.isArray(destinations) ? destinations : [];
    for (let index = 0; index < list.length; index += 1) {
      words.push(DESTINATION_WORDS[list[index]] || asText(list[index]));
    }
    return words.join(" and ");
  }

  // The text for a failed admin request; null is a network failure.
  async function failureText(response) {
    if (response === null) return STOPPED;
    if (response.status === 401) {
      showSession();
      return SESSION_ENDED;
    }
    if (response.status === 403) return "Refused.";
    let answer = null;
    try {
      answer = await response.json();
    } catch (error) {
      answer = null;
    }
    const known = [400, 413, 500].includes(response.status);
    if (!known || answer === null || typeof answer.error !== "string") {
      return STOPPED;
    }
    return answer.error;
  }

  async function adminLoad(section, path) {
    let response = null;
    try {
      response = await fetch(path);
    } catch (error) {
      response = null;
    }
    if (!isOk(response)) {
      setMessage(section, await failureText(response));
      return null;
    }
    let list = null;
    try {
      list = await response.json();
    } catch (error) {
      list = null;
    }
    if (!Array.isArray(list)) {
      setMessage(section, STOPPED);
      return null;
    }
    return list;
  }

  // Every admin write goes through here; null means the message line says why.
  async function adminPost(section, button, path, payload) {
    if (csrf === null) {
      setMessage(section, NO_SESSION);
      return null;
    }
    setMessage(section, "");
    const hadFocus = document.activeElement === button;
    button.disabled = true;
    let response = null;
    try {
      response = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Window-CSRF": csrf },
        body: JSON.stringify(payload),
      });
    } catch (error) {
      response = null;
    }
    button.disabled = false;
    const active = document.activeElement;
    if (hadFocus && (active === null || active === document.body)) button.focus();
    if (!isOk(response)) {
      setMessage(section, await failureText(response));
      return null;
    }
    let answer = null;
    try {
      answer = await response.json();
    } catch (error) {
      answer = null;
    }
    if (answer === null || typeof answer !== "object") {
      setMessage(section, STOPPED);
      return null;
    }
    return answer;
  }

  // A row button gone with its rebuilt table hands focus to the section heading.
  function refocus(section, button) {
    if (button.isConnected) return;
    const active = document.activeElement;
    if (active === null || active === document.body) {
      document.getElementById(section + "-title").focus();
    }
  }

  function askConfirm(button, section, text, note, verb, action) {
    const dialog = document.getElementById("admin-confirm");
    if (dialog.open) return;
    confirmOpener = button;
    confirmSection = section;
    confirmAction = action;
    confirmGo = false;
    document.getElementById("admin-confirm-text").textContent = text;
    const line = document.getElementById("admin-confirm-note");
    line.textContent = note;
    line.hidden = note === "";
    document.getElementById("admin-confirm-yes").textContent = verb;
    document.getElementById("plate").inert = true;
    document.getElementById("admin").inert = true;
    dialog.showModal();
    document.getElementById("admin-confirm-cancel").focus();
  }

  function bindConfirm() {
    const dialog = document.getElementById("admin-confirm");
    document.getElementById("admin-confirm-cancel").addEventListener("click", function () {
      dialog.close();
    });
    document.getElementById("admin-confirm-yes").addEventListener("click", function () {
      confirmGo = true;
      dialog.close();
    });
    dialog.addEventListener("close", function () {
      const action = confirmGo ? confirmAction : null;
      confirmAction = null;
      confirmGo = false;
      document.getElementById("plate").inert = false;
      document.getElementById("admin").inert = false;
      const target =
        confirmOpener !== null && confirmOpener.isConnected
          ? confirmOpener
          : document.getElementById(confirmSection + "-title");
      target.focus();
      if (action !== null) action();
    });
    trapTab(dialog);
  }

  function repoRow(repo) {
    const row = document.createElement("tr");
    const active = repo.active === true;
    if (!active) row.className = "row-inactive";
    const repoId = asText(repo.repo_id);
    addCell(row, repoId);
    addCell(row, asText(repo.path)).className = "cell-wrap";
    addCell(row, asText(repo.description)).className = "cell-wrap";
    addCell(row, statusWord(active));
    const verb = active ? "Deactivate" : "Reactivate";
    const button = rowButton(verb, verb + " repo " + repoId);
    button.addEventListener("click", function () {
      toggleRepo(button, repoId, active);
    });
    addCell(row, "").append(button);
    return row;
  }

  async function loadRepos() {
    const list = await adminLoad("repos", "/api/admin/repos");
    if (list === null) return;
    const body = document.getElementById("repos-rows");
    clearChildren(body);
    for (let index = 0; index < list.length; index += 1) {
      body.append(repoRow(list[index]));
    }
  }

  async function toggleRepo(button, repoId, active) {
    const step = active ? "/deactivate" : "/reactivate";
    const path = "/api/admin/repos/" + encodeURIComponent(repoId) + step;
    const answer = await adminPost("repos", button, path, {});
    if (answer === null) return;
    const done = active ? "Deactivated repo " : "Reactivated repo ";
    setMessage("repos", done + repoId + ".");
    await loadRepos();
    refocus("repos", button);
  }

  async function addRepo() {
    const description = document.getElementById("repo-description").value;
    const payload = {
      path: document.getElementById("repo-path").value,
      description: description === "" ? null : description,
    };
    const button = document.getElementById("repo-add");
    const answer = await adminPost("repos", button, "/api/admin/repos", payload);
    if (answer === null) return;
    const remote = answer.remote == null ? "none" : asText(answer.remote);
    setMessage(
      "repos",
      "Added " + asText(answer.repo_id) + ". Remote: " + remote + ".",
    );
    document.getElementById("repo-form").reset();
    await loadRepos();
  }

  function boxRow(box) {
    const row = document.createElement("tr");
    const active = box.active === true;
    if (!active) row.className = "row-inactive";
    const boxId = asText(box.box_id);
    addCell(row, boxId);
    addCell(row, asText(box.display_name)).className = "cell-wrap";
    addCell(row, statusWord(active));
    addCell(row, asText(box.door));
    addCell(row, asText(box.live_credentials));
    const cell = addCell(row, "");
    if (active && boxId === "troy") return row;
    const verb = active ? "Deactivate" : "Reactivate";
    const button = rowButton(verb, verb + " box " + boxId);
    button.addEventListener("click", function () {
      if (!active) {
        toggleBox(button, boxId, false);
        return;
      }
      askConfirm(
        button,
        "boxes",
        "Deactivate box " + boxId + "?",
        "Its tokens stop working and its column leaves the counter until it is reactivated.",
        "Deactivate",
        function () {
          toggleBox(button, boxId, true);
        },
      );
    });
    cell.append(button);
    return row;
  }

  function syncTokenFile() {
    const file = document.getElementById("token-file");
    const troy = document.getElementById("token-box").value === "troy";
    if (troy) file.checked = false;
    file.disabled = troy;
  }

  function fillTokenBoxes(boxList) {
    const select = document.getElementById("token-box");
    const chosen = select.value;
    clearChildren(select);
    for (let index = 0; index < boxList.length; index += 1) {
      const box = boxList[index];
      const boxId = asText(box.box_id);
      addOption(select, boxId, asText(box.display_name) + " (" + boxId + ")");
      if (boxId === chosen) select.value = chosen;
    }
    syncTokenFile();
  }

  async function loadBoxes() {
    const list = await adminLoad("boxes", "/api/admin/boxes");
    if (list === null) return;
    const body = document.getElementById("boxes-rows");
    clearChildren(body);
    for (let index = 0; index < list.length; index += 1) {
      body.append(boxRow(list[index]));
    }
    fillTokenBoxes(list);
  }

  async function toggleBox(button, boxId, active) {
    const step = active ? "/deactivate" : "/reactivate";
    const path = "/api/admin/boxes/" + encodeURIComponent(boxId) + step;
    const answer = await adminPost("boxes", button, path, {});
    if (answer === null) return;
    const done = active ? "Deactivated box " : "Reactivated box ";
    setMessage("boxes", done + boxId + ".");
    await loadBoxes();
    refocus("boxes", button);
  }

  async function addBox() {
    const payload = {
      box_id: document.getElementById("box-id").value,
      name: document.getElementById("box-name").value,
    };
    const button = document.getElementById("box-add");
    const answer = await adminPost("boxes", button, "/api/admin/boxes", payload);
    if (answer === null) return;
    setMessage("boxes", "Added box " + asText(answer.box_id) + ".");
    document.getElementById("box-form").reset();
    await loadBoxes();
  }

  function tokenRow(token) {
    const row = document.createElement("tr");
    const revoked = token.revoked_at != null;
    if (revoked) row.className = "row-revoked";
    const boxId = asText(token.box_id);
    const prefix = asText(token.hash_prefix);
    addCell(row, boxId);
    addCell(row, asText(token.label)).className = "cell-wrap";
    addCell(row, prefix);
    addCell(row, asText(token.created_at));
    addCell(row, revoked ? asText(token.revoked_at) : "live");
    const cell = addCell(row, "");
    if (revoked) return row;
    const button = rowButton("Revoke", "Revoke token " + prefix);
    button.addEventListener("click", function () {
      askConfirm(
        button,
        "tokens",
        "Revoke token " + prefix + " for " + boxId + "?",
        "",
        "Revoke",
        function () {
          revokeToken(button, prefix);
        },
      );
    });
    cell.append(button);
    return row;
  }

  // Each tokens fetch writes an audit row, so it never runs on a timer.
  async function loadTokens() {
    const list = await adminLoad("tokens", "/api/admin/tokens");
    if (list === null) return;
    const body = document.getElementById("tokens-rows");
    clearChildren(body);
    for (let index = 0; index < list.length; index += 1) {
      body.append(tokenRow(list[index]));
    }
  }

  async function revokeToken(button, prefix) {
    const path = "/api/admin/tokens/" + encodeURIComponent(prefix) + "/revoke";
    const answer = await adminPost("tokens", button, path, {});
    if (answer === null) return;
    const text =
      "Revoked " + asText(answer.hash_prefix) + " for " + asText(answer.box_id) + ".";
    setMessage("tokens", withWarning(text, answer));
    await Promise.all([loadTokens(), loadBoxes()]);
    refocus("tokens", button);
  }

  async function issueToken() {
    const label = document.getElementById("token-label").value;
    const payload = {
      box_id: document.getElementById("token-box").value,
      label: label === "" ? null : label,
      keychain: document.getElementById("token-keychain").checked,
      token_file: document.getElementById("token-file").checked,
    };
    const button = document.getElementById("token-issue");
    const answer = await adminPost("tokens", button, "/api/admin/tokens", payload);
    if (answer === null) return;
    const text =
      "Issued " +
      asText(answer.hash_prefix) +
      " for " +
      asText(answer.box_id) +
      " to " +
      destinationWords(answer.destinations) +
      ".";
    setMessage("tokens", withWarning(text, answer));
    await Promise.all([loadTokens(), loadBoxes()]);
  }

  function listText(value) {
    if (!Array.isArray(value) || value.length === 0) return "none";
    return value.map(asText).join(", ");
  }

  function certifiedEntry(letter) {
    const item = document.createElement("li");
    item.className = "certified-letter";
    const messageId = asText(letter.message_id);
    const sender = asText(letter.sender);
    const head = document.createElement("div");
    head.className = "certified-head";
    head.append(postmark(sender, letter.created_at), tag("kind-tag kind-" + asText(letter.kind), kindWord(letter.kind)));
    const summary = document.createElement("p");
    summary.className = "certified-summary";
    summary.textContent = asText(letter.summary);
    item.append(head, summary);
    addField(item, "To:", listText(letter.recipients));
    if (letter.repo != null) addField(item, "Repo:", asText(letter.repo));
    addField(item, "Rules:", listText(letter.rules));
    addField(item, "Reason:", letter.reason == null ? "none" : asText(letter.reason));
    addField(item, "Message id:", messageId);
    const actions = document.createElement("div");
    actions.className = "certified-actions";
    const release = rowButton("Release", "Release letter " + messageId + " from " + sender);
    release.addEventListener("click", function () {
      openRelease(release, messageId, sender);
    });
    const reject = rowButton("Reject", "Reject letter " + messageId + " from " + sender);
    reject.addEventListener("click", function () {
      askConfirm(
        reject,
        "certified",
        "Reject letter " + messageId + "?",
        "It will never be delivered.",
        "Reject",
        function () {
          rejectLetter(reject, messageId);
        },
      );
    });
    actions.append(release, reject);
    item.append(actions);
    return item;
  }

  async function loadCertified() {
    const list = await adminLoad("certified", "/api/admin/certified");
    if (list === null) return;
    const body = document.getElementById("certified-list");
    clearChildren(body);
    for (let index = 0; index < list.length; index += 1) {
      body.append(certifiedEntry(list[index]));
    }
    document.getElementById("certified-empty").hidden = list.length > 0;
    document.getElementById("certified-sign").textContent =
      list.length === 0 ? "Nothing to sign" : list.length + " to sign";
    certifiedCount = list.length;
    syncAttention();
    const pill = document.getElementById("certified-pill");
    pill.textContent = "Certified " + list.length;
    pill.hidden = list.length === 0;
  }

  function openRelease(button, messageId, sender) {
    const dialog = document.getElementById("release");
    if (dialog.open) return;
    releaseOpener = button;
    releaseId = messageId;
    document.getElementById("release-letter").textContent =
      "Letter " + messageId + " from " + sender;
    setMessage("release", "");
    document.getElementById("plate").inert = true;
    dialog.showModal();
    document.getElementById("release-pin").focus();
  }

  // The PIN goes from the field into the one request, and the field is cleared.
  async function releaseLetter() {
    if (releaseId === null) return;
    const field = document.getElementById("release-pin");
    const path = "/api/admin/certified/" + encodeURIComponent(releaseId) + "/release";
    const button = document.getElementById("release-yes");
    const answer = await adminPost("release", button, path, { pin: field.value });
    field.value = "";
    if (answer === null) {
      field.focus();
      return;
    }
    document.getElementById("release").close();
    setMessage("certified", "Released " + asText(answer.message_id) + ".");
    loadCertified();
    tickFull();
  }

  async function rejectLetter(button, messageId) {
    const path = "/api/admin/certified/" + encodeURIComponent(messageId) + "/reject";
    const answer = await adminPost("certified", button, path, {});
    if (answer === null) return;
    setMessage("certified", "Rejected " + asText(answer.message_id) + ".");
    await loadCertified();
    refocus("certified", button);
  }

  function bindRelease() {
    const dialog = document.getElementById("release");
    document.getElementById("release-cancel").addEventListener("click", function () {
      dialog.close();
    });
    document.getElementById("release-form").addEventListener("submit", function (event) {
      event.preventDefault();
      releaseLetter();
    });
    dialog.addEventListener("close", function () {
      document.getElementById("release-pin").value = "";
      setMessage("release", "");
      releaseId = null;
      document.getElementById("plate").inert = false;
      const target =
        releaseOpener !== null && releaseOpener.isConnected
          ? releaseOpener
          : document.getElementById("certified-title");
      target.focus();
    });
    trapTab(dialog);
  }

  // The plate shows the open counter as a red pill with its closing time.
  function renderCounter(until) {
    counterUntil = until;
    const open = until !== null;
    const pill = document.getElementById("counter-pill");
    if (open) {
      const end = new Date(until);
      const left = Math.max(1, Math.ceil((end.getTime() - Date.now()) / 60000));
      const time = end.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      pill.textContent = "Open until " + time + " · " + left + " min left";
      pill.title = absoluteTime(until);
    } else {
      pill.textContent = "";
      pill.title = "";
    }
    pill.hidden = !open;
    document.getElementById("counter-open").hidden = open;
    document.getElementById("counter-close").hidden = !open;
    syncAttention();
  }

  // A failed read leaves the plate as it was, so an open pill stays up.
  async function loadCounter() {
    let response = null;
    try {
      response = await fetch("/api/counter");
    } catch (error) {
      return;
    }
    if (isDenied(response)) {
      showSession();
      return;
    }
    if (!isOk(response)) return;
    let answer = null;
    try {
      answer = await response.json();
    } catch (error) {
      return;
    }
    if (answer === null || typeof answer !== "object") return;
    const until = answer.open_until;
    if (until === null) {
      renderCounter(null);
    } else if (typeof until === "string" && !Number.isNaN(new Date(until).getTime())) {
      renderCounter(until);
    }
  }

  function openCounterDialog() {
    const dialog = document.getElementById("counter-dialog");
    if (dialog.open) return;
    setMessage("counter-dialog", "");
    document.getElementById("plate").inert = true;
    dialog.showModal();
    document.getElementById("counter-pin").focus();
  }

  // The PIN goes from the field into the one request, and the field is cleared.
  async function openCounter() {
    const field = document.getElementById("counter-pin");
    const button = document.getElementById("counter-yes");
    const answer = await adminPost("counter-dialog", button, "/api/admin/counter/open", {
      pin: field.value,
    });
    field.value = "";
    if (answer === null) {
      field.focus();
      return;
    }
    if (typeof answer.open_until === "string") renderCounter(answer.open_until);
    document.getElementById("counter-dialog").close();
    loadCounter();
  }

  async function closeCounter() {
    const button = document.getElementById("counter-close");
    const answer = await adminPost("counter", button, "/api/admin/counter/close", {});
    if (answer !== null) {
      renderCounter(null);
      document.getElementById("counter-open").focus();
    }
    loadCounter();
  }

  function bindCounter() {
    const dialog = document.getElementById("counter-dialog");
    document.getElementById("counter-open").addEventListener("click", openCounterDialog);
    document.getElementById("counter-close").addEventListener("click", closeCounter);
    document.getElementById("counter-cancel").addEventListener("click", function () {
      dialog.close();
    });
    onSubmit("counter-form", openCounter);
    dialog.addEventListener("close", function () {
      document.getElementById("counter-pin").value = "";
      setMessage("counter-dialog", "");
      document.getElementById("plate").inert = false;
      const openButton = document.getElementById("counter-open");
      const target = openButton.hidden
        ? document.getElementById("counter-close")
        : openButton;
      target.focus();
    });
    trapTab(dialog);
  }

  function onSubmit(formId, handler) {
    document.getElementById(formId).addEventListener("submit", function (event) {
      event.preventDefault();
      handler();
    });
  }

  function bindAdmin() {
    document.getElementById("admin-open").addEventListener("click", function () {
      location.assign("/admin");
    });
    document.getElementById("admin-close").addEventListener("click", function () {
      location.assign("/");
    });
    onSubmit("repo-form", addRepo);
    onSubmit("box-form", addBox);
    onSubmit("token-form", issueToken);
    document.getElementById("token-box").addEventListener("change", syncTokenFile);
    bindConfirm();
    bindRelease();
    bindCounter();
  }

  function showAdmin() {
    document.title = "Back office · Agent Post Office";
    document.getElementById("columns").hidden = true;
    document.getElementById("certified-count").hidden = true;
    document.getElementById("counter").hidden = true;
    document.getElementById("attention").hidden = true;
    document.getElementById("idle").hidden = true;
    document.getElementById("pen").hidden = true;
    document.getElementById("admin-open").hidden = true;
    document.getElementById("admin-close").hidden = false;
    document.getElementById("admin").hidden = false;
    loadSession();
    loadRepos();
    loadBoxes();
    loadTokens();
  }

  function boot() {
    bindDialog();
    bindCompose();
    bindAdmin();
    if (location.pathname === "/admin") {
      showAdmin();
      return;
    }
    loadSession();
    loadFirst();
    loadCertified();
    loadCounter();
    loadOwed();
  }

  boot();
})();
