(function () {
  "use strict";
  var node = document.getElementById("analytics-data");
  if (!node || typeof Chart === "undefined") return;
  var data;
  try { data = JSON.parse(node.textContent || "{}"); } catch (e) { return; }
  var palette = data.palette || ["#0b2545", "#0f766e", "#c9a227"];
  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.color = "#475569";
  var grid = { color: "#e2e8f0" };
  var pctAxis = {
    beginAtZero: true,
    max: 100,
    grid: grid,
    ticks: { callback: function (value) { return value + "%"; } },
  };

  function mount(id, config) {
    var canvas = document.getElementById(id);
    if (canvas) new Chart(canvas, config);
  }

  var subjects = data.subjects || { labels: [], averages: [], pass_rates: [] };
  mount("subjectChart", {
    type: "bar",
    data: {
      labels: subjects.labels,
      datasets: [
        { label: "Average %", data: subjects.averages, backgroundColor: palette[0], borderRadius: 4 },
        { label: "Pass rate %", data: subjects.pass_rates, backgroundColor: palette[1], borderRadius: 4 },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: { y: pctAxis, x: { grid: { display: false } } },
      plugins: {
        legend: { position: "bottom" },
        tooltip: { callbacks: { label: function (ctx) { return ctx.dataset.label + ": " + ctx.parsed.y + "%"; } } },
      },
    },
  });

  var grades = data.grades || { labels: [], data: [] };
  mount("gradeChart", {
    type: "doughnut",
    data: {
      labels: grades.labels,
      datasets: [{
        data: grades.data,
        backgroundColor: grades.labels.map(function (_, index) { return palette[index % palette.length]; }),
        borderColor: "#fff",
        borderWidth: 2,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      cutout: "58%",
      plugins: {
        legend: { position: "right" },
        tooltip: { callbacks: { label: function (ctx) { return ctx.label + ": " + ctx.parsed + " result(s)"; } } },
      },
    },
  });

  var classes = data.classes || { labels: [], averages: [] };
  mount("classChart", {
    type: "bar",
    data: {
      labels: classes.labels,
      datasets: [{ label: "Average %", data: classes.averages, backgroundColor: palette[2], borderRadius: 4 }],
    },
    options: {
      indexAxis: "y",
      responsive: true,
      maintainAspectRatio: false,
      scales: { x: pctAxis, y: { grid: { display: false } } },
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: function (ctx) { return ctx.parsed.x + "%"; } } },
      },
    },
  });

  var trend = data.trend || { labels: [], averages: [] };
  mount("trendChart", {
    type: "line",
    data: {
      labels: trend.labels,
      datasets: [{
        label: "Average %",
        data: trend.averages,
        borderColor: palette[1],
        backgroundColor: "rgba(15,118,110,.14)",
        fill: true,
        tension: 0.35,
        pointBackgroundColor: palette[1],
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: { y: pctAxis, x: { grid: { display: false } } },
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: function (ctx) { return ctx.parsed.y + "%"; } } },
      },
    },
  });
})();
