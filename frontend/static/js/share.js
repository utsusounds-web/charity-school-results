/* Share / copy helpers for the teacher connection link.
   Buttons opt in with data-copy-link="URL" or
   data-share-link + data-share-title + data-share-text + data-share-url. */
(function () {
  "use strict";

  function feedback(button, text) {
    if (!button || button.dataset.originalText === undefined) return;
    button.textContent = text;
    window.setTimeout(function () {
      button.textContent = button.dataset.originalText;
    }, 1800);
  }

  function copyText(text, button) {
    function done() {
      if (button) feedback(button, "Copied!");
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, function () {
        fallback();
      });
    } else {
      fallback();
    }
    function fallback() {
      var area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      try {
        document.execCommand("copy");
        done();
      } catch (err) {
        if (button) feedback(button, "Select and copy the link");
      }
      document.body.removeChild(area);
    }
  }

  document.querySelectorAll("[data-copy-link]").forEach(function (button) {
    button.dataset.originalText = button.textContent.trim();
    button.addEventListener("click", function () {
      copyText(button.dataset.copyLink, button);
    });
  });

  document.querySelectorAll("[data-share-link]").forEach(function (button) {
    button.dataset.originalText = button.textContent.trim();
    button.addEventListener("click", function () {
      var payload = {
        title: button.dataset.shareTitle || document.title,
        text: button.dataset.shareText || "",
        url: button.dataset.shareUrl || button.dataset.copyLink || ""
      };
      if (navigator.share) {
        navigator.share(payload).catch(function () {
          /* User cancelled the share sheet; nothing to do. */
        });
      } else {
        copyText(payload.text ? payload.text + " " + payload.url : payload.url, button);
      }
    });
  });
})();
