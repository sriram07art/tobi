// StudyFlow — Dashboard subject-wise Chart.js renderer (CSP-safe external script).
document.addEventListener("DOMContentLoaded", async () => {
  const root = document.getElementById("dashboard-subject-chart-root");
  if (!root || !window.Chart) return;

  const palette = ["#8B5CF6", "#3B82F6", "#EC4899", "#F97316", "#06B6D4"];

  const getChartTheme = () => {
    const isDark = document.documentElement.getAttribute("data-theme") === "dark";
    return {
      legendColor: isDark ? "#E2E8F0" : "#475569",
      yTickColor: isDark ? "#CBD5E1" : "#64748B",
      xTickColor: isDark ? "#E2E8F0" : "#475569",
      gridColor: isDark ? "rgba(148, 163, 184, 0.18)" : "rgba(226, 232, 240, 0.9)",
      targetFill: isDark ? "rgba(148, 163, 184, 0.22)" : "rgba(148, 163, 184, 0.25)",
      targetBorder: isDark ? "rgba(148, 163, 184, 0.5)" : "rgba(100, 116, 139, 0.45)",
    };
  };

  try {
    let subjects = [];
    const inlineRaw = root.getAttribute("data-subject-breakdown");
    if (inlineRaw) {
      subjects = JSON.parse(inlineRaw) || [];
    } else {
      const endpoint = root.getAttribute("data-endpoint");
      if (!endpoint) return;
      const response = await fetch(endpoint, { headers: { Accept: "application/json" } });
      if (!response.ok) return;
      const payload = await response.json();
      subjects = payload.subject_breakdown || [];
    }
    if (!subjects.length) return;

    const canvas = document.getElementById("dashboardSubjectChart");
    if (!canvas) return;

    const labels = subjects.map((s) => s.code || s.name);
    const logged = subjects.map((s) => s.logged_hours);
    const targets = subjects.map((s) => s.target_hours);
    const barColors = subjects.map((s, idx) => s.color || palette[idx % palette.length]);
    const t = getChartTheme();

    const chart = new Chart(canvas, {
      type: "bar",
      data: {
        labels,
        datasets: [
          {
            label: "Hours studied",
            data: logged,
            backgroundColor: barColors,
            borderRadius: 8,
            maxBarThickness: 36,
          },
          {
            label: "Weekly target",
            data: targets,
            backgroundColor: t.targetFill,
            borderColor: t.targetBorder,
            borderWidth: 1,
            borderRadius: 8,
            maxBarThickness: 36,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: { duration: 250 },
        plugins: {
          legend: {
            position: "bottom",
            labels: {
              usePointStyle: true,
              boxWidth: 8,
              color: t.legendColor,
              font: { family: "Inter, system-ui, sans-serif", size: 12, weight: 500 },
              generateLabels: (c) => {
                const items = Chart.defaults.plugins.legend.labels.generateLabels(c);
                const cur = getChartTheme();
                if (items[0]) {
                  items[0].fillStyle = "#8B5CF6";
                  items[0].strokeStyle = "#8B5CF6";
                }
                items.forEach((item) => {
                  item.fontColor = cur.legendColor;
                });
                return items;
              },
            },
          },
          tooltip: {
            backgroundColor: "#0F172A",
            padding: 10,
            cornerRadius: 8,
            callbacks: {
              label: (ctx) => `${ctx.dataset.label}: ${Number(ctx.parsed.y).toFixed(1)} h`,
            },
          },
        },
        scales: {
          y: {
            beginAtZero: true,
            grid: { color: t.gridColor },
            ticks: { precision: 1, color: t.yTickColor, font: { size: 11 } },
          },
          x: {
            grid: { display: false },
            ticks: { color: t.xTickColor, font: { size: 11, weight: 600 } },
          },
        },
      },
    });

    document.addEventListener("studyflow:themechange", () => {
      const next = getChartTheme();
      chart.data.datasets[1].backgroundColor = next.targetFill;
      chart.data.datasets[1].borderColor = next.targetBorder;
      chart.options.plugins.legend.labels.color = next.legendColor;
      chart.options.scales.y.grid.color = next.gridColor;
      chart.options.scales.y.ticks.color = next.yTickColor;
      chart.options.scales.x.ticks.color = next.xTickColor;
      chart.update("none");
    });
  } catch (err) {
    console.warn("Could not render dashboard subject chart:", err);
  }
});
