/**
 * Students directory: year/section chips, stacked E/M/H CSS bar, mobile cards,
 * CSV export, and numbers-only slide-over drawer (no charts).
 */

const state = {
  search: "",
  year: "",
  section: "",
  sort: "total_solved",
  order: "desc",
  page: 1,
  totalPages: 1,
};

let debounceTimer = null;
let lastLoadedItems = [];
let activeDrawerStudentId = null;

function isRowStale(isoString) {
  if (!isoString) return false;
  const dt = new Date(isoString);
  return Date.now() - dt.getTime() > 24 * 3600 * 1000;
}

function renderFilterChips() {
  const years = [
    { val: "", label: "All" },
    { val: "1", label: "1st Year" },
    { val: "2", label: "2nd Year" },
    { val: "3", label: "3rd Year" },
  ];
  document.getElementById("year-chips").innerHTML = years
    .map((y) => {
      const active = state.year === y.val;
      const cls = active
        ? "bg-indigo-600 text-white border-indigo-600 shadow-sm"
        : "bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 border-transparent hover:border-slate-300";
      return `<button onclick="setYearFilter('${y.val}')" class="px-3 py-1 rounded-xl border font-semibold transition ${cls}">${y.label}</button>`;
    })
    .join("");

  const sections = [
    { val: "", label: "All" },
    { val: "A", label: "A" },
    { val: "B", label: "B" },
    { val: "C", label: "C" },
    { val: "D", label: "D" },
    { val: "E", label: "E" },
    { val: "F", label: "F" },
  ];
  document.getElementById("section-chips").innerHTML = sections
    .map((s) => {
      const active = state.section === s.val;
      const cls = active
        ? "bg-amber-500 text-white border-amber-500 shadow-sm"
        : "bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 border-transparent hover:border-slate-300";
      return `<button onclick="setSectionFilter('${s.val}')" class="px-3 py-1 rounded-xl border font-semibold transition ${cls}">${s.label}</button>`;
    })
    .join("");
}

function setYearFilter(val) {
  state.year = val;
  state.page = 1;
  renderFilterChips();
  loadStudents();
}

function setSectionFilter(val) {
  state.section = val;
  state.page = 1;
  renderFilterChips();
  loadStudents();
}

function changePage(delta) {
  const next = state.page + delta;
  if (next >= 1 && next <= state.totalPages) {
    state.page = next;
    loadStudents();
  }
}

function renderStackedBar(s) {
  const total = Math.max(1, s.total_solved);
  const ePct = (s.easy_solved / total) * 100;
  const mPct = (s.medium_solved / total) * 100;
  const hPct = (s.hard_solved / total) * 100;
  return `
    <div class="w-28">
      <div class="flex items-baseline justify-between">
        <span class="font-bold text-slate-900 dark:text-white">${s.total_solved}</span>
        <span class="text-[10px] text-slate-500">${s.easy_solved}/${s.medium_solved}/${s.hard_solved}</span>
      </div>
      <div class="mt-1 h-1.5 w-full rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden flex">
        <div class="bg-emerald-500 h-full" style="width:${ePct}%"></div>
        <div class="bg-amber-500 h-full" style="width:${mPct}%"></div>
        <div class="bg-rose-500 h-full" style="width:${hPct}%"></div>
      </div>
    </div>
  `;
}

async function loadStudents() {
  const params = new URLSearchParams({
    sort: state.sort,
    order: state.order,
    page: String(state.page),
    page_size: "20",
  });
  if (state.search) params.set("search", state.search);
  if (state.year) params.set("year", state.year);
  if (state.section) params.set("section", state.section);

  const tbody = document.getElementById("students-tbody");
  const mobileEl = document.getElementById("students-mobile-cards");
  const errEl = document.getElementById("error-banner");
  errEl.classList.add("hidden");

  try {
    const data = await apiGet(`/api/students?${params.toString()}`);
    lastLoadedItems = data.items || [];
    state.totalPages = data.total_pages;

    document.getElementById("total-count-badge").textContent = `${data.total} student${data.total === 1 ? "" : "s"}`;
    document.getElementById("pagination-info").textContent = `Page ${data.page} of ${data.total_pages}`;
    document.getElementById("prev-btn").disabled = data.page <= 1;
    document.getElementById("next-btn").disabled = data.page >= data.total_pages;

    if (lastLoadedItems.length === 0) {
      tbody.innerHTML = `<tr><td colspan="7" class="py-12 text-center text-slate-400">No students match your filters.</td></tr>`;
      mobileEl.innerHTML = `<div class="p-8 text-center text-sm text-slate-400 bg-white dark:bg-slate-900 rounded-2xl border border-slate-200">No students match your filters.</div>`;
      return;
    }

    tbody.innerHTML = lastLoadedItems
      .map((s) => {
        const stale = isRowStale(s.last_fetched_at);
        return `
        <tr class="hover:bg-slate-50/90 dark:hover:bg-slate-800/50 transition-colors cursor-pointer" onclick="openStudentDrawer(${s.id})">
          <td class="py-3 px-4">
            <div class="flex items-center gap-3">
              ${renderAvatar(s.name, "w-9 h-9 text-xs")}
              <div>
                <div class="font-bold text-slate-900 dark:text-white">${escapeHtml(s.name)}</div>
                <div class="text-xs text-slate-500 dark:text-slate-400">${escapeHtml(s.register_number)}</div>
              </div>
            </div>
          </td>
          <td class="py-3 px-4 whitespace-nowrap">
            <span class="px-2 py-0.5 rounded-lg text-xs font-bold bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300">Y${s.year}</span>
            <span class="px-2 py-0.5 rounded-lg text-xs font-bold bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300 ml-1">${escapeHtml(s.section)}</span>
          </td>
          <td class="py-3 px-4" onclick="event.stopPropagation()">
            <a href="https://leetcode.com/u/${encodeURIComponent(s.leetcode_username)}/" target="_blank" rel="noopener noreferrer" class="text-xs font-mono text-indigo-600 dark:text-indigo-400 hover:underline">
              @${escapeHtml(s.leetcode_username)}
            </a>
          </td>
          <td class="py-3 px-4">${renderStackedBar(s)}</td>
          <td class="py-3 px-4 text-right font-bold text-emerald-600 dark:text-emerald-400">
            +${s.newly_solved_this_week}${renderLagHint(s.newly_solved_this_week, s.submissions_this_week)}
            <div class="text-[10px] font-normal text-slate-500">${s.submissions_this_week} subs</div>
          </td>
          <td class="py-3 px-4 text-right font-semibold text-amber-600 dark:text-amber-400">&#128293; ${s.streak}d</td>
          <td class="py-3 px-4 text-center">${renderStatusBadge(s.fetch_status, stale)}</td>
        </tr>`;
      })
      .join("");

    mobileEl.innerHTML = lastLoadedItems
      .map((s) => {
        const stale = isRowStale(s.last_fetched_at);
        return `
        <div onclick="openStudentDrawer(${s.id})" class="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200/80 dark:border-slate-800 p-4 soft-card space-y-3 cursor-pointer">
          <div class="flex items-center justify-between">
            <div class="flex items-center gap-3 min-w-0">
              ${renderAvatar(s.name, "w-10 h-10 text-xs")}
              <div class="min-w-0">
                <div class="font-bold truncate">${escapeHtml(s.name)}</div>
                <div class="text-xs text-slate-500">${escapeHtml(s.register_number)} &middot; Y${s.year}-${escapeHtml(s.section)}</div>
              </div>
            </div>
            ${renderStatusBadge(s.fetch_status, stale)}
          </div>
          <div class="flex items-center justify-between pt-2 border-t border-slate-100 dark:border-slate-800 text-xs">
            ${renderStackedBar(s)}
            <div class="text-right">
              <div class="font-bold text-emerald-600">+${s.newly_solved_this_week} wk${renderLagHint(s.newly_solved_this_week, s.submissions_this_week)}</div>
              <div class="text-amber-600">&#128293; ${s.streak}d</div>
            </div>
          </div>
        </div>`;
      })
      .join("");
  } catch (err) {
    errEl.textContent = `Failed to load students: ${err.message}`;
    errEl.classList.remove("hidden");
  }
}

async function exportFilteredCsv() {
  const params = new URLSearchParams({
    sort: state.sort,
    order: state.order,
    page: "1",
    page_size: "250",
  });
  if (state.search) params.set("search", state.search);
  if (state.year) params.set("year", state.year);
  if (state.section) params.set("section", state.section);

  try {
    const data = await apiGet(`/api/students?${params.toString()}`);
    const rows = data.items || [];
    const headers = ["name", "register_number", "year", "section", "leetcode_username", "total_solved", "easy", "medium", "hard", "newly_solved_this_week", "submissions_this_week", "streak", "fetch_status"];
    const csvLines = [headers.join(",")];
    for (const r of rows) {
      csvLines.push([
        `"${String(r.name).replace(/"/g, '""')}"`,
        r.register_number,
        r.year,
        r.section,
        r.leetcode_username,
        r.total_solved,
        r.easy_solved,
        r.medium_solved,
        r.hard_solved,
        r.newly_solved_this_week,
        r.submissions_this_week,
        r.streak,
        r.fetch_status,
      ].join(","));
    }
    const blob = new Blob([csvLines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "leetcode_students_export.csv";
    a.click();
    URL.revokeObjectURL(url);
    showToast(`Exported ${rows.length} student(s) to CSV`, "success");
  } catch (err) {
    showToast(`Export failed: ${err.message}`, "error");
  }
}

/* --- Numbers-Only Slide-over Student Drawer (No Charts) --- */

async function openStudentDrawer(studentId) {
  activeDrawerStudentId = studentId;
  document.getElementById("drawer-backdrop").classList.remove("hidden");
  document.getElementById("student-drawer").classList.remove("translate-x-full");
  document.getElementById("drawer-body").innerHTML = `<div class="h-32 rounded-2xl bg-slate-100 dark:bg-slate-900 animate-pulse"></div>`;

  try {
    const p = await apiGet(`/api/students/${studentId}`);
    renderDrawerContent(p);
  } catch (err) {
    document.getElementById("drawer-body").innerHTML = `<div class="p-4 rounded-xl bg-rose-50 text-rose-600 text-sm">${escapeHtml(err.message)}</div>`;
  }
}

function closeStudentDrawer() {
  document.getElementById("drawer-backdrop").classList.add("hidden");
  document.getElementById("student-drawer").classList.add("translate-x-full");
  activeDrawerStudentId = null;
}

function renderDrawerContent(p) {
  document.getElementById("drawer-avatar").innerHTML = renderAvatar(p.name, "w-10 h-10 text-sm");
  document.getElementById("drawer-name").textContent = p.name;
  document.getElementById("drawer-sub").innerHTML = `${escapeHtml(p.register_number)} &middot; Year ${p.year}-${escapeHtml(p.section)}`;

  const s = p.stats;
  const stale = isRowStale(p.last_fetched_at);
  const total = Math.max(1, s.total_solved);
  const ePct = Math.round((s.easy_solved / total) * 100);
  const mPct = Math.round((s.medium_solved / total) * 100);
  const hPct = Math.max(0, 100 - ePct - mPct);

  document.getElementById("drawer-body").innerHTML = `
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div>${renderStatusBadge(p.fetch_status, stale)}</div>
      <div class="text-xs text-slate-500">Last fetched: <span class="font-semibold text-slate-700 dark:text-slate-300">${escapeHtml(formatISTDateTime(p.last_fetched_at))}</span></div>
    </div>

    ${p.fetch_error_detail ? `<div class="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs">${escapeHtml(p.fetch_error_detail)}</div>` : ""}

    <a
      href="${escapeHtml(p.leetcode_url)}"
      target="_blank"
      rel="noopener noreferrer"
      class="flex items-center justify-between p-4 rounded-2xl bg-indigo-50/70 dark:bg-indigo-950/30 border border-indigo-200 dark:border-indigo-800 hover:bg-indigo-100/70 transition"
    >
      <div>
        <div class="text-xs text-indigo-600 dark:text-indigo-400 font-semibold">LeetCode Profile</div>
        <div class="font-mono font-bold text-sm text-slate-900 dark:text-white">@${escapeHtml(p.leetcode_username)}</div>
      </div>
      <span class="text-xs font-bold text-indigo-600 dark:text-indigo-400">Open &rarr;</span>
    </a>

    <div class="grid grid-cols-2 gap-3">
      <div class="p-4 rounded-2xl bg-slate-50 dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800">
        <div class="text-xs text-slate-500">Total Solved</div>
        <div class="mt-1 text-2xl font-extrabold text-indigo-600 dark:text-indigo-400">${s.total_solved}</div>
      </div>
      <div class="p-4 rounded-2xl bg-slate-50 dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800">
        <div class="text-xs text-slate-500">Solved This Week</div>
        <div class="mt-1 text-2xl font-extrabold text-emerald-600 dark:text-emerald-400">+${s.newly_solved_this_week}${renderLagHint(s.newly_solved_this_week, s.submissions_this_week)}</div>
      </div>
      <div class="p-4 rounded-2xl bg-slate-50 dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800">
        <div class="text-xs text-slate-500">Submissions (Week)</div>
        <div class="mt-1 text-2xl font-extrabold text-slate-900 dark:text-white">${s.submissions_this_week}</div>
      </div>
      <div class="p-4 rounded-2xl bg-slate-50 dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800">
        <div class="text-xs text-slate-500">Streak &amp; Active Days</div>
        <div class="mt-1 text-2xl font-extrabold text-amber-600 dark:text-amber-400">&#128293; ${s.streak}d</div>
        <div class="text-[11px] text-slate-500">${s.total_active_days} active days</div>
      </div>
    </div>

    <!-- CSS-only Difficulty Breakdown -->
    <div class="p-4 rounded-2xl bg-slate-50 dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 space-y-3">
      <div class="flex items-center justify-between text-xs font-bold">
        <span>Difficulty Breakdown</span>
        <span class="text-slate-500">Global Rank: ${s.ranking ? "#" + s.ranking.toLocaleString() : "N/A"}</span>
      </div>
      <div class="h-2.5 w-full rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden flex">
        <div class="bg-emerald-500 h-full" style="width:${ePct}%"></div>
        <div class="bg-amber-500 h-full" style="width:${mPct}%"></div>
        <div class="bg-rose-500 h-full" style="width:${hPct}%"></div>
      </div>
      <div class="grid grid-cols-3 gap-2 text-center text-xs">
        <div class="p-2 rounded-xl bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300 font-bold">Easy: ${s.easy_solved}</div>
        <div class="p-2 rounded-xl bg-amber-50 dark:bg-amber-950/40 text-amber-700 dark:text-amber-300 font-bold">Med: ${s.medium_solved}</div>
        <div class="p-2 rounded-xl bg-rose-50 dark:bg-rose-950/40 text-rose-700 dark:text-rose-300 font-bold">Hard: ${s.hard_solved}</div>
      </div>
    </div>
  `;
}

async function refreshSingleStudentInDrawer() {
  if (!activeDrawerStudentId) return;
  const icon = document.getElementById("drawer-refresh-icon");
  const btn = document.getElementById("drawer-refresh-btn");
  icon.classList.add("animate-spin");
  btn.disabled = true;

  try {
    const res = await fetch(`/api/students/${activeDrawerStudentId}/refresh`, { method: "POST" });
    const data = await res.json();
    if (!res.ok) {
      showToast(data.detail || "Could not refresh student.", "warning");
      return;
    }
    showToast(`Refreshed @${data.username}: ${data.fetch_status}`, "success");
    const updated = await apiGet(`/api/students/${activeDrawerStudentId}`);
    renderDrawerContent(updated);
    loadStudents();
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    icon.classList.remove("animate-spin");
    btn.disabled = false;
  }
}

document.addEventListener("DOMContentLoaded", () => {
  renderNavbar("students");
  renderFooter(null);
  renderFilterChips();

  document.getElementById("search-input").addEventListener("input", (e) => {
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(() => {
      state.search = e.target.value.trim();
      state.page = 1;
      loadStudents();
    }, 250);
  });

  document.getElementById("sort-select").addEventListener("change", (e) => {
    const [sort, order] = e.target.value.split(":");
    state.sort = sort;
    state.order = order || "desc";
    state.page = 1;
    loadStudents();
  });

  loadStudents();

  const urlParams = new URLSearchParams(window.location.search);
  const openId = urlParams.get("student");
  if (openId) openStudentDrawer(Number(openId));
});
