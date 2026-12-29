// StudyFlow — Multi-colour gradient Chart.js renderer for /progress (CSP-safe external file).
document.addEventListener("DOMContentLoaded", async () => {
  const container = document.getElementById("progress-charts-root");
  if (!container) return;

  const endpoint = container.getAttribute("data-endpoint");
  if (!endpoint) return;

  const getChartTheme = () => {
    const isDark = document.documentElement.getAttribute("data-theme") === "dark";
    return {
      yTickColor: isDark ? "#CBD5E1" : "#64748B",
      xTickColor: isDark ? "#E2E8F0" : "#475569",
      gridColor: isDark ? "rgba(148, 163, 184, 0.18)" : "rgba(226, 232, 240, 0.9)",
    };
  };

  const makeVerticalGradient = (canvas, topColor, bottomColor) => {
    const ctx = canvas.getContext("2d");
    const grad = ctx.createLinearGradient(0, 0, 0, 220);
    grad.addColorStop(0, topColor);
    grad.addColorStop(1, bottomColor);
    return grad;
  };

  try {
    const response = await fetch(endpoint, { headers: { Accept: "application/json" } });
    if (!response.ok) return;
    const payload = await response.json();
    const charts = [];
    const t = getChartTheme();

    const dailyCtx = document.getElementById("dailyHoursChart");
    if (dailyCtx && window.Chart) {
      const dailyGrad = makeVerticalGradient(dailyCtx, "#06B6D4", "#3B82F6");
      charts.push(
        new Chart(dailyCtx, {
          type: "bar",
          data: {
            labels: payload.daily_hours.map((d) => d.day),
            datasets: [{
              label: "Hours studied",
              data: payload.daily_hours.map((d) => d.hours),
              backgroundColor: dailyGrad,
              borderRadius: 8,
              maxBarThickness: 42,
            }],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            animation: { duration: 250 },
            plugins: {
              legend: { display: false },
              tooltip: {
                backgroundColor: "#0F172A",
                padding: 10,
                cornerRadius: 8,
                callbacks: { label: (ctx) => `${Number(ctx.parsed.y).toFixed(1)} h` },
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
                ticks: { color: t.xTickColor, font: { size: 12, weight: 600 } },
              },
            },
          },
        })
      );
    }

    const trendCtx = document.getElementById("weeklyTrendChart");
    if (trendCtx && window.Chart) {
      const trendGrad = makeVerticalGradient(trendCtx, "#EC4899", "#8B5CF6");
      charts.push(
        new Chart(trendCtx, {
          type: "bar",
          data: {
            labels: payload.weekly_trend.map((w) => w.label),
            datasets: [{
              label: "Total hours",
              data: payload.weekly_trend.map((w) => w.hours),
              backgroundColor: trendGrad,
              borderRadius: 8,
              maxBarThickness: 46,
            }],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            animation: { duration: 250 },
            plugins: {
              legend: { display: false },
              tooltip: {
                backgroundColor: "#0F172A",
                padding: 10,
                cornerRadius: 8,
                callbacks: { label: (ctx) => `${Number(ctx.parsed.y).toFixed(1)} h` },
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
                ticks: { color: t.xTickColor, font: { size: 12, weight: 600 } },
              },
            },
          },
        })
      );
    }

    document.addEventListener("studyflow:themechange", () => {
      const next = getChartTheme();
      charts.forEach((chart) => {
        chart.options.scales.y.grid.color = next.gridColor;
        chart.options.scales.y.ticks.color = next.yTickColor;
        chart.options.scales.x.ticks.color = next.xTickColor;
        chart.update("none");
      });
    });
  } catch (err) {
    // Accessible HTML tables below both charts remain readable if charts fail to load.
    console.warn("Could not load chart data:", err);
  }
});
