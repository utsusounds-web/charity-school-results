/* Pending queue page + profile utilities. */
(function () {
  "use strict";

  var list = document.getElementById("queue-list");
  var syncBtn = document.getElementById("sync-now");

  function formatDate(iso) {
    try {
      var date = new Date(iso);
      return date.toLocaleString([], {
        day: "2-digit",
        month: "short",
        hour: "2-digit",
        minute: "2-digit"
      });
    } catch (error) {
      return iso;
    }
  }

  function render() {
    if (!list) return;
    SR.queueAll()
      .then(function (jobs) {
        if (!jobs.length) {
          list.innerHTML =
            '<div class="empty"><h3>Nothing waiting</h3><p>Every change has been confirmed by the school server.</p></div>';
          return;
        }
        var html = jobs
          .sort(function (a, b) {
            return String(b.created_at).localeCompare(String(a.created_at));
          })
          .map(function (job) {
            var failed = job.failed
              ? '<div class="error-text">' + escapeHtml(job.last_error || "Needs attention") + "</div>"
              : "";
            return (
              '<div class="queue-item" data-job="' + job.id + '">' +
              '<div class="q-title">' + escapeHtml(job.label || "Score changes") + "</div>" +
              '<div class="meta"><span>' + formatDate(job.created_at) + "</span>" +
              (job.failed ? '<span class="failed">Not synced</span>' : "<span>Waiting</span>") +
              "</div>" + failed +
              (job.failed
                ? '<button type="button" class="btn btn-outline btn-sm retry" data-job="' +
                  job.id +
                  '" style="margin-top:8px">Retry this batch</button>'
                : "") +
              "</div>"
            );
          })
          .join("");
        list.innerHTML = html;
        list.querySelectorAll("button.retry").forEach(function (button) {
          button.addEventListener("click", function () {
            var id = Number(button.dataset.job);
            SR.queueAll()
              .then(function (jobs2) {
                var job = jobs2.filter(function (item) {
                  return item.id === id;
                })[0];
                if (!job) return null;
                job.failed = false;
                job.last_error = "";
                return SR.queuePut(job);
              })
              .then(function () {
                return SR.flushQueue();
              })
              .then(function () {
                render();
                SR.refreshQueueBadges();
              });
          });
        });
      })
      .catch(function () {
        list.innerHTML =
          '<div class="empty"><p>This browser cannot read local drafts. Use Chrome or Edge with storage enabled.</p></div>';
      });
  }

  function escapeHtml(text) {
    var div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
  }

  if (syncBtn) {
    syncBtn.addEventListener("click", function () {
      if (!navigator.onLine) {
        SR.toast("This phone is offline. Reconnect to the school network first.", "warn");
        return;
      }
      syncBtn.disabled = true;
      SR.flushQueue().then(function (result) {
        syncBtn.disabled = false;
        render();
        SR.refreshQueueBadges();
        if (result.done) {
          SR.toast("Synced " + result.done + " batch(es) safely.", "ok");
        } else {
          var remaining = document.querySelectorAll("#queue-list .queue-item").length;
          if (remaining) SR.toast("Nothing new could be synced. Check the messages above.", "warn");
        }
      });
    });
  }

  document.querySelectorAll("#clear-queue").forEach(function (button) {
    button.addEventListener("click", function () {
      if (
        !window.confirm(
          "Delete local drafts stored in this browser? Anything not yet confirmed by the server will be lost."
        )
      ) {
        return;
      }
      SR.clearQueue().then(function () {
        render();
        SR.refreshQueueBadges();
        SR.toast("Local drafts cleared.", "ok");
      });
    });
  });

  document.querySelectorAll("#clear-pages").forEach(function (button) {
    button.addEventListener("click", function () {
      if (
        !window.confirm(
          "Remove the copies of pages stored on this phone? You will need the school network to open new pages. Unsynced drafts stay."
        )
      ) {
        return;
      }
      var clear = window.caches
        ? caches.keys().then(function (keys) {
            return Promise.all(
              keys
                .filter(function (key) {
                  return key.indexOf("schoolresult-pages") === 0;
                })
                .map(function (key) {
                  return caches.delete(key);
                })
            );
          })
        : Promise.resolve();
      clear.then(function () {
        SR.toast("Offline page copies cleared. Unsynced drafts were kept.", "ok");
      });
    });
  });

  window.addEventListener("sr:queued", function () {
    render();
    SR.refreshQueueBadges();
  });
  window.addEventListener("sr:synced", function () {
    render();
    SR.refreshQueueBadges();
  });
  window.addEventListener("sr:failed", function () {
    render();
    SR.refreshQueueBadges();
  });

  render();
})();
