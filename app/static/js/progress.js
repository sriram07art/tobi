// StudyFlow — Chart.js renderer for /progress (external file so strict CSP needs no inline scripts).
document.addEventListener("DOMContentLoaded", async () => {
  const container = document.getElementById("progress-charts-root");
  if (!container) return;

  const endpoint = container.getAttribute("data-endpoint");
  if (!endpoint) return;

  try {
    const response = await fetch(endpoint, { headers: { Accept: "application/json" } });
    if (!response.ok) return;
    const payload = await response.json();

    const dailyCtx = document.getElementById("dailyHoursChart");
    if (dailyCtx && window.Chart) {
      new Chart(dailyCtx, {
        type: "bar",
        data: {
          labels: payload.daily_hours.map((d) => d.day),
          datasets: [{
            label: "Hours studied",
            data: payload.daily_hours.map((d) => d.hours),
            backgroundColor: "#0F766E",
            borderRadius: 6,
          }],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: {
            y: { beginAtZero: true, ticks: { precision: 1 } },
            x: { grid: { display: false } },
          },
        },
      });
    }

    const trendCtx = document.getElementById("weeklyTrendChart");
    if (trendCtx && window.Chart) {
      new Chart(trendCtx, {
        type: "bar",
        data: {
          labels: payload.weekly_trend.map((w) => w.label),
          datasets: [{
            label: "Total hours",
            data: payload.weekly_trend.map((w) => w.hours),
            backgroundColor: "#4338CA",
            borderRadius: 6,
          }],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: {
            y: { beginAtZero: true, ticks: { precision: 1 } },
            x: { grid: { display: false } },
          },
        },
      });
    }
  } catch (err) {
    // Accessible HTML tables below both charts remain readable if charts fail to load.
    console.warn("Could not load chart data:", err);
  }
});
