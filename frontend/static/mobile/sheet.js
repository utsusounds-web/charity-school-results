/* Score-entry screen: autosave, optimistic locking, offline queue, keyboard flow. */
(function () {
  "use strict";

  var table = document.getElementById("score-table");
  if (!table) return;
  var bar = document.getElementById("save-bar");
  var dot = document.getElementById("save-dot");
  var label = document.getElementById("save-label");
  var submitBtn = document.getElementById("submit-sheet");
  var saveNowBtn = document.getElementById("save-now");
  var marksBtn = document.getElementById("mode-marks");
  var statusBtn = document.getElementById("mode-status");
  var saveUrl = table.dataset.saveUrl;
  var submitUrl = table.dataset.submitUrl;
  var sheetId = table.dataset.sheetId;
  var editable = table.dataset.editable === "1";

  var state = {
    batch: new Map(),
    timer: null,
    inflight: false,
    closed: false,
    lastSaved: null
  };

  var statusLabels = {
    MISSING: "Missing",
    EXCUSED: "Excused",
    NOT_APPLICABLE: "Not applicable"
  };

  function cellKey(cell) {
    return cell.dataset.student + ":" + cell.dataset.category;
  }

  function cells() {
    return Array.prototype.slice.call(table.querySelectorAll("td.cell"));
  }

  function cellFor(item) {
    return table.querySelector(
      'td.cell[data-student="' + item.student + '"][data-category="' + item.category + '"]'
    );
  }

  function inputOf(cell) {
    return cell.querySelector(".score-input");
  }

  function selectOf(cell) {
    return cell.querySelector(".cell-status");
  }

  function noteOf(cell) {
    return cell.querySelector(".cell-note");
  }

  function setState(kind, text) {
    if (!bar) return;
    dot.className = "save-dot" + (kind ? " " + kind : "");
    label.textContent = text;
  }

  function timeLabel(date) {
    try {
      return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    } catch (error) {
      return "just now";
    }
  }

  function markInvalid(cell, invalid) {
    cell.classList.toggle("invalid", !!invalid);
    var input = inputOf(cell);
    if (input) input.classList.toggle("err", !!invalid);
  }

  function queue(cell) {
    if (!editable || state.closed) return;
    state.batch.set(cellKey(cell), cell);
    setState("", "Unsaved changes");
    window.clearTimeout(state.timer);
    state.timer = window.setTimeout(flush, 900);
  }

  function uuid() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, function (c) {
      var r = (Math.random() * 16) | 0;
      var v = c === "x" ? r : (r & 0x3) | 0x8;
      return v.toString(16);
    });
  }

  function applyServerEntry(cell, entry) {
    var input = inputOf(cell);
    var select = selectOf(cell);
    var note = noteOf(cell);
    if (!input || !select) return;
    cell.dataset.version = entry.version != null ? entry.version : "";
    cell.dataset.status = entry.status;
    select.value = entry.status === "SCORED" ? "SCORED" : entry.status;
    if (entry.status === "SCORED") {
      input.value = entry.score != null ? String(entry.score) : "";
      if (note) note.textContent = "";
    } else {
      input.value = "";
      if (note) note.textContent = statusLabels[entry.status] || "";
    }
  }

  function currentPayload(cell) {
    var input = inputOf(cell);
    var select = selectOf(cell);
    var value = (input.value || "").trim();
    var status = select.value || "SCORED";
    if (status === "SCORED" && value === "") status = "MISSING";
    if (status !== "SCORED") {
      select.value = status;
      input.value = "";
      var note = noteOf(cell);
      if (note) note.textContent = statusLabels[status] || "";
      return { status: status, score: null, valid: true };
    }
    var numeric = Number(value);
    var max = Number(cell.dataset.max);
    if (!isFinite(numeric) || numeric < 0 || numeric > max) {
      return { valid: false };
    }
    return { status: "SCORED", score: numeric, valid: true };
  }

  function buildItems() {
    var items = [];
    var invalid = [];
    state.batch.forEach(function (cell) {
      var payload = currentPayload(cell);
      if (!payload.valid) {
        markInvalid(cell, true);
        invalid.push(cell);
        return;
      }
      markInvalid(cell, false);
      items.push({
        student: Number(cell.dataset.student),
        category: Number(cell.dataset.category),
        status: payload.status,
        score: payload.score,
        version: cell.dataset.version ? Number(cell.dataset.version) : null,
        client_uuid: uuid()
      });
    });
    return { items: items, invalid: invalid };
  }

  function enqueueOffline(items) {
    var job = {
      url: saveUrl,
      body: { items: items },
      sheet_id: sheetId,
      label:
        document.title +
        " · " +
        items.length +
        " change" +
        (items.length === 1 ? "" : "s"),
      created_at: new Date().toISOString(),
      failed: false
    };
    return SR.queueAdd(job)
      .then(function () {
        setState("offline", "Pending sync");
        SR.refreshQueueBadges();
        SR.dispatch("sr:queued", { job: job });
        window.setTimeout(function () {
          SR.flushQueue();
        }, 1500);
      })
      .catch(function () {
        setState("error", "Could not store draft on this device");
        SR.toast("This browser could not store the offline draft. Keep this page open and reconnect.", "err");
      });
  }

  function closedBySchool() {
    state.closed = true;
    table.querySelectorAll("input, select, button").forEach(function (el) {
      el.disabled = true;
    });
    if (submitBtn) submitBtn.disabled = true;
    if (saveNowBtn) saveNowBtn.disabled = true;
    setState("error", "Sheet closed by the school");
    SR.toast("This score sheet was closed by the school while you were editing. Reload to see the latest state.", "err");
  }

  function flush() {
    if (!editable || state.closed) return Promise.resolve();
    window.clearTimeout(state.timer);
    if (state.inflight) return Promise.resolve();
    if (!state.batch.size) return SR.flushQueue();

    var built = buildItems();
    if (built.invalid.length) {
      setState("error", "Fix highlighted scores");
      SR.toast("Some scores are outside the allowed range.", "err");
      return Promise.resolve();
    }
    if (!built.items.length) return Promise.resolve();

    var sent = built.items;
    state.batch.clear();

    if (!navigator.onLine) {
      return enqueueOffline(sent);
    }

    state.inflight = true;
    setState("saving", "Saving…");
    return SR.postJSON(saveUrl, { items: sent })
      .then(function (result) {
        state.inflight = false;
        if (result.status === 401) {
          setState("error", "Signed out — sign in again");
          return;
        }
        if (result.status === 409) {
          closedBySchool();
          return;
        }
        if (!result.ok) {
          sent.forEach(function (item) {
            var cell = cellFor(item);
            if (cell) state.batch.set(cellKey(cell), cell);
          });
          setState("error", "Save failed — retry");
          SR.toast((result.data && result.data.error) || "The server could not save these scores.", "err");
          return;
        }
        var saved = result.data.saved || [];
        var conflicts = result.data.conflicts || [];
        var errors = result.data.errors || [];
        var byKey = {};
        saved.forEach(function (entry) {
          byKey[entry.student + ":" + entry.category] = entry;
        });
        var conflictCount = 0;

        sent.forEach(function (item) {
          var cell = cellFor(item);
          if (!cell) return;
          var key = item.student + ":" + item.category;
          var serverEntry = byKey[key];
          if (serverEntry) {
            cell.dataset.version = serverEntry.version;
            cell.dataset.status = serverEntry.status;
            markInvalid(cell, false);
          }
        });
        conflicts.forEach(function (entry) {
          var cell = cellFor(entry);
          if (!cell) return;
          applyServerEntry(cell, entry);
          markInvalid(cell, true);
          conflictCount += 1;
        });
        errors.forEach(function (error) {
          var item = error.item || {};
          var cell = cellFor({ student: Number(item.student), category: Number(item.category) });
          if (cell) {
            markInvalid(cell, true);
            state.batch.set(cellKey(cell), cell);
          }
        });

        if (conflictCount) {
          SR.toast("Another device changed " + conflictCount + " score(s). The saved value is shown and highlighted.", "warn");
        }
        if (errors.length) {
          SR.toast("Some entries were not accepted. Fix the highlighted cells.", "err");
          setState("error", "Some entries failed");
        } else if (state.batch.size) {
          setState("", "Saving…");
          window.setTimeout(flush, 150);
        } else if (conflictCount) {
          state.lastSaved = new Date();
          setState("saved", "Saved " + timeLabel(state.lastSaved));
        } else {
          state.lastSaved = new Date();
          setState("saved", "Saved " + timeLabel(state.lastSaved));
        }
        if (result.data.sheet && !result.data.sheet.editable) {
          closedBySchool();
        }
        SR.refreshQueueBadges();
      })
      .catch(function () {
        state.inflight = false;
        sent.forEach(function (item) {
          var cell = cellFor(item);
          if (cell) state.batch.set(cellKey(cell), cell);
        });
        return enqueueOffline(sent);
      });
  }

  function moveFocus(cell, dRow, dCol) {
    var all = cells();
    var index = all.indexOf(cell);
    if (index < 0) return;
    var row = cell.parentElement;
    var rowCells = Array.prototype.slice.call(row.querySelectorAll("td.cell"))
      .filter(function (c) { return !c.classList.contains("cat-hidden"); });
    var col = rowCells.indexOf(cell);
    var rows = Array.prototype.slice.call(table.querySelectorAll("tbody tr"));
    var rowIndex = rows.indexOf(row);
    var nextRow = rowIndex + dRow;
    if (nextRow < 0 || nextRow >= rows.length) return;
    var nextCells = Array.prototype.slice.call(rows[nextRow].querySelectorAll("td.cell"))
      .filter(function (c) { return !c.classList.contains("cat-hidden"); });
    var nextCol = col + (dRow === 0 ? dCol : 0);
    if (nextCol < 0 || nextCol >= nextCells.length) return;
    var target = nextCells[nextCol].querySelector(".score-input");
    if (target && !target.disabled) {
      target.focus();
      target.select();
    }
  }

  function setMode(mode) {
    var statusMode = mode === "status";
    table.classList.toggle("statuses-mode", statusMode);
    if (marksBtn) marksBtn.classList.toggle("active", !statusMode);
    if (statusBtn) statusBtn.classList.toggle("active", statusMode);
  }

  // One assessment at a time: tabs show a single score column on the phone
  // (First CA during CA1 period, Second CA later, and so on). All columns
  // are still on the sheet and on the printed report card.
  function setAssessment(categoryId) {
    var tabs = table.querySelectorAll("[data-assessment-tab]");
    tabs.forEach(function (tab) {
      var isActive = tab.dataset.assessmentTab === String(categoryId);
      tab.classList.toggle("active", isActive);
      if (isActive) {
        var label = document.getElementById("active-assessment-label");
        if (label) label.textContent = tab.dataset.categoryName || "";
      }
    });
    table.querySelectorAll("[data-category]").forEach(function (cellOrHead) {
      cellOrHead.classList.toggle("cat-hidden", cellOrHead.dataset.category !== String(categoryId));
    });
  }

  table.querySelectorAll("[data-assessment-tab]").forEach(function (tab) {
    tab.addEventListener("click", function () {
      flush();
      setAssessment(tab.dataset.assessmentTab);
    });
  });

  cells().forEach(function (cell) {
    var input = inputOf(cell);
    var select = selectOf(cell);
    if (!input || !select) return;

    input.addEventListener("input", function () {
      if (select.value !== "SCORED") select.value = "SCORED";
      var note = noteOf(cell);
      if (note) note.textContent = "";
      markInvalid(cell, false);
      queue(cell);
    });
    input.addEventListener("blur", function () {
      if (state.batch.has(cellKey(cell))) flush();
    });
    input.addEventListener("keydown", function (event) {
      if (event.key === "Enter" || event.key === "ArrowDown") {
        event.preventDefault();
        flush();
        moveFocus(cell, 1, 0);
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        moveFocus(cell, -1, 0);
      } else if (event.key === "ArrowRight" && input.selectionStart === input.value.length) {
        event.preventDefault();
        moveFocus(cell, 0, 1);
      } else if (event.key === "ArrowLeft" && input.selectionStart === 0) {
        event.preventDefault();
        moveFocus(cell, 0, -1);
      }
    });

    select.addEventListener("change", function () {
      var note = noteOf(cell);
      if (select.value === "SCORED") {
        if (note) note.textContent = "";
        input.focus();
      } else {
        input.value = "";
        if (note) note.textContent = statusLabels[select.value] || "";
      }
      queue(cell);
    });
  });

  if (marksBtn) marksBtn.addEventListener("click", function () { setMode("marks"); });
  if (statusBtn) statusBtn.addEventListener("click", function () { setMode("status"); });

  if (saveNowBtn) {
    saveNowBtn.addEventListener("click", function () {
      if (state.batch.size) {
        flush();
      } else {
        SR.flushQueue().then(function (result) {
          if (result.done) {
            setState("saved", "Saved " + timeLabel(new Date()));
            SR.toast("Pending changes synced.", "ok");
          } else if (!navigator.onLine) {
            setState("offline", "Offline — changes stay on this device");
          } else {
            setState("", "Everything is up to date");
          }
        });
      }
    });
  }

  if (submitBtn) {
    submitBtn.addEventListener("click", function () {
      submitBtn.disabled = true;
      var ready = state.batch.size ? flush() : Promise.resolve();
      ready
        .then(function () {
          return SR.queueForSheet(sheetId);
        })
        .then(function (jobs) {
          if (state.batch.size || jobs.length) {
            SR.toast("Changes are still on this device. Connect to the school network and sync before submitting.", "warn");
            submitBtn.disabled = false;
            return null;
          }
          if (!window.confirm("Submit this score sheet? You cannot edit it until the school returns it for correction.")) {
            submitBtn.disabled = false;
            return null;
          }
          return SR.postJSON(submitUrl, {}).then(function (result) {
            if (result.ok) {
              window.location.href = "/m/";
              return;
            }
            submitBtn.disabled = false;
            SR.toast((result.data && result.data.error) || "The sheet could not be submitted.", "err");
          });
        })
        .catch(function () {
          submitBtn.disabled = false;
          SR.toast("Could not reach the server. Try again when online.", "err");
        });
    });
  }

  function flushBeforeLeaving() {
    if (editable && !state.closed && state.batch.size) flush();
  }

  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "hidden") flushBeforeLeaving();
  });
  window.addEventListener("pagehide", flushBeforeLeaving);

  window.addEventListener("sr:synced", function (event) {    var detail = event.detail || {};
    if (!detail.job || String(detail.job.sheet_id) !== String(sheetId)) return;
    (detail.data.saved || []).forEach(function (entry) {
      var cell = cellFor(entry);
      if (cell) {
        cell.dataset.version = entry.version;
        cell.dataset.status = entry.status;
        markInvalid(cell, false);
      }
    });
    setState("saved", "Saved " + timeLabel(new Date()));
    SR.refreshQueueBadges();
  });
  window.addEventListener("sr:blocked", function (event) {
    var detail = event.detail || {};
    if (detail.job && String(detail.job.sheet_id) === String(sheetId)) closedBySchool();
  });

  if (editable) {
    SR.queueForSheet(sheetId).then(function (jobs) {
      if (jobs.length) setState("offline", "Pending sync (" + jobs.length + ")");
      if (jobs.some(function (job) { return job.failed; })) {
        SR.toast("Some stored changes need attention. Open Pending for details.", "warn");
      }
      if (navigator.onLine) SR.flushQueue();
    });
  }
})();
