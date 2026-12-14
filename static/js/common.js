/**
 * Shared light-first UI utilities: CIT-branded sticky navbar with sliding active pill,
 * header Refresh Now modal + polling, footer, toast notifications, count-up, and avatars.
 */

const FACULTY_PIN_KEY = "lt_faculty_pin";
let _statusPollStarted = false;
let _knownLastRunId = null;
let _knownLastFinishedAt = null;
let _cooldownSeconds = 0;
let _cooldownTimer = null;
let _activeRunId = null;
let _progressTimer = null;

(function initTheme() {
  const saved = localStorage.getItem("theme");
  // Light theme is default; dark mode only if user explicitly enabled it
  if (saved === "dark") {
    document.documentElement.classList.add("dark");
  } else {
    document.documentElement.classList.remove("dark");
  }
})();

function toggleTheme() {
  const isDark = document.documentElement.classList.toggle("dark");
  localStorage.setItem("theme", isDark ? "dark" : "light");
  window.dispatchEvent(new CustomEvent("themechange", { detail: { dark: isDark } }));
}

function escapeHtml(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function formatISTDateTime(isoString) {
  if (!isoString) return "Never";
  const d = new Date(isoString);
  if (Number.isNaN(d.getTime())) return isoString;
  return (
    d.toLocaleString("en-IN", {
      timeZone: "Asia/Kolkata",
      day: "2-digit",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      hour12: true,
    }) + " IST"
  );
}

function formatRelativeTime(isoString) {
  if (!isoString) return "Never";
  const d = new Date(isoString);
  if (Number.isNaN(d.getTime())) return "Unknown";
  const diffSec = Math.max(0, Math.floor((Date.now() - d.getTime()) / 1000));
  if (diffSec < 60) return "Just now";
  const mins = Math.floor(diffSec / 60);
  if (mins < 60) return `${mins} min${mins === 1 ? "" : "s"} ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs} hr${hrs === 1 ? "" : "s"} ago`;
  const days = Math.floor(hrs / 24);
  return `${days} day${days === 1 ? "" : "s"} ago`;
}

async function apiGet(url) {
  const res = await fetch(url);
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (data.detail) msg = data.detail;
    } catch (_) {}
    throw new Error(msg);
  }
  return res.json();
}

function showToast(message, type = "info", duration = 3600) {
  let container = document.getElementById("toast-container");
  if (!container) {
    container = document.createElement("div");
    container.id = "toast-container";
    container.className = "fixed bottom-5 right-5 z-50 flex flex-col gap-2.5 max-w-sm w-full pointer-events-none px-4 sm:px-0";
    document.body.appendChild(container);
  }

  const styles = {
    success: "bg-white dark:bg-slate-900 border-emerald-200 dark:border-emerald-700 text-slate-800 dark:text-emerald-100",
    error: "bg-white dark:bg-slate-900 border-rose-200 dark:border-rose-700 text-slate-800 dark:text-rose-100",
    warning: "bg-white dark:bg-slate-900 border-amber-200 dark:border-amber-700 text-slate-800 dark:text-amber-100",
    info: "bg-white dark:bg-slate-900 border-indigo-200 dark:border-indigo-700 text-slate-800 dark:text-slate-100",
  };
  const dotColors = {
    success: "bg-emerald-500",
    error: "bg-rose-500",
    warning: "bg-amber-500",
    info: "bg-indigo-500",
  };

  const toast = document.createElement("div");
  toast.className = `pointer-events-auto flex items-center gap-3 px-4 py-3 rounded-2xl border shadow-lg text-sm font-medium transition-all duration-300 translate-y-2 opacity-0 ${styles[type] || styles.info}`;
  toast.innerHTML = `
    <span class="w-2.5 h-2.5 rounded-full shrink-0 ${dotColors[type] || dotColors.info}"></span>
    <span class="flex-1">${escapeHtml(message)}</span>
  `;
  container.appendChild(toast);

  requestAnimationFrame(() => toast.classList.remove("translate-y-2", "opacity-0"));
  setTimeout(() => {
    toast.classList.add("translate-y-2", "opacity-0");
    setTimeout(() => toast.remove(), 300);
  }, duration);
}

function animateCountUp(el, targetValue, prefix = "", suffix = "", duration = 600) {
  if (!el) return;
  if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    el.textContent = `${prefix}${Number(targetValue).toLocaleString()}${suffix}`;
    return;
  }
  const isFloat = !Number.isInteger(targetValue);
  const startTime = performance.now();
  function step(now) {
    const progress = Math.min(1, (now - startTime) / duration);
    const eased = 1 - Math.pow(1 - progress, 3);
    const current = targetValue * eased;
    const formatted = isFloat ? current.toFixed(1) : Math.round(current).toLocaleString();
    el.textContent = `${prefix}${formatted}${suffix}`;
    if (progress < 1) requestAnimationFrame(step);
  }
  requestAnimationFrame(step);
}

const AVATAR_GRADIENTS = [
  "from-indigo-500 to-blue-600",
  "from-amber-500 to-orange-500",
  "from-emerald-500 to-teal-600",
  "from-violet-500 to-purple-600",
  "from-rose-500 to-pink-500",
  "from-sky-500 to-cyan-600",
];

function getInitials(name) {
  if (!name) return "?";
  const parts = name.trim().split(/\s+/);
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

function getAvatarGradient(name) {
  let hash = 0;
  for (let i = 0; i < (name || "").length; i++) {
    hash = name.charCodeAt(i) + ((hash << 5) - hash);
  }
  return AVATAR_GRADIENTS[Math.abs(hash) % AVATAR_GRADIENTS.length];
}

function renderAvatar(name, sizeClass = "w-9 h-9 text-xs") {
  return `<div class="${sizeClass} rounded-full bg-gradient-to-br ${getAvatarGradient(name)} text-white font-bold flex items-center justify-center shrink-0 shadow-sm">${escapeHtml(getInitials(name))}</div>`;
}

function renderLagHint(newlySolved, submissions) {
  if (newlySolved > submissions) {
    return `
      <span
        class="inline-flex items-center justify-center ml-1 text-amber-500 cursor-help align-middle"
        title="Submission calendar may lag behind solved count"
      >
        <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
          <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z"/>
        </svg>
      </span>
    `;
  }
  return "";
}

function renderStatusBadge(status, isStale = false) {
  const map = {
    ok: "bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/50 dark:text-emerald-300 dark:border-emerald-800",
    pending: "bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700",
    not_found: "bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/50 dark:text-rose-300 dark:border-rose-800",
    private: "bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/50 dark:text-amber-300 dark:border-amber-800",
    error: "bg-red-50 text-red-700 border-red-200 dark:bg-red-950/50 dark:text-red-300 dark:border-red-800",
  };
  const cls = map[status] || map.pending;
  const staleHtml = isStale
    ? `<span class="ml-1 px-1.5 py-0.5 rounded-full text-[10px] font-semibold bg-amber-50 text-amber-700 border border-amber-200 dark:bg-amber-950/50 dark:text-amber-300 dark:border-amber-800" title="Data older than 24 hours">stale</span>`
    : "";
  return `<span class="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold border ${cls}">${escapeHtml(status)}</span>${staleHtml}`;
}

function toggleMobileMenu() {
  const menu = document.getElementById("mobile-nav-menu");
  if (menu) menu.classList.toggle("hidden");
}

function renderNavbar(activePage) {
  const navEl = document.getElementById("navbar");
  if (!navEl) return;

  const links = [
    { href: "/", key: "home", label: "Home" },
    { href: "/year/1", key: "year1", label: "1st Year" },
    { href: "/year/2", key: "year2", label: "2nd Year" },
    { href: "/year/3", key: "year3", label: "3rd Year" },
    { href: "/reports", key: "reports", label: "Monthly Reports" },
    { href: "/students", key: "students", label: "Students" },
    { href: "/admin", key: "admin", label: "Admin" },
  ];

  const desktopLinksHtml = links
    .map((l) => {
      const active = l.key === activePage;
      const cls = active
        ? "text-indigo-700 dark:text-indigo-300 font-bold"
        : "text-slate-600 dark:text-slate-300 hover:text-indigo-600 dark:hover:text-white font-medium";
      return `<a href="${l.href}" data-nav-key="${l.key}" class="nav-link relative z-10 px-3.5 py-1.5 rounded-xl text-sm transition-colors ${cls}">${l.label}</a>`;
    })
    .join("");

  const mobileLinksHtml = links
    .map((l) => {
      const active = l.key === activePage;
      const cls = active
        ? "bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300 font-bold"
        : "text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 font-medium";
      return `<a href="${l.href}" class="block px-3.5 py-2.5 rounded-xl text-sm ${cls}">${l.label}</a>`;
    })
    .join("");

  navEl.innerHTML = `
    <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
      <div class="flex items-center justify-between h-[72px] gap-3">
        <!-- Brand: CIT Logo + Title -->
        <a href="/" class="flex items-center gap-3 min-w-0 group">
          <img
            src="/static/images/cit-logo.png"
            alt="Chennai Institute of Technology"
            class="h-11 w-auto rounded-lg object-contain shrink-0 shadow-sm"
            onerror="this.style.display='none'; document.getElementById('cit-fallback').classList.remove('hidden');"
          />
          <span id="cit-fallback" class="hidden px-2.5 py-1.5 rounded-xl bg-amber-400 text-slate-900 font-extrabold text-xs shrink-0">Chennai Institute of Technology</span>
          <div class="min-w-0">
            <div class="font-extrabold text-slate-900 dark:text-white leading-tight text-base sm:text-lg tracking-tight truncate">LeetCode Tracker</div>
            <div class="text-[11px] sm:text-xs text-slate-500 dark:text-slate-400 truncate">Department of Information Technology</div>
          </div>
        </a>

        <!-- Desktop Nav with sliding pill -->
        <div id="desktop-nav-group" class="hidden md:flex items-center gap-1 relative bg-slate-100/80 dark:bg-slate-800/70 p-1 rounded-2xl border border-slate-200/70 dark:border-slate-700/60">
          <div id="nav-active-pill" class="absolute top-1 bottom-1 rounded-xl bg-white dark:bg-slate-900 shadow-sm border border-slate-200/80 dark:border-slate-700 transition-all duration-300 ease-out pointer-events-none" style="opacity:0"></div>
          ${desktopLinksHtml}
        </div>

        <!-- Right Actions: Refresh Now + Theme + Mobile Hamburger -->
        <div class="flex items-center gap-2 shrink-0">
          <button
            id="header-refresh-btn"
            onclick="handleHeaderRefreshClick()"
            class="btn-ripple inline-flex items-center gap-1.5 px-3 sm:px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs sm:text-sm font-semibold shadow-sm shadow-indigo-600/20 transition-all disabled:opacity-55 disabled:cursor-not-allowed"
          >
            <svg id="header-refresh-icon" class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"/>
            </svg>
            <span id="header-refresh-text" class="hidden sm:inline">Refresh now</span>
          </button>

          <button
            onclick="toggleTheme()"
            aria-label="Toggle theme"
            class="p-2 rounded-xl text-slate-500 hover:text-slate-900 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800 border border-slate-200/80 dark:border-slate-700 transition-colors"
            title="Toggle light / dark mode"
          >
            <svg class="w-4 h-4 hidden dark:block" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 3v1m0 16v1m9-9h-1M4 12H3m15.364 6.364l-.707-.707M6.343 6.343l-.707-.707m12.728 0l-.707.707M6.343 17.657l-.707.707M16 12a4 4 0 11-8 0 4 4 0 018 0z"/>
            </svg>
            <svg class="w-4 h-4 block dark:hidden" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M20.354 15.354A9 9 0 018.646 3.646 9.003 9.003 0 0012 21a9.003 9.003 0 008.354-5.646z"/>
            </svg>
          </button>

          <button
            onclick="toggleMobileMenu()"
            aria-label="Open menu"
            class="md:hidden p-2 rounded-xl text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 border border-slate-200/80 dark:border-slate-700"
          >
            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 6h16M4 12h16M4 18h16"/>
            </svg>
          </button>
        </div>
      </div>

      <!-- Mobile Hamburger Drawer -->
      <div id="mobile-nav-menu" class="hidden md:hidden pb-4 pt-1 space-y-1 border-t border-slate-100 dark:border-slate-800">
        ${mobileLinksHtml}
      </div>
    </div>
  `;

  // Position sliding active pill
  requestAnimationFrame(() => positionNavPill(activePage));
  window.addEventListener("resize", () => positionNavPill(activePage));

  ensureRefreshModalsInjected();
  if (!_statusPollStarted) {
    _statusPollStarted = true;
    pollStatusOnce();
    setInterval(pollStatusOnce, 20000);
  }
}

function positionNavPill(activePage) {
  const pill = document.getElementById("nav-active-pill");
  const link = document.querySelector(`#desktop-nav-group a[data-nav-key="${activePage}"]`);
  if (!pill || !link) return;
  pill.style.left = `${link.offsetLeft}px`;
  pill.style.width = `${link.offsetWidth}px`;
  pill.style.opacity = "1";
}

function renderFooter(lastUpdatedIso = null) {
  const el = document.getElementById("app-footer");
  if (!el) return;
  el.innerHTML = `
    <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6 flex flex-col sm:flex-row items-center justify-between gap-2 text-xs text-slate-500 dark:text-slate-400">
      <div class="font-medium">Chennai Institute of Technology - Department of Information Technology</div>
      <div class="inline-flex items-center gap-2">
        <span class="w-2 h-2 rounded-full bg-emerald-500 animate-pulse"></span>
        <span>Last updated:</span>
        <span id="footer-last-updated" class="font-semibold text-slate-700 dark:text-slate-200">${escapeHtml(formatISTDateTime(lastUpdatedIso))}</span>
      </div>
    </div>
  `;
}

/* --- Header Refresh Now (Faculty PIN + Live Progress + Cooldown + 20s Polling) --- */

function ensureRefreshModalsInjected() {
  if (document.getElementById("pin-modal")) return;
  const wrap = document.createElement("div");
  wrap.innerHTML = `
    <div id="pin-modal" class="hidden fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 backdrop-blur-sm p-4">
      <div class="w-full max-w-sm bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-6 shadow-2xl animate-page-enter">
        <h3 class="text-lg font-bold text-slate-900 dark:text-white">Faculty Refresh</h3>
        <p class="text-xs text-slate-500 dark:text-slate-400 mt-1 mb-4">Enter the faculty PIN (or admin password) to start a live LeetCode sync. Remembered for this session.</p>
        <div id="pin-error" class="hidden mb-3 p-2.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-600 text-xs"></div>
        <form onsubmit="submitFacultyPin(event)" class="space-y-3">
          <input id="faculty-pin-input" type="password" required placeholder="Enter PIN" class="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500" />
          <div class="flex justify-end gap-2 pt-1">
            <button type="button" onclick="closePinModal()" class="px-4 py-2 rounded-xl text-xs font-semibold border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800">Cancel</button>
            <button type="submit" class="btn-ripple px-4 py-2 rounded-xl text-xs font-semibold bg-indigo-600 hover:bg-indigo-700 text-white">Start Refresh</button>
          </div>
        </form>
      </div>
    </div>

    <div id="progress-modal" class="hidden fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 backdrop-blur-sm p-4">
      <div class="w-full max-w-md bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-6 shadow-2xl animate-page-enter space-y-4">
        <div class="flex items-center justify-between">
          <h3 class="text-lg font-bold text-slate-900 dark:text-white">Syncing LeetCode Profiles</h3>
          <span id="progress-status-pill" class="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-indigo-50 text-indigo-700 border border-indigo-200">Running</span>
        </div>
        <div>
          <div class="flex justify-between text-xs text-slate-500 mb-1.5">
            <span id="progress-label">Starting...</span>
            <span id="progress-pct" class="font-semibold text-slate-800 dark:text-slate-200">0%</span>
          </div>
          <div class="w-full h-2.5 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
            <div id="progress-bar" class="h-full rounded-full bg-gradient-to-r from-indigo-500 to-emerald-500 transition-all duration-300" style="width: 0%"></div>
          </div>
          <div id="progress-current-student" class="mt-2 text-xs text-slate-500 truncate">Preparing queue...</div>
        </div>
        <div class="grid grid-cols-2 gap-3 text-center">
          <div class="p-2.5 rounded-xl bg-emerald-50 border border-emerald-200 dark:bg-emerald-950/30 dark:border-emerald-800">
            <div class="text-[11px] text-emerald-700 dark:text-emerald-400">Updated</div>
            <div id="progress-success" class="text-lg font-bold text-emerald-600 dark:text-emerald-300">0</div>
          </div>
          <div class="p-2.5 rounded-xl bg-rose-50 border border-rose-200 dark:bg-rose-950/30 dark:border-rose-800">
            <div class="text-[11px] text-rose-700 dark:text-rose-400">Failed</div>
            <div id="progress-failed" class="text-lg font-bold text-rose-600 dark:text-rose-300">0</div>
          </div>
        </div>
        <div class="flex justify-end gap-2">
          <button id="progress-cancel-btn" onclick="cancelActiveRefresh()" class="px-4 py-2 rounded-xl text-xs font-semibold border border-rose-200 text-rose-600 hover:bg-rose-50">Cancel Run</button>
          <button id="progress-close-btn" onclick="closeProgressModal()" class="hidden px-4 py-2 rounded-xl text-xs font-semibold bg-indigo-600 text-white">Done</button>
        </div>
      </div>
    </div>
  `;
  document.body.appendChild(wrap);
}

function updateHeaderRefreshUI(isRunning, remainingSec) {
  const btn = document.getElementById("header-refresh-btn");
  const icon = document.getElementById("header-refresh-icon");
  const txt = document.getElementById("header-refresh-text");
  if (!btn) return;

  if (isRunning) {
    btn.disabled = true;
    icon.classList.add("animate-spin");
    txt.textContent = "Refreshing...";
  } else if (remainingSec > 0) {
    btn.disabled = true;
    icon.classList.remove("animate-spin");
    const m = Math.floor(remainingSec / 60);
    const s = String(remainingSec % 60).padStart(2, "0");
    txt.textContent = `Wait ${m}:${s}`;
  } else {
    btn.disabled = false;
    icon.classList.remove("animate-spin");
    txt.textContent = "Refresh now";
  }
}

function startCooldownCountdown(sec) {
  _cooldownSeconds = sec;
  if (_cooldownTimer) clearInterval(_cooldownTimer);
  if (sec <= 0) {
    updateHeaderRefreshUI(false, 0);
    return;
  }
  updateHeaderRefreshUI(false, _cooldownSeconds);
  _cooldownTimer = setInterval(() => {
    _cooldownSeconds -= 1;
    if (_cooldownSeconds <= 0) {
      clearInterval(_cooldownTimer);
      _cooldownTimer = null;
      updateHeaderRefreshUI(false, 0);
    } else {
      updateHeaderRefreshUI(false, _cooldownSeconds);
    }
  }, 1000);
}

function handleHeaderRefreshClick() {
  const savedPin = sessionStorage.getItem(FACULTY_PIN_KEY);
  const adminToken = sessionStorage.getItem("lt_admin_token");
  if (savedPin || adminToken) {
    startRefreshRequest(savedPin);
  } else {
    document.getElementById("pin-error").classList.add("hidden");
    document.getElementById("pin-modal").classList.remove("hidden");
    document.getElementById("faculty-pin-input").focus();
  }
}

function closePinModal() {
  document.getElementById("pin-modal").classList.add("hidden");
}

async function submitFacultyPin(e) {
  e.preventDefault();
  const pin = document.getElementById("faculty-pin-input").value.trim();
  if (!pin) return;
  await startRefreshRequest(pin);
}

async function startRefreshRequest(pin) {
  const adminToken = sessionStorage.getItem("lt_admin_token");
  const headers = { "Content-Type": "application/json" };
  if (adminToken) headers["Authorization"] = `Bearer ${adminToken}`;

  try {
    const res = await fetch("/api/refresh/start", {
      method: "POST",
      headers,
      body: JSON.stringify({ pin: pin || null }),
    });
    const data = await res.json();

    if (res.status === 401) {
      sessionStorage.removeItem(FACULTY_PIN_KEY);
      const errEl = document.getElementById("pin-error");
      errEl.textContent = data.detail || "Invalid PIN";
      errEl.classList.remove("hidden");
      document.getElementById("pin-modal").classList.remove("hidden");
      return;
    }

    if (res.status === 429) {
      closePinModal();
      startCooldownCountdown(Number(res.headers.get("Retry-After") || 60));
      showToast(data.detail || "Cooldown active.", "warning");
      return;
    }

    if (!res.ok) {
      closePinModal();
      showToast(data.detail || "Could not start refresh.", "error");
      return;
    }

    if (pin) sessionStorage.setItem(FACULTY_PIN_KEY, pin);
    closePinModal();
    openProgressModal(data.run_id);
  } catch (err) {
    showToast(`Refresh failed: ${err.message}`, "error");
  }
}

function openProgressModal(runId) {
  _activeRunId = runId;
  document.getElementById("progress-modal").classList.remove("hidden");
  document.getElementById("progress-cancel-btn").classList.remove("hidden");
  document.getElementById("progress-close-btn").classList.add("hidden");
  document.getElementById("progress-status-pill").textContent = "Running";
  updateHeaderRefreshUI(true, 0);

  if (_progressTimer) clearInterval(_progressTimer);
  pollRunProgress();
  _progressTimer = setInterval(pollRunProgress, 1000);
}

function closeProgressModal() {
  document.getElementById("progress-modal").classList.add("hidden");
  if (_progressTimer) {
    clearInterval(_progressTimer);
    _progressTimer = null;
  }
}

async function pollRunProgress() {
  if (!_activeRunId) return;
  try {
    const p = await apiGet(`/api/refresh/progress?run_id=${_activeRunId}`);
    const total = Math.max(1, p.total || 0);
    const pct = p.total === 0 ? 100 : Math.min(100, Math.round((p.done / total) * 100));

    document.getElementById("progress-label").textContent = `Updating ${p.done} / ${p.total}...`;
    document.getElementById("progress-pct").textContent = `${pct}%`;
    document.getElementById("progress-bar").style.width = `${pct}%`;
    document.getElementById("progress-success").textContent = p.success;
    document.getElementById("progress-failed").textContent = p.failed;
    document.getElementById("progress-current-student").textContent = p.current_student
      ? `Fetching: ${p.current_student}`
      : p.status === "running"
        ? "Finishing..."
        : `${p.success} updated, ${p.failed} failed`;

    if (p.status !== "running") {
      clearInterval(_progressTimer);
      _progressTimer = null;
      document.getElementById("progress-status-pill").textContent = p.status;
      document.getElementById("progress-cancel-btn").classList.add("hidden");
      document.getElementById("progress-close-btn").classList.remove("hidden");
      showToast(`Refresh ${p.status}: ${p.success} updated, ${p.failed} failed`, "success");
      window.dispatchEvent(new CustomEvent("dataupdated"));
      await pollStatusOnce();
    }
  } catch (err) {
    clearInterval(_progressTimer);
    _progressTimer = null;
    showToast(err.message, "error");
  }
}

async function cancelActiveRefresh() {
  if (!_activeRunId) return;
  const pin = sessionStorage.getItem(FACULTY_PIN_KEY);
  const adminToken = sessionStorage.getItem("lt_admin_token");
  const headers = { "Content-Type": "application/json" };
  if (adminToken) headers["Authorization"] = `Bearer ${adminToken}`;

  await fetch(`/api/refresh/cancel?run_id=${_activeRunId}`, {
    method: "POST",
    headers,
    body: JSON.stringify({ pin: pin || null }),
  });
  showToast("Cancelling refresh...", "warning");
}

async function pollStatusOnce() {
  try {
    const st = await apiGet("/api/status");
    if (st.fetch_in_progress) {
      updateHeaderRefreshUI(true, 0);
    } else if (st.cooldown_remaining_seconds > 0) {
      startCooldownCountdown(st.cooldown_remaining_seconds);
    } else {
      updateHeaderRefreshUI(false, 0);
    }

    const footerLU = document.getElementById("footer-last-updated");
    if (footerLU && st.last_updated) {
      footerLU.textContent = formatISTDateTime(st.last_updated);
    }

    const changed =
      (_knownLastRunId !== null && st.last_run_id !== _knownLastRunId) ||
      (_knownLastFinishedAt !== null && st.last_finished_at !== _knownLastFinishedAt);

    _knownLastRunId = st.last_run_id;
    _knownLastFinishedAt = st.last_finished_at;

    if (changed) {
      window.dispatchEvent(new CustomEvent("dataupdated"));
      showToast("Data updated", "success");
    }
  } catch (_) {}
}
