"use strict";

(function () {
  const columnByBox = new Map();
  const rows = new Map();
  const buttons = new Map();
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

  function fillEnvelope(button, row, dropIn) {
    button.className = "envelope " + stateName(row);
    if (dropIn) button.className += " envelope-drop";
    button.setAttribute(
      "aria-label",
      "From " + asText(row.sender_box) + ": " + asText(row.summary),
    );
    clearChildren(button);

    const sender = document.createElement("span");
    sender.className = "sender";
    sender.textContent = asText(row.sender_box);

    const summary = document.createElement("span");
    summary.className = "summary";
    summary.textContent = asText(row.summary);

    const when = document.createElement("time");
    when.className = "when";
    const rel = relativeLabel(row.created_at);
    when.textContent = rel.text;
    when.title = rel.title;

    button.append(sender, summary, when);

    if (typeof row.recipient_repo === "string") {
      const repo = document.createElement("span");
      repo.className = "repo-tag";
      repo.textContent = row.recipient_repo;
      button.append(repo);
    }
    if (row.has_files === true) {
      const clip = document.createElement("span");
      clip.className = "clip";
      clip.setAttribute("aria-hidden", "true");
      clip.textContent = "📎";
      button.append(clip);
    }
    if (row.kind === "task") {
      const stamp = document.createElement("span");
      stamp.className = "task-stamp";
      stamp.textContent = "TASK";
      button.append(stamp);
      if (typeof row.task_state === "string") {
        const state = document.createElement("span");
        state.className = "task-state";
        state.textContent = row.task_state;
        button.append(state);
      }
    }
    if (row.acked_at != null) {
      const mark = document.createElement("span");
      mark.className = "handled-mark";
      mark.textContent = "HANDLED";
      button.append(mark);
    }
  }

  function createEnvelope(key, row, dropIn) {
    const button = document.createElement("button");
    button.type = "button";
    button.addEventListener("click", function () {
      opener = button;
      loadLetter(rows.get(key).message_id);
    });
    rows.set(key, row);
    buttons.set(key, button);
    fillEnvelope(button, row, dropIn);
    return button;
  }

  function addKey(boxId, key) {
    const column = columnByBox.get(boxId);
    const id = rows.get(key).message_id;
    let index = 0;
    while (
      index < column.keys.length &&
      rows.get(column.keys[index]).message_id >= id
    ) {
      index += 1;
    }
    column.keys.splice(index, 0, key);
    const before = column.list.children[index] || null;
    column.list.insertBefore(buttons.get(key), before);
  }

  function removeKey(key) {
    const row = rows.get(key);
    const column = columnByBox.get(row.recipient_box);
    const index = column.keys.indexOf(key);
    if (index !== -1) column.keys.splice(index, 1);
    buttons.get(key).remove();
    buttons.delete(key);
    rows.delete(key);
  }

  function syncColumn(boxId) {
    const column = columnByBox.get(boxId);
    let unacked = 0;
    for (let index = 0; index < column.keys.length; index += 1) {
      if (rows.get(column.keys[index]).acked_at == null) unacked += 1;
    }
    column.count.textContent = unacked + " unacked";
    column.empty.hidden = column.keys.length !== 0;
  }

  function syncColumns() {
    for (const boxId of columnByBox.keys()) syncColumn(boxId);
  }

  function refreshTimes() {
    for (const [key, button] of buttons) {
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

      const number = document.createElement("span");
      number.className = "door-number";
      number.textContent = String(index + 1);

      const name = document.createElement("span");
      name.className = "door-name";
      name.textContent = asText(box.display_name);

      const idLine = document.createElement("span");
      idLine.className = "door-id";
      idLine.textContent = asText(box.box_id);

      const count = document.createElement("span");
      count.className = "door-count";
      count.textContent = "0 unacked";

      door.append(number, name, idLine, count);

      const empty = document.createElement("p");
      empty.className = "empty";
      empty.textContent = "No mail.";

      const list = document.createElement("div");
      list.className = "envelopes";

      column.append(door, empty, list);
      row.append(column);
      columnByBox.set(box.box_id, {
        keys: [],
        count: count,
        empty: empty,
        list: list,
      });
    }
  }

  function reconcile(mailRows) {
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
      if (buttons.has(key)) {
        rows.set(key, row);
        fillEnvelope(buttons.get(key), row, false);
      } else {
        createEnvelope(key, row, false);
        addKey(row.recipient_box, key);
      }
    }
    newest = mailRows.length === 0 ? null : maxMessageId(mailRows);
    refreshTimes();
    syncColumns();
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
      createEnvelope(key, row, true);
      addKey(row.recipient_box, key);
    }
    const top = maxMessageId(mailRows);
    if (top !== null && (newest === null || top > newest)) newest = top;
    refreshTimes();
    syncColumns();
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
        "box " +
        asText(delivery.recipient_box) +
        ", repo " +
        asText(delivery.recipient_repo) +
        ", read " +
        absoluteTime(delivery.read_at) +
        ", acked " +
        absoluteTime(delivery.acked_at);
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

  function renderLetter(message) {
    currentLetter = message;
    const dialog = document.getElementById("letter");
    if (dialog.open) document.getElementById("letter-close").focus();
    document.getElementById("letter-title").textContent = asText(message.summary);
    const body = document.getElementById("letter-body");
    clearChildren(body);

    const fields = document.createElement("div");
    fields.className = "letter-fields";
    addField(fields, "From", asText(message.sender_box));
    addFieldNode(fields, "To", toLines(message.deliveries));
    addField(fields, "Repo", asText(message.repo_id));
    addField(fields, "Kind", asText(message.kind));
    addField(fields, "Task state", asText(message.task_state));
    addField(fields, "Thread", asText(message.thread_id));
    addField(fields, "In reply to", asText(message.in_reply_to));
    addField(fields, "Sent", absoluteTime(message.created_at));
    addField(fields, "Message id", asText(message.message_id));
    body.append(fields);

    const parts = message.parts || [];
    for (let index = 0; index < parts.length; index += 1) {
      appendPart(body, parts[index]);
    }

    const caption = document.createElement("h3");
    caption.className = "thread-caption";
    caption.textContent = "In this thread";
    const list = document.createElement("ul");
    list.className = "thread-list";
    const thread = message.thread || [];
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
    write.disabled = !canSend;
    reply.disabled = !canSend;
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
      kind: message.kind === "task" ? "task" : "note",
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

  function fillBoxes(boxList) {
    const select = document.getElementById("compose-to");
    clearChildren(select);
    for (let index = 0; index < boxList.length; index += 1) {
      const box = boxList[index];
      const boxId = asText(box.box_id);
      addOption(select, boxId, asText(box.display_name) + " (" + boxId + ")");
    }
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

  function resetCompose() {
    document.getElementById("compose-form").reset();
    inReplyTo = null;
    const line = document.getElementById("compose-reply");
    line.textContent = "";
    line.hidden = true;
    clearComposeError();
    updateCount();
  }

  function applyPrefill(prefill) {
    chooseOption(document.getElementById("compose-to"), prefill.to);
    chooseOption(document.getElementById("compose-repo"), prefill.repo);
    document.getElementById("compose-kind").value = prefill.kind;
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
    const first = prefill === null ? "compose-to" : "compose-body";
    document.getElementById(first).focus();
  }

  async function sendLetter() {
    if (sending || csrf === null) return;
    const repo = document.getElementById("compose-repo").value;
    const payload = {
      to: document.getElementById("compose-to").value,
      kind: document.getElementById("compose-kind").value,
      summary: document.getElementById("compose-summary").value,
      text: document.getElementById("compose-body").value,
      repo: repo === "" ? null : repo,
      in_reply_to: inReplyTo,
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

  function boot() {
    bindDialog();
    bindCompose();
    loadSession();
    loadFirst();
  }

  boot();
})();
