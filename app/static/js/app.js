// StudyFlow — shared client-side interactions (zero inline handlers for strict CSP).

document.addEventListener("DOMContentLoaded", () => {
  // Password visibility toggle buttons on Login / Register / Profile forms.
  document.querySelectorAll("[data-toggle-password]").forEach((button) => {
    button.addEventListener("click", () => {
      const targetId = button.getAttribute("data-toggle-password");
      const input = targetId ? document.getElementById(targetId) : null;
      if (!input) return;

      const showing = input.type === "text";
      input.type = showing ? "password" : "text";
      button.setAttribute("aria-label", showing ? "Show password" : "Hide password");
      button.setAttribute("aria-pressed", String(!showing));

      const icon = button.querySelector("i");
      if (icon) {
        icon.classList.toggle("bi-eye", showing);
        icon.classList.toggle("bi-eye-slash", !showing);
      }
      const label = button.querySelector("span");
      if (label) {
        label.textContent = showing ? "Show" : "Hide";
      }
    });
  });

  // Auto-submit filter dropdowns (e.g. subject selector on /progress).
  document.querySelectorAll("select[data-auto-submit]").forEach((select) => {
    select.addEventListener("change", () => {
      if (select.form) select.form.submit();
    });
  });

  // Confirmation prompt for destructive forms and buttons.
  document.querySelectorAll("form[data-confirm]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      const msg = form.getAttribute("data-confirm");
      if (msg && !window.confirm(msg)) {
        event.preventDefault();
      }
    });
  });

  document.querySelectorAll("button[data-confirm]").forEach((button) => {
    button.addEventListener("click", (event) => {
      const msg = button.getAttribute("data-confirm");
      if (msg && !window.confirm(msg)) {
        event.preventDefault();
      }
    });
  });

  // Optional Light / Dark theme toggle (defaults to light theme).
  const THEME_KEY = "studyflow_theme";
  const applyTheme = (theme) => {
    const resolved = theme === "dark" ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", resolved);
    document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
      const isDark = resolved === "dark";
      btn.setAttribute("aria-pressed", String(isDark));
      btn.setAttribute("aria-label", isDark ? "Switch to light mode" : "Switch to dark mode");
      const moon = btn.querySelector(".sf-theme-icon-moon");
      const sun = btn.querySelector(".sf-theme-icon-sun");
      if (moon) moon.classList.toggle("d-none", isDark);
      if (sun) sun.classList.toggle("d-none", !isDark);
    });
  };

  try {
    applyTheme(localStorage.getItem(THEME_KEY) || "light");
  } catch (_err) {
    applyTheme("light");
  }

  document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const current = document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
      const next = current === "dark" ? "light" : "dark";
      try {
        localStorage.setItem(THEME_KEY, next);
      } catch (_err) {
        // Ignore storage restrictions.
      }
      applyTheme(next);
    });
  });
});
