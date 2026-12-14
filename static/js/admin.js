/**
 * Admin console: tabbed UI, drag-and-drop CSV preview with username cleanup,
 * refresh control, error profiles, and live scheduler settings.
 */

const TOKEN_KEY = "lt_admin_token";
let pollTimer = null;
let parsedCsvRows = [];

function getToken() {
  return sessionStorage.getItem(TOKEN_KEY);
}
function setToken(token) {
  sessionStorage.setItem(TOKEN_KEY, token);
}
function clearToken() {
  sessionStorage.removeItem(TOKEN_KEY);
}

async function adminFetch(url, options = {}) {
  const token = getToken();
  const headers = new Headers(options.headers || {});
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const res = await fetch(url, { ...options, headers });
  if (res.status === 401) {
    clearToken();
    showLoginView();
    throw new Error("Session expired. Please sign in again.");
  }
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

function switchTab(tabName) {
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.add("hidden"));
  document.getElementById(`tab-${tabName}`).classList.remove("hidden");

  document.querySelectorAll(".tab-btn").forEach((b) => {
    const active = b.getAttribute("data-tab") === tabName;
    b.className = active
      ? "tab-btn px-4 py-2 rounded-xl text-xs font-semibold bg-indigo-600 text-white shadow-sm transition"
      : "tab-btn px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white transition";
  });
}

function showLoginView() {
  document.getElementById("login-card").classList.remove("hidden");
  document.getElementById("admin-panel").classList.add("hidden");
  document.getElementById("logout-btn").classList.add("hidden");
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

function showAdminView() {
  document.getElementById("login-card").classList.add("hidden");
  document.getElementById("admin-panel").classList.remove("hidden");
  document.getElementById("logout-btn").classList.remove("hidden");
  switchTab("upload");
  loadAdminData();
}

async function handleLogin(e) {
  e.preventDefault();
  const errEl = document.getElementById("login-error");
  errEl.classList.add("hidden");
  const password = document.getElementById("admin-password").value;

  try {
    const res = await fetch("/api/admin/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Login failed");
    setToken(data.token);
    document.getElementById("admin-password").value = "";
    showToast("Signed in to Admin Console", "success");
    showAdminView();
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove("hidden");
  }
}

function logoutAdmin() {
  clearToken();
  showLoginView();
}

async function loadAdminData() {
  try {
    const [statusData, errorsData, settingsData] = await Promise.all([
      adminFetch("/api/admin/status"),
      adminFetch("/api/admin/errors"),
      adminFetch("/api/admin/settings"),
    ]);
    renderStatus(statusData);
    renderErrors(errorsData.items || []);
    document.getElementById("setting-interval").value = settingsData.fetch_interval_minutes;
    document.getElementById("setting-cooldown").value = settingsData.manual_refresh_cooldown_minutes;

    if (statusData.fetch_in_progress && !pollTimer) {
      pollTimer = setInterval(loadAdminData, 3000);
    } else if (!statusData.fetch_in_progress && pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  } catch (err) {
    showToast(err.message, "error");
  }
}

function renderStatus(s) {
  const runningBadge = document.getElementById("fetch-running-badge");
  const refreshBtn = document.getElementById("refresh-btn");
  const clearDemoBtn = document.getElementById("clear-demo-btn");

  runningBadge.classList.toggle("hidden", !s.fetch_in_progress);
  refreshBtn.disabled = s.fetch_in_progress;

  if (s.demo_students > 0) {
    clearDemoBtn.classList.remove("hidden");
    clearDemoBtn.textContent = `Delete Demo Data (${s.demo_students})`;
  } else {
    clearDemoBtn.classList.add("hidden");
  }

  const lr = s.last_run;
  const lastRunHtml = lr
    ? `
      <div><span class="text-slate-400">Last Run (#${lr.id}):</span> <span class="font-semibold">${escapeHtml(lr.status)}</span> (${escapeHtml(lr.trigger)})</div>
      <div><span class="text-slate-400">Finished:</span> ${escapeHtml(formatISTDateTime(lr.finished_at || lr.started_at))}</div>
      <div><span class="text-slate-400">Results:</span> <span class="text-emerald-400 font-semibold">${lr.success_count} ok</span> / <span class="text-rose-400 font-semibold">${lr.failure_count} failed</span></div>
    `
    : `<div class="text-slate-400">No fetch runs recorded yet.</div>`;

  document.getElementById("run-status-details").innerHTML = `
    <div><span class="text-slate-400">Roster:</span> <span class="font-semibold">${s.real_students}</span> real, <span class="font-semibold">${s.demo_students}</span> demo</div>
    <div><span class="text-slate-400">Next Scheduled:</span> ${escapeHtml(formatISTDateTime(s.next_scheduled_run))}</div>
    ${lastRunHtml}
  `;

  const runsEl = document.getElementById("recent-runs-list");
  const runs = s.recent_runs || [];
  runsEl.innerHTML = runs.length
    ? runs
        .map(
          (r) => `
          <div class="flex items-center justify-between p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/70 dark:border-slate-700/70">
            <div>
              <span class="font-bold">#${r.id}</span>
              <span class="ml-1 px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-400">${escapeHtml(r.trigger)}</span>
              <span class="ml-1 text-slate-400">${escapeHtml(formatRelativeTime(r.started_at))}</span>
            </div>
            <div>
              <span class="text-emerald-400 font-semibold">${r.success_count}</span>/<span class="text-rose-400">${r.failure_count}</span>
              <span class="ml-2 text-slate-400">${escapeHtml(r.status)}</span>
            </div>
          </div>`
        )
        .join("")
    : `<div class="text-slate-400">No runs yet.</div>`;
}

function renderErrors(items) {
  document.getElementById("tab-error-count").textContent = String(items.length);
  const tbody = document.getElementById("errors-tbody");
  if (!items.length) {
    tbody.innerHTML = `<tr><td colspan="5" class="py-8 text-center text-slate-400">All active student profiles are healthy!</td></tr>`;
    return;
  }
  tbody.innerHTML = items
    .map(
      (s) => `
      <tr class="hover:bg-slate-50 dark:hover:bg-slate-800/50 cursor-pointer" onclick="window.location='/students?student=${s.id}'">
        <td class="py-3 px-4">
          <div class="font-semibold">${escapeHtml(s.name)}</div>
          <div class="text-xs text-slate-400">${escapeHtml(s.register_number)}</div>
        </td>
        <td class="py-3 px-4">Y${s.year}-${escapeHtml(s.section)}</td>
        <td class="py-3 px-4 font-mono text-xs">${escapeHtml(s.leetcode_username)}</td>
        <td class="py-3 px-4">${renderStatusBadge(s.fetch_status)}</td>
        <td class="py-3 px-4 text-xs text-slate-400">${escapeHtml(s.fetch_error_detail || "—")}</td>
      </tr>`
    )
    .join("");
}

/* --- Drag & Drop CSV Preview + Username Cleanup --- */

function cleanUsernameClient(raw) {
  let val = (raw || "").trim();
  val = val.replace(/^https?:\/\/(www\.)?leetcode\.com\/(u\/)?/i, "");
  val = val.replace(/^[@/\s]+|[/\s]+$/g, "");
  if (val.includes("/")) val = val.split("/")[0];
  return val;
}

function handleDragOver(e) {
  e.preventDefault();
  document.getElementById("drop-zone").classList.add("border-indigo-500", "bg-indigo-500/5");
}

function handleDragLeave(e) {
  e.preventDefault();
  document.getElementById("drop-zone").classList.remove("border-indigo-500", "bg-indigo-500/5");
}

function handleDrop(e) {
  e.preventDefault();
  handleDragLeave(e);
  const file = e.dataTransfer.files[0];
  if (file) handleFileSelected(file);
}

function parseCsvLine(line) {
  const result = [];
  let cur = "";
  let inQuotes = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (ch === '"') {
      inQuotes = !inQuotes;
    } else if (ch === "," && !inQuotes) {
      result.push(cur.trim());
      cur = "";
    } else {
      cur += ch;
    }
  }
  result.push(cur.trim());
  return result;
}

async function handleFileSelected(file) {
  if (!file) return;
  document.getElementById("selected-file-name").textContent = file.name;
  const text = await file.text();
  const lines = text.split(/\r?\n/).filter((l) => l.trim().length > 0);
  if (lines.length < 2) {
    showToast("CSV file is empty or missing rows.", "error");
    return;
  }

  const headers = parseCsvLine(lines[0]).map((h) => h.toLowerCase());
  const req = ["name", "register_number", "year", "section", "leetcode_username"];
  const missing = req.filter((c) => !headers.includes(c));
  if (missing.length > 0) {
    showToast(`Missing CSV columns: ${missing.join(", ")}`, "error");
    return;
  }

  const idx = Object.fromEntries(req.map((k) => [k, headers.indexOf(k)]));
  parsedCsvRows = [];

  for (let i = 1; i < lines.length; i++) {
    const cols = parseCsvLine(lines[i]);
    const name = cols[idx.name] || "";
    const reg = (cols[idx.register_number] || "").toUpperCase();
    const yearStr = cols[idx.year] || "";
    const section = (cols[idx.section] || "").toUpperCase();
    const cleanedUser = cleanUsernameClient(cols[idx.leetcode_username] || "");

    let valid = true;
    let note = "Ready";
    const yearNum = Number(yearStr);
    if (!name || !reg || !section || !cleanedUser) {
      valid = false;
      note = "Missing required field";
    } else if (!Number.isInteger(yearNum) || yearNum < 1 || yearNum > 5) {
      valid = false;
      note = `Invalid year '${yearStr}'`;
    }
    parsedCsvRows.push({ name, reg, year: yearStr, section, username: cleanedUser, valid, note });
  }

  const validCount = parsedCsvRows.filter((r) => r.valid).length;
  const invalidCount = parsedCsvRows.length - validCount;
  document.getElementById("csv-preview-summary").innerHTML = `<span class="text-emerald-400">${validCount} valid</span> &middot; <span class="text-rose-400">${invalidCount} invalid</span>`;
  document.getElementById("upload-confirm-btn").disabled = validCount === 0;

  document.getElementById("csv-preview-tbody").innerHTML = parsedCsvRows
    .map(
      (r) => `
      <tr class="${r.valid ? "" : "bg-rose-500/5"}">
        <td class="py-2 px-3">${r.valid ? '<span class="text-emerald-400 font-bold">&#10003;</span>' : '<span class="text-rose-400 font-bold">&#10007;</span>'}</td>
        <td class="py-2 px-3 font-medium">${escapeHtml(r.name)}</td>
        <td class="py-2 px-3">${escapeHtml(r.reg)}</td>
        <td class="py-2 px-3">Y${escapeHtml(r.year)}-${escapeHtml(r.section)}</td>
        <td class="py-2 px-3 font-mono text-cyan-400">${escapeHtml(r.username)}</td>
        <td class="py-2 px-3 ${r.valid ? "text-slate-400" : "text-rose-400"}">${escapeHtml(r.note)}</td>
      </tr>`
    )
    .join("");

  document.getElementById("csv-preview-wrap").classList.remove("hidden");
}

async function submitCleanedCsv() {
  const validRows = parsedCsvRows.filter((r) => r.valid);
  if (!validRows.length) return;

  const csvLines = ["name,register_number,year,section,leetcode_username"];
  for (const r of validRows) {
    csvLines.push(`"${r.name.replace(/"/g, '""')}",${r.reg},${r.year},${r.section},${r.username}`);
  }
  const blob = new Blob([csvLines.join("\n")], { type: "text/csv" });
  const formData = new FormData();
  formData.append("file", blob, "cleaned_roster.csv");

  const btn = document.getElementById("upload-confirm-btn");
  btn.disabled = true;
  btn.textContent = "Importing...";

  try {
    const res = await adminFetch("/api/admin/students/upload", { method: "POST", body: formData });
    showToast(`Imported ${res.total_processed} student(s): ${res.created} created, ${res.updated} updated`, "success");
    document.getElementById("csv-preview-wrap").classList.add("hidden");
    document.getElementById("selected-file-name").textContent = "No file selected";
    parsedCsvRows = [];
    loadAdminData();
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Import Valid Rows";
  }
}

async function refreezeLastWeek() {
  try {
    const res = await adminFetch("/api/admin/freeze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ force: true }),
    });
    showToast(`Week ${res.week_start}..${res.week_end} re-frozen (${res.results_written || 0} rows).`, "success");
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function generateAdminReport() {
  const month = Number(document.getElementById("report-month-picker").value);
  const year = Number(document.getElementById("report-year-picker").value);
  const btn = document.getElementById("gen-report-btn");
  btn.disabled = true;
  btn.textContent = "Generating...";
  try {
    const res = await adminFetch("/api/admin/reports/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ year, month, force: true }),
    });
    showToast(`Monthly report ${res.month} generated (${res.status}).`, "success");
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Generate / Regenerate Report";
  }
}

async function triggerAdminRefresh() {
  try {
    const res = await adminFetch("/api/admin/refresh", { method: "POST" });
    showToast(res.message || "Refresh started", "success");
    loadAdminData();
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function clearDemoData() {
  try {
    const res = await adminFetch("/api/admin/demo", { method: "DELETE" });
    showToast(`Deleted ${res.deleted_demo_students} demo student(s)`, "success");
    loadAdminData();
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function saveSettings(e) {
  e.preventDefault();
  const fetch_interval_minutes = Number(document.getElementById("setting-interval").value);
  const manual_refresh_cooldown_minutes = Number(document.getElementById("setting-cooldown").value);
  try {
    const res = await adminFetch("/api/admin/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ fetch_interval_minutes, manual_refresh_cooldown_minutes }),
    });
    showToast(res.message || "Settings saved", "success");
    loadAdminData();
  } catch (err) {
    showToast(err.message, "error");
  }
}

document.addEventListener("DOMContentLoaded", () => {
  renderNavbar("admin");
  renderFooter(null);
  if (getToken()) {
    showAdminView();
  } else {
    showLoginView();
  }
});
