(function () {
  "use strict";

  function confirmText(element) {
    return element && element.dataset && element.dataset.confirm ? element.dataset.confirm : "";
  }

  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (!(form instanceof HTMLFormElement)) return;
    if (form.dataset.submitting === "1") {
      event.preventDefault();
      return;
    }
    var message = confirmText(event.submitter) || confirmText(form);
    if (message && !window.confirm(message)) {
      event.preventDefault();
      return;
    }
    form.dataset.submitting = "1";
  });

  document.addEventListener("click", function (event) {
    var link = event.target.closest ? event.target.closest("a[data-confirm]") : null;
    if (link && !window.confirm(confirmText(link))) {
      event.preventDefault();
      return;
    }
    var sidebar = document.getElementById("sidebar");
    if (!sidebar || !sidebar.classList.contains("open")) return;
    if (event.target.closest(".sidebar-toggle")) return;
    if (sidebar.contains(event.target)) return;
    sidebar.classList.remove("open");
  });

  window.addEventListener("pageshow", function () {
    document.querySelectorAll("form[data-submitting]").forEach(function (form) {
      delete form.dataset.submitting;
    });
  });

  document.querySelectorAll(".messages .message").forEach(function (box) {
    if (box.classList.contains("error")) return;
    window.setTimeout(function () {
      box.style.transition = "opacity .4s ease";
      box.style.opacity = "0";
      window.setTimeout(function () {
        box.remove();
      }, 420);
    }, 7000);
  });

  document.querySelectorAll(".tabular, .score-table td.right, .data td.right").forEach(function (cell) {
    if (!cell.querySelector("input, a, button")) cell.classList.add("tabular");
  });
})();
