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
      button.setAttribute("aria-label", "Toggle password visibility");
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

  // Reusable duplicate-submit prevention for POST forms (e.g. double-clicking Logout or Delete).
  const resetSubmittingForms = () => {
    document.querySelectorAll('form[data-sf-submitting="1"]').forEach((form) => {
      delete form.dataset.sfSubmitting;
      form.querySelectorAll('button[type="submit"], input[type="submit"]').forEach((btn) => {
        btn.disabled = false;
      });
    });
  };
  window.addEventListener("pageshow", resetSubmittingForms);

  document.querySelectorAll('form[method="post"], form[method="POST"]').forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (event.defaultPrevented) return;
      if (form.dataset.sfSubmitting === "1") {
        event.preventDefault();
        return;
      }

      // Clear local Focus Mode drafts on logout so shared browsers never leak notes across accounts.
      const action = form.getAttribute("action") || "";
      if (action.endsWith("/logout")) {
        try {
          Object.keys(localStorage).forEach((key) => {
            if (key.startsWith("studyflow_focus_state_")) {
              localStorage.removeItem(key);
            }
          });
        } catch (_err) {
          // Ignore storage restrictions.
        }
      }

      form.dataset.sfSubmitting = "1";
      const submitBtn =
        event.submitter && form.contains(event.submitter)
          ? event.submitter
          : form.querySelector('button[type="submit"], input[type="submit"]');
      if (submitBtn) {
        submitBtn.disabled = true;
      }
    });
  });

  // Optional Light / Dark theme toggle (defaults to light theme).
  const THEME_KEY = "studyflow_theme";
  const readThemeCookie = () => {
    const match = document.cookie.match(/(?:^|;\s*)studyflow_theme=(dark|light)(?:;|$)/);
    return match ? match[1] : null;
  };
  const writeThemeCookie = (theme) => {
    const secure = window.location.protocol === "https:" ? "; Secure" : "";
    document.cookie = `studyflow_theme=${theme}; Path=/; Max-Age=31536000; SameSite=Lax${secure}`;
  };
  const applyTheme = (theme, persist = false) => {
    const resolved = theme === "dark" ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", resolved);
    if (persist) {
      try {
        localStorage.setItem(THEME_KEY, resolved);
      } catch (_err) {
        // Ignore storage restrictions.
      }
      writeThemeCookie(resolved);
    }
    document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
      const isDark = resolved === "dark";
      btn.setAttribute("aria-pressed", String(isDark));
      btn.setAttribute("aria-label", isDark ? "Switch to light mode" : "Switch to dark mode");
      const moon = btn.querySelector(".sf-theme-icon-moon");
      const sun = btn.querySelector(".sf-theme-icon-sun");
      if (moon) moon.classList.toggle("d-none", isDark);
      if (sun) sun.classList.toggle("d-none", !isDark);
    });
    const themeMeta = document.querySelector('meta[name="theme-color"]');
    if (themeMeta) {
      themeMeta.setAttribute("content", resolved === "dark" ? "#0F172A" : "#8B5CF6");
    }
    document.dispatchEvent(new CustomEvent("studyflow:themechange", { detail: { theme: resolved } }));
  };

  try {
    const initial =
      readThemeCookie() ||
      localStorage.getItem(THEME_KEY) ||
      document.documentElement.getAttribute("data-theme") ||
      "light";
    applyTheme(initial, false);
    if (!readThemeCookie() && initial === "dark") {
      writeThemeCookie("dark");
    }
  } catch (_err) {
    applyTheme(document.documentElement.getAttribute("data-theme") || "light", false);
  }

  document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const current = document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
      applyTheme(current === "dark" ? "light" : "dark", true);
    });
  });

  // Reliable retry handler for the PWA offline fallback page (progressive enhancement).
  document.querySelectorAll("[data-offline-retry]").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.preventDefault();
      if (button.getAttribute("aria-disabled") === "true") return;

      const retryUrl = button.getAttribute("href") || "/";
      const originalLabel = button.textContent.trim() || "Try again";
      const hint = document.querySelector("[data-offline-hint]");

      button.setAttribute("aria-disabled", "true");
      button.textContent = "Checking…";

      fetch("/health", {
        method: "GET",
        cache: "no-store",
        credentials: "same-origin",
      })
        .then(() => {
          if (window.location.pathname === retryUrl && !window.location.search) {
            window.location.reload();
          } else {
            window.location.replace(retryUrl);
          }
        })
        .catch(() => {
          button.removeAttribute("aria-disabled");
          button.textContent = originalLabel;
          if (hint) {
            hint.textContent = "Still offline — check your connection and tap Try again.";
          }
        });
    });
  });
});

// Register the root-scoped Service Worker for Android/Chrome PWA installability.
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {
      // Ignore registration failures on unsupported/insecure contexts.
    });
  });
}
