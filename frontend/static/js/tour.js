(function () {
  "use strict";

  var KEY = "cs-tour-v1";

  var steps = [
    {
      sel: '[data-tour="dashboard"]',
      title: "Your dashboard",
      body: "This is home. It shows how many students, teachers and score sheets you have, and what needs attention today."
    },
    {
      sel: '[data-tour="setup"]',
      title: "Getting started checklist",
      body: "Work down this list once at the beginning of a term. Each Start button takes you to the page that completes the step."
    },
    {
      sel: '[data-tour="sessions"]',
      title: "Sessions and terms",
      body: "Scores always belong to a term. Keep one session and one term active so teachers can enter scores."
    },
    {
      sel: '[data-tour="students"]',
      title: "Students",
      body: "Add one student, a whole class at once, or import an Excel sheet. Every student gets a school ID automatically."
    },
    {
      sel: '[data-tour="teachers"]',
      title: "Teachers",
      body: "Add many teachers at once, or turn on teacher sign-up in Settings and give staff the one-time school code so they create their own accounts."
    },
    {
      sel: '[data-tour="assignments"]',
      title: "Give a class and subject",
      body: "Allocate a class and subject here, or let a teacher tick everything she teaches at once on her phone. Her record sheets are created immediately."
    },
    {
      sel: '[data-tour="sheets"]',
      title: "Score sheets",
      body: "Monitor every sheet here: draft, submitted, approved, published. You can print any record sheet for paper entry."
    },
    {
      sel: null,
      title: "That is the whole loop",
      body: "The question mark button in the top bar replays this tour. Help & guide in the sidebar explains every page, and teachers have their own guide on the phone."
    }
  ];

  var panel = document.getElementById("tour-panel");
  if (!panel) return;

  var countEl = document.getElementById("tour-count");
  var titleEl = document.getElementById("tour-title");
  var bodyEl = document.getElementById("tour-body");
  var nextBtn = document.getElementById("tour-next");
  var backBtn = document.getElementById("tour-back");
  var skipBtn = document.getElementById("tour-skip");

  var active = [];
  var index = 0;
  var highlighted = null;
  var openedSidebar = false;

  function store(value) {
    try {
      if (value === null) localStorage.removeItem(KEY);
      else localStorage.setItem(KEY, value);
    } catch (error) {}
  }

  function seen() {
    try { return localStorage.getItem(KEY); } catch (error) { return "done"; }
  }

  function clearHighlight() {
    if (highlighted) {
      highlighted.classList.remove("tour-highlight");
      highlighted = null;
    }
  }

  function closeSidebar() {
    if (!openedSidebar) return;
    var sidebar = document.getElementById("sidebar");
    if (sidebar) sidebar.classList.remove("open");
    openedSidebar = false;
  }

  function show(i) {
    index = i;
    var step = active[i];
    clearHighlight();
    if (step.sel) {
      var target = document.querySelector(step.sel);
      if (target) {
        target.classList.add("tour-highlight");
        highlighted = target;
        try {
          target.scrollIntoView({ block: "center", inline: "nearest" });
        } catch (error) {}
      }
    }
    countEl.textContent = i + 1 + " of " + active.length;
    titleEl.textContent = step.title;
    bodyEl.textContent = step.body;
    backBtn.disabled = i === 0;
    nextBtn.textContent = i === active.length - 1 ? "Done" : "Next";
    panel.hidden = false;
  }

  function finish() {
    clearHighlight();
    panel.hidden = true;
    closeSidebar();
    store("done");
  }

  function start() {
    active = steps.filter(function (step) {
      return !step.sel || document.querySelector(step.sel);
    });
    if (!active.length) return;
    openedSidebar = window.innerWidth <= 900;
    if (openedSidebar) {
      var sidebar = document.getElementById("sidebar");
      if (sidebar) sidebar.classList.add("open");
    }
    show(0);
  }

  nextBtn.addEventListener("click", function () {
    if (index >= active.length - 1) finish();
    else show(index + 1);
  });

  backBtn.addEventListener("click", function () {
    if (index > 0) show(index - 1);
  });

  skipBtn.addEventListener("click", finish);

  document.addEventListener("keydown", function (event) {
    if (panel.hidden) return;
    if (event.key === "Escape") finish();
    if (event.key === "ArrowRight" && index < active.length - 1) show(index + 1);
    if (event.key === "ArrowLeft" && index > 0) show(index - 1);
  });

  document.querySelectorAll("[data-tour-start]").forEach(function (button) {
    button.addEventListener("click", function () {
      if (!panel.hidden) {
        finish();
        return;
      }
      start();
    });
  });

  window.startTour = start;

  if (!seen() && (location.pathname === "/" || location.pathname === "")) {
    window.setTimeout(start, 700);
  }
})();
