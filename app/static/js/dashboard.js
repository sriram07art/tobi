// StudyFlow — Dashboard subject-wise Chart.js renderer (CSP-safe external script).
document.addEventListener("DOMContentLoaded", async () => {
  const root = document.getElementById("dashboard-subject-chart-root");
  if (!root || !window.Chart) return;

  const endpoint = root.getAttribute("data-endpoint");
  if (!endpoint) return;

  const palette = ["#8B5CF6", "#3B82F6", "#EC4899", "#F97316", "#06B6D4"];

  try {
    const response = await fetch(endpoint, { headers: { Accept: "application/json" } });
    if (!response.ok) return;
    const payload = await response.json();
    const subjects = payload.subject_breakdown || [];
    if (!subjects.length) return;

    const canvas = document.getElementById("dashboardSubjectChart");
    if (!canvas) return;

    const labels = subjects.map((s) => s.code || s.name);
    const logged = subjects.map((s) => s.logged_hours);
    const targets = subjects.map((s) => s.target_hours);
    const barColors = subjects.map((s, idx) => s.color || palette[idx % palette.length]);

    new Chart(canvas, {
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
            backgroundColor: "rgba(148, 163, 184, 0.25)",
            borderColor: "rgba(100, 116, 139, 0.45)",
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
              color: "#475569",
              font: { family: "Inter, system-ui, sans-serif", size: 12, weight: 500 },
              generateLabels: (chart) => {
                const items = Chart.defaults.plugins.legend.labels.generateLabels(chart);
                if (items[0]) {
                  items[0].fillStyle = "#8B5CF6";
                  items[0].strokeStyle = "#8B5CF6";
                }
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
            grid: { color: "rgba(226, 232, 240, 0.9)" },
            ticks: { precision: 1, color: "#64748B", font: { size: 11 } },
          },
          x: {
            grid: { display: false },
            ticks: { color: "#475569", font: { size: 11, weight: 600 } },
          },
        },
      },
    });
  } catch (err) {
    console.warn("Could not render dashboard subject chart:", err);
  }
});
