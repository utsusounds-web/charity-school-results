/* Form teacher attendance and remarks: autosave with an offline write-ahead queue. */
(function () {
  "use strict";

  var form = document.getElementById("remarks-form");
  if (!form) return;

  var FIELDS = ["present", "total", "class_remark", "principal_remark"];
  var saveUrl = form.dataset.saveUrl || location.pathname;
  var studentId = form.dataset.student || "";
  var studentName = form.dataset.studentName || "";
  var dot = document.getElementById("remarks-dot");
  var label = document.getElementById("remarks-label");

  var inputs = {};
  FIELDS.forEach(function (name) {
    inputs[name] = form.querySelector('[name="' + name + '"]');
  });

  var state = {
    timer: null,
    inflight: false,
    last: snapshot()
  };

  function value(name) {
    return inputs[name] ? String(inputs[name].value) : "";
  }

  function snapshot() {
    var out = {};
    FIELDS.forEach(function (name) {
      out[name] = value(name);
    });
    return out;
  }

  function same(a, b) {
    return FIELDS.every(function (name) {
      return String(a[name]) === String(b[name]);
    });
  }

  function setState(kind, text) {
    if (!dot || !label) return;
    dot.className = "save-dot" + (kind ? " " + kind : "");
    label.textContent = text;
  }

  function timeLabel() {
    try {
      return new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    } catch (error) {
      return "just now";
    }
  }

  function anyJob(job) {
    return job && job.url === saveUrl && job.kind === "remarks";
  }

  function jobFor(payload) {
    return {
      url: saveUrl,
      body: payload,
      kind: "remarks",
      student: studentId,
      label: (studentName ? studentName + " · " : "") + "Attendance and remarks",
      created_at: new Date().toISOString(),
      failed: false
    };
  }

  function enqueue(payload) {
    return SR.queueAll()
      .then(function (jobs) {
        var existing = jobs.filter(anyJob)[0];
        if (existing) {
          var merged = jobFor(payload);
          merged.id = existing.id;
          return SR.queuePut(merged);
        }
        return SR.queueAdd(jobFor(payload));
      })
      .then(function () {
        setState("offline", "Pending sync — kept on this phone");
        SR.refreshQueueBadges();
        SR.dispatch("sr:queued", { job: jobFor(payload) });
        window.setTimeout(function () {
          SR.flushQueue();
        }, 1500);
      })
      .catch(function () {
        setState("error", "Could not store this draft on the phone");
        SR.toast("This browser could not store the draft. Keep this page open and reconnect.", "err");
      });
  }

  function removeQueued() {
    return SR.queueAll()
      .then(function (jobs) {
        return Promise.all(
          jobs.filter(anyJob).map(function (job) {
            return SR.queueDelete(job.id);
          })
        );
      })
      .catch(function () {});
  }

  function flush() {
    window.clearTimeout(state.timer);
    if (state.inflight) return Promise.resolve();
    var current = snapshot();
    if (same(current, state.last)) return SR.flushQueue();

    if (!navigator.onLine) return enqueue(current);

    state.inflight = true;
    setState("saving", "Saving…");
    return removeQueued()
      .then(function () {
        return SR.postJSON(saveUrl, current);
      })
      .then(function (result) {
        state.inflight = false;
        if (result.status === 401) {
          setState("error", "Signed out — sign in again");
          return;
        }
        if (!result.ok) {
          if (result.status >= 500) {
            return enqueue(current);
          }
          setState("error", (result.data && result.data.error) || "Could not save");
          SR.toast(
            (result.data && result.data.error) || "These remarks were not accepted. Check the numbers.",
            "err"
          );
          return;
        }
        state.last = current;
        if (!same(snapshot(), current)) {
          setState("", "Unsaved changes");
          state.timer = window.setTimeout(flush, 500);
        } else {
          setState("saved", "Saved " + timeLabel());
        }
        SR.refreshQueueBadges();
      })
      .catch(function () {
        state.inflight = false;
        return enqueue(current);
      });
  }

  function queue() {
    setState("", "Unsaved changes");
    window.clearTimeout(state.timer);
    state.timer = window.setTimeout(flush, 1200);
  }

  FIELDS.forEach(function (name) {
    var input = inputs[name];
    if (!input) return;
    input.addEventListener("input", queue);
    input.addEventListener("change", queue);
    input.addEventListener("blur", function () {
      if (!same(snapshot(), state.last)) flush();
    });
  });

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    if (same(snapshot(), state.last)) {
      setState("saved", "Saved " + timeLabel());
      SR.toast("Everything is already saved.", "ok");
      return;
    }
    flush().then(function () {
      if (!navigator.onLine) {
        SR.toast("Offline — the remarks are kept on this phone and sync when you reconnect.", "warn");
      }
    });
  });

  function saveBeforeLeaving() {
    if (state.inflight) return;
    var current = snapshot();
    if (same(current, state.last)) return;
    enqueue(current);
  }

  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "hidden") saveBeforeLeaving();
  });

  window.addEventListener("pagehide", saveBeforeLeaving);

  window.addEventListener("sr:synced", function (event) {
    var detail = event.detail || {};
    if (!anyJob(detail.job)) return;
    if (detail.job.body) state.last = detail.job.body;
    if (!same(snapshot(), state.last)) {
      setState("", "Unsaved changes");
      window.setTimeout(flush, 400);
      return;
    }
    setState("saved", "Saved " + timeLabel());
    SR.refreshQueueBadges();
  });
  window.addEventListener("sr:failed", function (event) {
    var detail = event.detail || {};
    if (!anyJob(detail.job)) return;
    setState("error", "Not synced — open Pending");
    SR.toast(detail.job.last_error || "These remarks were not accepted.", "err");
  });

  SR.queueAll()
    .then(function (jobs) {
      var mine = jobs.filter(anyJob);
      if (!mine.length) return null;
      if (mine.some(function (job) { return job.failed; })) {
        setState("error", "Not synced — open Pending");
      } else {
        setState("offline", "Pending sync (" + mine.length + ")");
      }
      return navigator.onLine ? SR.flushQueue() : null;
    })
    .catch(function () {});
})();
