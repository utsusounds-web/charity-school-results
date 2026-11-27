/* Charity School Results teacher portal: connection state + IndexedDB write-ahead queue. */
(function () {
  "use strict";

  var SR = (window.SR = window.SR || {});
  var DB_NAME = "schoolresult";
  var STORE = "jobs";
  var dbPromise = null;
  var flushing = null;

  function openDB() {
    if (dbPromise) return dbPromise;
    dbPromise = new Promise(function (resolve, reject) {
      if (!("indexedDB" in window)) {
        reject(new Error("IndexedDB is not available in this browser."));
        return;
      }
      var request = indexedDB.open(DB_NAME, 1);
      request.onupgradeneeded = function () {
        var db = request.result;
        if (!db.objectStoreNames.contains(STORE)) {
          var store = db.createObjectStore(STORE, { keyPath: "id", autoIncrement: true });
          store.createIndex("sheet", "sheet_id", { unique: false });
        }
      };
      request.onsuccess = function () {
        resolve(request.result);
      };
      request.onerror = function () {
        reject(request.error || new Error("Could not open the local database."));
      };
    });
    return dbPromise;
  }

  function withStore(mode, work) {
    return openDB().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction(STORE, mode);
        var store = tx.objectStore(STORE);
        var result;
        try {
          result = work(store);
        } catch (error) {
          reject(error);
          return;
        }
        tx.oncomplete = function () {
          resolve(result && result.__request ? result.__request.result : result);
        };
        tx.onerror = function () {
          reject(tx.error);
        };
        tx.onabort = function () {
          reject(tx.error);
        };
      });
    });
  }

  function requestValue(request) {
    return { __request: request };
  }

  SR.queueAvailable = function () {
    return "indexedDB" in window;
  };

  SR.queueAdd = function (job) {
    return withStore("readwrite", function (store) {
      return requestValue(store.add(job));
    });
  };

  SR.queuePut = function (job) {
    return withStore("readwrite", function (store) {
      return requestValue(store.put(job));
    });
  };

  SR.queueDelete = function (id) {
    return withStore("readwrite", function (store) {
      return requestValue(store.delete(id));
    });
  };

  SR.queueAll = function () {
    return withStore("readonly", function (store) {
      return requestValue(store.getAll());
    }).then(function (jobs) {
      return jobs || [];
    });
  };

  SR.queueCount = function () {
    return withStore("readonly", function (store) {
      return requestValue(store.count());
    });
  };

  SR.queueForSheet = function (sheetId) {
    return SR.queueAll().then(function (jobs) {
      return jobs.filter(function (job) {
        return String(job.sheet_id) === String(sheetId);
      });
    });
  };

  SR.clearQueue = function () {
    return withStore("readwrite", function (store) {
      return requestValue(store.clear());
    });
  };

  SR.csrf = function () {
    var match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : "";
  };

  SR.postJSON = function (url, body) {
    return fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "X-CSRFToken": SR.csrf()
      },
      body: JSON.stringify(body || {})
    }).then(function (response) {
      return response
        .json()
        .catch(function () {
          return {};
        })
        .then(function (data) {
          return { ok: response.ok, status: response.status, data: data };
        });
    });
  };

  SR.dispatch = function (name, detail) {
    window.dispatchEvent(new CustomEvent(name, { detail: detail }));
  };

  SR.toast = function (message, kind) {
    var wrap = document.getElementById("toast-wrap");
    if (!wrap) return;
    var node = document.createElement("div");
    node.className = "toast " + (kind || "");
    node.textContent = message;
    wrap.appendChild(node);
    window.setTimeout(function () {
      node.style.transition = "opacity .3s ease";
      node.style.opacity = "0";
      window.setTimeout(function () {
        node.remove();
      }, 320);
    }, 4500);
  };

  SR.refreshQueueBadges = function () {
    return SR.queueCount()
      .catch(function () {
        return 0;
      })
      .then(function (count) {
        document.querySelectorAll("[data-queue-count]").forEach(function (el) {
          if (el.classList.contains("nav-count")) {
            el.textContent = String(count);
            el.hidden = count === 0;
          } else if (el.classList.contains("pending-badge")) {
            el.textContent = count + " pending";
            el.hidden = count === 0;
          } else {
            el.textContent = String(count);
          }
        });
        document.querySelectorAll("[data-queue-card]").forEach(function (el) {
          el.hidden = count === 0;
        });
        return count;
      });
  };

  function refreshNetwork() {
    var online = navigator.onLine;
    document.querySelectorAll("[data-net-pill]").forEach(function (el) {
      el.textContent = online ? "Online" : "Offline";
      el.classList.toggle("pill-online", online);
      el.classList.toggle("pill-offline", !online);
    });
    document.querySelectorAll("[data-offline-banner]").forEach(function (el) {
      el.hidden = online;
    });
  }

  SR.flushQueue = function () {
    if (flushing) return flushing;
    if (!navigator.onLine) return Promise.resolve({ done: 0 });
    flushing = SR.queueAll()
      .then(function (jobs) {
        var done = 0;
        var index = 0;
        function next() {
          if (index >= jobs.length) return Promise.resolve(done);
          var job = jobs[index++];
          if (job.failed) return next();
          return SR.postJSON(job.url, job.body)
            .then(function (result) {
              if (result.status === 401) return done;
              if (result.ok) {
                done += 1;
                return SR.queueDelete(job.id).then(function () {
                  SR.dispatch("sr:synced", { job: job, data: result.data });
                  return next();
                });
              }
              if (result.status === 409) {
                job.failed = true;
                job.last_error = (result.data && result.data.error) || "This sheet was closed by the school.";
                return SR.queuePut(job).then(function () {
                  SR.dispatch("sr:blocked", { job: job, data: result.data });
                  return next();
                });
              }
              if (result.status >= 500) {
                return Promise.resolve(done);
              }
              job.failed = true;
              job.last_error = (result.data && result.data.error) || "The server rejected this change.";
              return SR.queuePut(job).then(function () {
                SR.dispatch("sr:failed", { job: job, data: result.data });
                return next();
              });
            })
            .catch(function () {
              return done;
            });
        }
        return next();
      })
      .catch(function () {
        return { done: 0 };
      })
      .then(function (result) {
        flushing = null;
        return SR.refreshQueueBadges().then(function () {
          return result || { done: 0 };
        });
      });
    return flushing;
  };

  window.addEventListener("online", function () {
    refreshNetwork();
    SR.flushQueue();
  });
  window.addEventListener("offline", refreshNetwork);

  function init() {
    refreshNetwork();
    SR.refreshQueueBadges();
    if (navigator.storage && navigator.storage.persist) {
      navigator.storage
        .persisted()
        .then(function (already) {
          if (!already) return navigator.storage.persist();
        })
        .catch(function () {});
    }
    if (navigator.onLine) {
      window.setTimeout(function () {
        SR.flushQueue();
      }, 700);
    }
    window.setInterval(function () {
      if (navigator.onLine) SR.flushQueue();
    }, 20000);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
