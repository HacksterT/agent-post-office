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

  function showSession() {
    showBanner("Session ended: open the link postoffice window printed.");
  }

  function showStopped() {
    showBanner("The window server stopped answering.");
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
    if (isFull) reconcile(mailRows);
    else applySince(mailRows);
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

  function focusableButtons(dialog) {
    const nodes = dialog.querySelectorAll("button");
    const items = [];
    for (let index = 0; index < nodes.length; index += 1) {
      if (!nodes[index].disabled) items.push(nodes[index]);
    }
    return items;
  }

  function bindDialog() {
    const dialog = document.getElementById("letter");
    document.getElementById("letter-close").addEventListener("click", function () {
      dialog.close();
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
    dialog.addEventListener("keydown", function (event) {
      if (event.key !== "Tab" || !dialog.open) return;
      const items = focusableButtons(dialog);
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
      showStopped();
      return null;
    }
    return boxesResponse.json().then(function (boxList) {
      return mailResponse.json().then(function (mailRows) {
        clearBanner();
        buildColumns(boxList);
        reconcile(mailRows);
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

  function boot() {
    bindDialog();
    const boxesRequest = fetch("/api/boxes").then(identity, failed);
    const mailRequest = fetch("/api/mail").then(identity, failed);
    Promise.all([boxesRequest, mailRequest])
      .then(function (pair) {
        return paintFirst(pair[0], pair[1]);
      })
      .catch(function () {
        showStopped();
      });
  }

  boot();
})();
