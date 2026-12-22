(function () {
  "use strict";
  const dataEl = document.getElementById("charts-data");
  if (!dataEl || typeof Chart === "undefined") return;
  const charts = JSON.parse(dataEl.textContent);
  const palette = ["#1f4fd8", "#1a7f4b", "#c4321c", "#a8620a", "#7a3fd1", "#0f8ea3", "#8a8f98", "#d1327a"];
  const semantic = { Uploaded: "#1f4fd8", Processed: "#1a7f4b", Succeeded: "#1a7f4b", Failed: "#c4321c", "Failed jobs": "#c4321c" };

  document.querySelectorAll("canvas[data-chart]").forEach(function (canvas) {
    const cfg = charts[canvas.dataset.chart];
    if (!cfg) return;
    const isDonut = cfg.type === "doughnut";
    const hasData = (cfg.datasets || []).some(function (d) { return d.data.some(function (v) { return v > 0; }); });
    if (!hasData && isDonut) {
      canvas.replaceWith(Object.assign(document.createElement("p"), { className: "empty", textContent: "No data for this period." }));
      return;
    }
    const datasets = cfg.datasets.map(function (d, i) {
      const color = semantic[d.label] || palette[i % palette.length];
      if (isDonut) return { data: d.data, backgroundColor: cfg.labels.map(function (_, j) { return palette[j % palette.length]; }), borderWidth: 1 };
      return {
        label: d.label, data: d.data, borderColor: color, backgroundColor: cfg.type === "line" ? color + "22" : color,
        tension: 0.3, fill: false, borderRadius: 3, pointRadius: cfg.type === "line" && cfg.labels.length > 40 ? 0 : 3,
      };
    });
    const options = {
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { display: isDonut || datasets.length > 1, position: isDonut ? "right" : "top" } },
    };
    if (!isDonut) {
      options.indexAxis = cfg.horizontal ? "y" : "x";
      options.scales = {
        x: { stacked: !!cfg.stacked, ticks: { maxTicksLimit: 12, autoSkip: true } },
        y: { stacked: !!cfg.stacked, beginAtZero: true, ticks: { precision: 0 } },
      };
    }
    new Chart(canvas, { type: cfg.type, data: { labels: cfg.labels, datasets: datasets }, options: options });
  });
})();
