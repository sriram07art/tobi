// StudyFlow — Focus Mode Pomodoro Timer (CSP-safe external script, drift-free clock).
document.addEventListener("DOMContentLoaded", () => {
  const app = document.getElementById("focus-app");
  if (!app) return;

  const userId = app.getAttribute("data-user-id") || "anon";
  const completeUrl = app.getAttribute("data-complete-url");
  const csrfToken = app.getAttribute("data-csrf-token") || "";
  const todayIso = app.getAttribute("data-today-iso") || "";
  const isViewingToday = app.getAttribute("data-is-today") === "true";

  const LEGACY_STORAGE_KEY = "studyflow_focus_state_v1";
  const STORAGE_KEY = `studyflow_focus_state_v2_${userId}`;
  try {
    localStorage.removeItem(LEGACY_STORAGE_KEY);
  } catch (_err) {
    // Ignore storage restrictions.
  }
  const SOUND_KEY = "studyflow_focus_sound";
  const RING_CIRCUMFERENCE = 2 * Math.PI * 112; // ~703.72 matching SVG r=112
  const BASE_TITLE = document.title;

  const MODES = {
    focus: {
      label: "Focus session",
      shortLabel: "Focus",
      minutes: 25,
      grad: "url(#sfGradFocus)",
      badgeClass: "sf-badge-soft-primary",
      nextMode: "short_break",
      nextLabel: "Start short break (5m)",
    },
    short_break: {
      label: "Short break",
      shortLabel: "Short break",
      minutes: 5,
      grad: "url(#sfGradShortBreak)",
      badgeClass: "sf-badge-soft-cyan",
      nextMode: "focus",
      nextLabel: "Start focus (25m)",
    },
    long_break: {
      label: "Long break",
      shortLabel: "Long break",
      minutes: 15,
      grad: "url(#sfGradLongBreak)",
      badgeClass: "sf-badge-soft-pink",
      nextMode: "focus",
      nextLabel: "Start focus (25m)",
    },
  };

  // DOM references
  const timerCard = document.getElementById("focus-timer-card");
  const modeButtons = document.querySelectorAll("[data-focus-mode]");
  const ringEl = document.getElementById("focus-ring-progress");
  const digitsEl = document.getElementById("focus-time-display");
  const captionEl = document.getElementById("focus-mode-caption");
  const statusBadge = document.getElementById("focus-status-badge");
  const subjectSelect = document.getElementById("focus-subject");
  const notesInput = document.getElementById("focus-notes");

  const btnStart = document.getElementById("focus-btn-start");
  const btnPause = document.getElementById("focus-btn-pause");
  const btnResume = document.getElementById("focus-btn-resume");
  const btnReset = document.getElementById("focus-btn-reset");

  const soundToggle = document.getElementById("focus-sound-toggle");
  const soundIconOn = document.getElementById("focus-sound-icon-on");
  const soundIconOff = document.getElementById("focus-sound-icon-off");
  const soundLabel = document.getElementById("focus-sound-label");

  const notifBox = document.getElementById("focus-notification");
  const notifTitle = document.getElementById("focus-notification-title");
  const notifDetail = document.getElementById("focus-notification-detail");
  const notifNextBtn = document.getElementById("focus-next-action");
  const notifCloseBtn = document.getElementById("focus-notification-close");

  const statFocusTime = document.getElementById("stat-today-focus-time");
  const statFocusMins = document.getElementById("stat-today-focus-mins");
  const statFocusCount = document.getElementById("stat-today-focus-count");
  const statBreakCount = document.getElementById("stat-today-break-count");
  const goalLabel = document.getElementById("focus-goal-label");
  const goalBar = document.getElementById("focus-goal-bar");
  const goalBarWrap = document.getElementById("focus-goal-bar-wrap");

  const historyList = document.getElementById("focus-history-list");
  const historyEmpty = document.getElementById("focus-history-empty");
  const historyFocusBadge = document.getElementById("history-focus-badge");
  const historyCountBadge = document.getElementById("history-count-badge");

  // Mutable timer state
  let mode = "focus";
  let status = "idle"; // idle | running | paused | pending_save | completed
  let totalSeconds = MODES.focus.minutes * 60;
  let remainingSeconds = totalSeconds;
  let endTimestamp = null;
  let startedAtIso = null;
  let intervalId = null;
  let suggestedNextMode = "short_break";
  let pendingPayload = null;
  let isSaving = false;
  let notifActionMode = "next"; // "next" | "retry"
  let soundEnabled = localStorage.getItem(SOUND_KEY) !== "off";

  function formatMMSS(sec) {
    const clamped = Math.max(0, Math.ceil(sec));
    const m = Math.floor(clamped / 60);
    const s = clamped % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  function updateSoundUI() {
    if (!soundToggle) return;
    soundToggle.setAttribute("aria-pressed", String(soundEnabled));
    soundIconOn.classList.toggle("d-none", !soundEnabled);
    soundIconOff.classList.toggle("d-none", soundEnabled);
    soundLabel.textContent = soundEnabled ? "Sound on" : "Sound off";
  }

  function playChime() {
    if (!soundEnabled) return;
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      const ctx = new AudioCtx();
      const notes = [523.25, 659.25, 783.99]; // gentle C5-E5-G5 chord arpeggio
      notes.forEach((freq, i) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.value = freq;
        gain.gain.setValueAtTime(0.001, ctx.currentTime + i * 0.14);
        gain.gain.exponentialRampToValueAtTime(0.12, ctx.currentTime + i * 0.14 + 0.03);
        gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + i * 0.14 + 0.65);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(ctx.currentTime + i * 0.14);
        osc.stop(ctx.currentTime + i * 0.14 + 0.7);
      });
    } catch (_err) {
      // Ignore Web Audio restrictions when autoplay is blocked.
    }
  }

  function sendBrowserNotification(title, body) {
    if (!("Notification" in window)) return;
    if (Notification.permission === "granted") {
      try {
        new Notification(title, { body });
      } catch (_err) {
        // Ignore browser notification errors.
      }
    }
  }

  function persistState() {
    if (status === "idle" || status === "completed") {
      localStorage.removeItem(STORAGE_KEY);
      return;
    }
    // Keep strictly non-sensitive timer metadata in localStorage.
    const payload = {
      mode,
      status,
      totalSeconds,
      remainingSeconds,
      endTimestamp,
      startedAtIso,
      subjectId: subjectSelect ? subjectSelect.value : "",
      notes: notesInput ? notesInput.value : "",
      pendingPayload: status === "pending_save" ? pendingPayload : null,
    };
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(payload));
    } catch (_err) {
      // Ignore storage quota errors.
    }
  }

  function renderUI() {
    const cfg = MODES[mode];
    if (timerCard) timerCard.setAttribute("data-active-mode", mode);

    modeButtons.forEach((btn) => {
      const isActive = btn.getAttribute("data-focus-mode") === mode;
      btn.classList.toggle("active", isActive);
      btn.setAttribute("aria-selected", String(isActive));
    });

    if (digitsEl) digitsEl.textContent = formatMMSS(remainingSeconds);
    if (captionEl) captionEl.textContent = cfg.label;
    if (ringEl) {
      ringEl.setAttribute("stroke", cfg.grad);
      const fraction = totalSeconds > 0 ? Math.max(0, Math.min(1, remainingSeconds / totalSeconds)) : 0;
      const offset = RING_CIRCUMFERENCE * (1 - fraction);
      ringEl.style.strokeDasharray = String(RING_CIRCUMFERENCE);
      ringEl.style.strokeDashoffset = String(offset);
    }

    if (statusBadge) {
      let badgeText = "Ready";
      let badgeCls = cfg.badgeClass;
      if (status === "running") {
        badgeText = mode === "focus" ? "Focusing" : "On break";
      } else if (status === "paused") {
        badgeText = "Paused";
        badgeCls = "sf-badge-soft-warning";
      } else if (status === "pending_save") {
        badgeText = "Unsaved";
        badgeCls = "sf-badge-soft-warning";
      } else if (status === "completed") {
        badgeText = "Completed";
        badgeCls = "sf-badge-soft-success";
      }
      statusBadge.className = `badge rounded-pill mb-2 ${badgeCls}`;
      statusBadge.textContent = badgeText;
    }

    // Button visibility matching state machine
    if (btnStart) btnStart.classList.toggle("d-none", status === "running" || status === "paused");
    if (btnPause) btnPause.classList.toggle("d-none", status !== "running");
    if (btnResume) btnResume.classList.toggle("d-none", status !== "paused");

    // Disable subject switching only while actively running
    if (subjectSelect) subjectSelect.disabled = status === "running";

    // Live tab title countdown while running/paused
    if (status === "running" || status === "paused") {
      document.title = `${formatMMSS(remainingSeconds)} · ${cfg.shortLabel} — StudyFlow`;
    } else {
      document.title = BASE_TITLE;
    }
  }

  function showNotification(title, detail, nextModeKey, isError = false, actionLabel = "") {
    if (!notifBox) return;
    notifBox.classList.toggle("is-error", isError);
    notifTitle.textContent = title;
    notifDetail.textContent = detail;
    if (actionLabel === "Retry save") {
      notifActionMode = "retry";
      notifNextBtn.textContent = actionLabel;
      notifNextBtn.classList.remove("d-none");
    } else if (nextModeKey && MODES[nextModeKey]) {
      notifActionMode = "next";
      suggestedNextMode = nextModeKey;
      notifNextBtn.textContent = MODES[mode].nextLabel;
      notifNextBtn.classList.remove("d-none");
    } else {
      notifActionMode = "next";
      notifNextBtn.classList.add("d-none");
    }
    notifBox.classList.remove("d-none");
  }

  function updateStatsDOM(stats) {
    if (!stats) return;
    if (statFocusTime) statFocusTime.textContent = stats.focus_time_label;
    if (statFocusMins) statFocusMins.textContent = `${stats.focus_minutes} min logged today`;
    if (statFocusCount) statFocusCount.textContent = String(stats.focus_sessions);
    if (statBreakCount) statBreakCount.textContent = String(stats.break_sessions);
    if (goalLabel) {
      goalLabel.textContent = `${stats.focus_minutes} / ${stats.goal_minutes} min (${stats.goal_pct}%)`;
    }
    if (goalBar) goalBar.style.width = `${stats.goal_pct}%`;
    if (goalBarWrap) goalBarWrap.setAttribute("aria-valuenow", String(stats.goal_pct));
    if (isViewingToday && historyFocusBadge) {
      historyFocusBadge.textContent = `${stats.focus_time_label} focused`;
    }
  }

  function appendHistoryRow(session) {
    if (!isViewingToday || !historyList || !session) return;
    // Prevent duplicate row rendering if a retry returns an already-saved session.
    if (historyList.querySelector(`[data-session-id="${String(session.id)}"]`)) return;

    const article = document.createElement("article");
    article.className = "sf-focus-history-item";
    article.setAttribute("data-session-id", String(session.id));

    const outer = document.createElement("div");
    outer.className = "d-flex align-items-start justify-content-between gap-2";

    const info = document.createElement("div");
    info.className = "min-w-0 flex-grow-1";

    // Row 1: color dot + subject name + optional code
    const row1 = document.createElement("div");
    row1.className = "d-flex flex-wrap align-items-center gap-2 mb-1";
    const dot = document.createElement("span");
    dot.className = "sf-color-dot";
    dot.style.width = "8px";
    dot.style.height = "8px";
    dot.style.backgroundColor = session.subject_color || "#8B5CF6";
    row1.appendChild(dot);

    const subj = document.createElement("span");
    subj.className = "fw-semibold small text-truncate";
    subj.textContent = session.subject_name || "General study";
    row1.appendChild(subj);

    if (session.subject_code) {
      const code = document.createElement("span");
      code.className = "sf-muted small";
      code.textContent = `(${session.subject_code})`;
      row1.appendChild(code);
    }
    info.appendChild(row1);

    // Row 2: mode badge + duration + completion time
    const row2 = document.createElement("div");
    row2.className = "d-flex flex-wrap align-items-center gap-2 small";
    const badge = document.createElement("span");
    const badgeTone =
      session.mode === "focus"
        ? "sf-badge-soft-primary"
        : session.mode === "short_break"
          ? "sf-badge-soft-cyan"
          : "sf-badge-soft-pink";
    badge.className = `badge rounded-pill ${badgeTone}`;
    badge.style.fontSize = "0.68rem";
    badge.textContent = session.mode_label;
    row2.appendChild(badge);

    const dur = document.createElement("span");
    dur.className = "sf-muted tabular-nums";
    dur.textContent = `${session.duration_minutes} min`;
    row2.appendChild(dur);

    if (session.completed_time) {
      const time = document.createElement("span");
      time.className = "sf-muted tabular-nums";
      time.textContent = `· ${session.completed_time}`;
      row2.appendChild(time);
    }
    info.appendChild(row2);

    if (session.notes) {
      const notesEl = document.createElement("p");
      notesEl.className = "sf-muted small mb-0 mt-1 text-break";
      notesEl.textContent = session.notes;
      info.appendChild(notesEl);
    }

    // Delete form
    const form = document.createElement("form");
    form.method = "post";
    form.action = session.delete_url;
    form.className = "m-0 flex-shrink-0";
    form.addEventListener("submit", (event) => {
      if (!window.confirm("Delete this focus session from history?")) {
        event.preventDefault();
      }
    });

    const csrfInput = document.createElement("input");
    csrfInput.type = "hidden";
    csrfInput.name = "csrf_token";
    csrfInput.value = csrfToken;
    form.appendChild(csrfInput);

    const delBtn = document.createElement("button");
    delBtn.type = "submit";
    delBtn.className = "btn-sf-icon danger";
    delBtn.setAttribute("aria-label", "Delete focus session");
    delBtn.textContent = "×";
    delBtn.style.fontSize = "1.1rem";
    delBtn.style.lineHeight = "1";
    form.appendChild(delBtn);

    outer.appendChild(info);
    outer.appendChild(form);
    article.appendChild(outer);

    historyList.prepend(article);
    historyList.classList.remove("d-none");
    if (historyEmpty) historyEmpty.classList.add("d-none");

    if (historyCountBadge) {
      const count = historyList.querySelectorAll(".sf-focus-history-item").length;
      historyCountBadge.textContent = `${count} session${count === 1 ? "" : "s"}`;
    }
  }

  function clearTick() {
    if (intervalId !== null) {
      clearInterval(intervalId);
      intervalId = null;
    }
  }

  function buildCompletionPayload() {
    if (pendingPayload) return pendingPayload;
    const durationMinutes = MODES[mode].minutes;
    return {
      mode,
      duration_minutes: durationMinutes,
      subject_id: subjectSelect && subjectSelect.value ? subjectSelect.value : null,
      notes: notesInput ? notesInput.value.trim() : "",
      completed_date: todayIso,
      started_at: startedAtIso || new Date().toISOString(),
    };
  }

  async function saveCompletedSession() {
    if (isSaving) return;
    const payload = buildCompletionPayload();
    pendingPayload = payload;
    status = "pending_save";
    persistState();
    renderUI();

    isSaving = true;
    try {
      const response = await fetch(completeUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
          "X-CSRFToken": csrfToken,
        },
        body: JSON.stringify(payload),
      });

      let data = {};
      try {
        data = await response.json();
      } catch (_jsonErr) {
        data = {};
      }

      if (!response.ok) {
        // Never discard pending_save from localStorage when persistence failed.
        let title = "Could not save session";
        let detail = data.error || "Please click Retry save to try again.";
        if (response.status === 401) {
          title = "Session expired — not saved yet";
          detail = "Please log in again and return here to retry saving this session.";
        } else if (response.status === 403) {
          title = "Save blocked (403)";
          detail = data.error || "Permission or session check failed. Refresh and retry saving.";
        } else if (response.status === 400) {
          title = "Could not save session (400)";
          detail = data.error || "Your form token may have expired. Refresh this page to retry saving.";
        } else if (response.status >= 500) {
          title = "Server error — session kept safely";
          detail = "Your completed session is stored locally. Please retry saving shortly.";
        }
        showNotification(title, detail, null, true, "Retry save");
        return;
      }

      // Confirmed HTTP 200 (idempotent duplicate) or 201 (saved): safe to clear localStorage now.
      pendingPayload = null;
      status = "completed";
      persistState();
      renderUI();

      updateStatsDOM(data.today_stats);
      appendHistoryRow(data.session);
      const savedMode = MODES[payload.mode] ? payload.mode : mode;
      showNotification(
        `${MODES[savedMode].shortLabel} complete!`,
        data.message || "Saved to your focus history.",
        MODES[savedMode].nextMode
      );
      sendBrowserNotification(
        `StudyFlow — ${MODES[savedMode].shortLabel} complete!`,
        data.message || "Your session has been saved."
      );
    } catch (_err) {
      // Network/offline failure: keep pending_save in localStorage for retry.
      showNotification(
        "Session finished (offline)",
        "Saved locally in this browser. Click Retry save once you reconnect.",
        null,
        true,
        "Retry save"
      );
    } finally {
      isSaving = false;
    }
  }

  function finishTimer() {
    clearTick();
    remainingSeconds = 0;
    endTimestamp = null;
    if (!startedAtIso) {
      startedAtIso = new Date().toISOString();
    }
    pendingPayload = buildCompletionPayload();
    status = "pending_save";
    persistState();
    renderUI();
    playChime();
    saveCompletedSession();
  }

  function startTick() {
    clearTick();
    intervalId = setInterval(() => {
      if (status !== "running" || !endTimestamp) {
        clearTick();
        return;
      }
      const nextRemaining = Math.max(0, (endTimestamp - Date.now()) / 1000);
      remainingSeconds = nextRemaining;
      renderUI();
      if (nextRemaining <= 0) {
        finishTimer();
      }
    }, 250);
  }

  function confirmDiscardUnsaved() {
    if (status === "pending_save" && pendingPayload) {
      return window.confirm("You have an unsaved completed session. Discard it?");
    }
    return true;
  }

  function switchMode(newMode) {
    if (!MODES[newMode]) return;
    if (status === "running") {
      const ok = window.confirm("A timer is running. Switch mode and reset it?");
      if (!ok) return;
    } else if (!confirmDiscardUnsaved()) {
      return;
    }
    clearTick();
    mode = newMode;
    status = "idle";
    totalSeconds = MODES[newMode].minutes * 60;
    remainingSeconds = totalSeconds;
    endTimestamp = null;
    startedAtIso = null;
    pendingPayload = null;
    persistState();
    renderUI();
  }

  function startTimer() {
    if (status === "pending_save" && !confirmDiscardUnsaved()) {
      return;
    }
    if (status === "completed" || status === "pending_save" || remainingSeconds <= 0) {
      remainingSeconds = MODES[mode].minutes * 60;
      totalSeconds = remainingSeconds;
      startedAtIso = null;
      pendingPayload = null;
    }
    if ("Notification" in window && Notification.permission === "default") {
      Notification.requestPermission().catch(() => {});
    }
    if (!startedAtIso) {
      startedAtIso = new Date().toISOString();
    }
    status = "running";
    endTimestamp = Date.now() + remainingSeconds * 1000;
    if (notifBox) notifBox.classList.add("d-none");
    persistState();
    renderUI();
    startTick();
  }

  function pauseTimer() {
    if (status !== "running") return;
    remainingSeconds = Math.max(0, (endTimestamp - Date.now()) / 1000);
    clearTick();
    status = "paused";
    endTimestamp = null;
    persistState();
    renderUI();
  }

  function resetTimer() {
    if (!confirmDiscardUnsaved()) return;
    clearTick();
    status = "idle";
    totalSeconds = MODES[mode].minutes * 60;
    remainingSeconds = totalSeconds;
    endTimestamp = null;
    startedAtIso = null;
    pendingPayload = null;
    if (notifBox) notifBox.classList.add("d-none");
    persistState();
    renderUI();
  }

  // Event listeners (zero inline handlers for strict CSP)
  modeButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      switchMode(btn.getAttribute("data-focus-mode"));
    });
  });

  if (btnStart) btnStart.addEventListener("click", startTimer);
  if (btnPause) btnPause.addEventListener("click", pauseTimer);
  if (btnResume) btnResume.addEventListener("click", startTimer);
  if (btnReset) btnReset.addEventListener("click", resetTimer);

  if (soundToggle) {
    soundToggle.addEventListener("click", () => {
      soundEnabled = !soundEnabled;
      localStorage.setItem(SOUND_KEY, soundEnabled ? "on" : "off");
      updateSoundUI();
    });
  }

  if (notifCloseBtn) {
    notifCloseBtn.addEventListener("click", () => notifBox.classList.add("d-none"));
  }

  if (notifNextBtn) {
    notifNextBtn.addEventListener("click", () => {
      if (notifActionMode === "retry") {
        saveCompletedSession();
        return;
      }
      notifBox.classList.add("d-none");
      mode = suggestedNextMode;
      status = "idle";
      totalSeconds = MODES[mode].minutes * 60;
      remainingSeconds = totalSeconds;
      startedAtIso = null;
      pendingPayload = null;
      startTimer();
    });
  }

  // Auto-retry an unsaved completed session when connectivity returns.
  window.addEventListener("online", () => {
    if (status === "pending_save" && pendingPayload && !isSaving) {
      saveCompletedSession();
    }
  });

  // Restore active/paused/unsaved timer state after refresh
  function restoreState() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return;
      const saved = JSON.parse(raw);
      if (!saved || !MODES[saved.mode]) return;

      mode = saved.mode;
      totalSeconds = Number(saved.totalSeconds) || MODES[mode].minutes * 60;
      startedAtIso = saved.startedAtIso || null;

      if (subjectSelect && saved.subjectId) {
        const optionExists = Array.from(subjectSelect.options).some(
          (o) => o.value === String(saved.subjectId)
        );
        if (optionExists) subjectSelect.value = String(saved.subjectId);
      }
      if (notesInput && typeof saved.notes === "string") {
        notesInput.value = saved.notes;
      }

      if (saved.status === "pending_save" && saved.pendingPayload) {
        status = "pending_save";
        remainingSeconds = 0;
        pendingPayload = saved.pendingPayload;
        showNotification(
          "Unsaved completed session",
          "We kept your finished session locally. Click Retry save to persist it.",
          null,
          true,
          "Retry save"
        );
        renderUI();
        if (navigator.onLine !== false) {
          saveCompletedSession();
        }
        return;
      }

      if (saved.status === "paused") {
        status = "paused";
        remainingSeconds = Math.max(1, Number(saved.remainingSeconds) || totalSeconds);
      } else if (saved.status === "running" && saved.endTimestamp) {
        const left = (Number(saved.endTimestamp) - Date.now()) / 1000;
        if (left > 0.5) {
          status = "running";
          endTimestamp = Number(saved.endTimestamp);
          remainingSeconds = left;
          startTick();
        } else {
          // Timer elapsed while tab was closed/reloading
          remainingSeconds = 0;
          finishTimer();
          return;
        }
      }
    } catch (_err) {
      localStorage.removeItem(STORAGE_KEY);
    }
  }

  updateSoundUI();
  restoreState();
  renderUI();
});
