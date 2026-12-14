/**
 * Year-wise Top 10 Performers page (/year/2 or /year/3):
 * Week selector, stat strip, section filter chips (All | A | B | C), and Top 10 table/cards.
 */

let selectedYear = 2;
let selectedSection = "all";
let weekOffsetDays = 0;

function detectYearFromUrl() {
  const match = window.location.pathname.match(/\/year\/(\d+)/);
  if (match) return Number(match[1]);
  const params = new URLSearchParams(window.location.search);
  return Number(params.get("year") || 2);
}

function getOrdinalYear(y) {
  if (y === 1) return "1st Year";
  if (y === 2) return "2nd Year";
  if (y === 3) return "3rd Year";
  return `Year ${y}`;
}

function getWeekMondayDate(offsetDays) {
  const now = new Date();
  const istStr = now.toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  const base = new Date(`${istStr}T00:00:00`);
  const day = base.getDay();
  const diffToMon = (day + 6) % 7;
  base.setDate(base.getDate() - diffToMon + offsetDays);
  return base;
}

function formatWeekRangeLabel(startIso, endIso) {
  const s = new Date(`${startIso}T00:00:00`);
  const e = new Date(`${endIso}T00:00:00`);
  const sFmt = s.toLocaleDateString("en-US", { month: "short", day: "numeric" });
  const eFmt = e.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
  return `${sFmt} - ${eFmt}`;
}

function renderSectionChips() {
  const sections = selectedYear === 1
    ? [
        { val: "all", label: "All" },
        { val: "A", label: "A" },
        { val: "B", label: "B" },
        { val: "C", label: "C" },
        { val: "D", label: "D" },
        { val: "E", label: "E" },
        { val: "F", label: "F" },
      ]
    : [
        { val: "all", label: "All" },
        { val: "A", label: "A" },
        { val: "B", label: "B" },
        { val: "C", label: "C" },
      ];
  document.getElementById("section-chips").innerHTML = sections
    .map((s) => {
      const active = selectedSection === s.val;
      const cls = active
        ? "bg-indigo-600 text-white shadow-sm"
        : "text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800";
      return `<button onclick="setSection('${s.val}')" class="px-3.5 py-1.5 rounded-xl text-xs font-bold transition ${cls}">${s.label}</button>`;
    })
    .join("");
}

function setSection(sec) {
  selectedSection = sec;
  renderSectionChips();
  loadYearLeaderboard();
}

function shiftWeek(delta) {
  const next = weekOffsetDays + delta;
  if (next > 0) return;
  weekOffsetDays = next;
  loadYearLeaderboard();
}

function resetToCurrentWeek() {
  weekOffsetDays = 0;
  loadYearLeaderboard();
}

function renderYearStatStrip(overview) {
  const items = [
    { label: `Students in ${getOrdinalYear(selectedYear)}`, val: overview.total_students, prefix: "", cls: "text-slate-900 dark:text-white" },
    { label: "Total Solved This Week", val: overview.total_solved_this_week, prefix: "+", cls: "text-emerald-600 dark:text-emerald-400" },
    { label: "Submissions This Week", val: overview.total_submissions_this_week, prefix: "", cls: "text-indigo-600 dark:text-indigo-400" },
    { label: "Active Students", val: overview.active_students_this_week, prefix: "", cls: "text-amber-600 dark:text-amber-400" },
  ];
  const container = document.getElementById("year-stat-strip");
  container.innerHTML = items
    .map(
      (c, i) => `
      <div class="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200/80 dark:border-slate-800 p-4 soft-card card-lift stagger-item" style="--i:${i}">
        <div class="text-xs font-semibold text-slate-500 dark:text-slate-400">${escapeHtml(c.label)}</div>
        <div id="ystat-${i}" class="mt-1.5 text-2xl font-extrabold ${c.cls}">0</div>
      </div>`
    )
    .join("");
  items.forEach((c, i) => animateCountUp(document.getElementById(`ystat-${i}`), c.val, c.prefix));
}

function renderRankBadge(rank) {
  if (rank === 1) {
    return `<span class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-amber-100 text-amber-800 border border-amber-300 font-extrabold text-xs shadow-sm"><span class="crown-bob">&#128081;</span> 1</span>`;
  }
  if (rank === 2) {
    return `<span class="inline-flex items-center justify-center w-7 h-7 rounded-full bg-slate-200 text-slate-800 border border-slate-300 font-extrabold text-xs">2</span>`;
  }
  if (rank === 3) {
    return `<span class="inline-flex items-center justify-center w-7 h-7 rounded-full bg-orange-100 text-orange-800 border border-orange-300 font-extrabold text-xs">3</span>`;
  }
  return `<span class="inline-flex items-center justify-center w-7 h-7 text-slate-500 font-bold text-xs">${rank}</span>`;
}

function renderLeaderboardRows(data) {
  const labelEl = document.getElementById("week-selector-label");
  const statusPill = data.is_frozen
    ? `<span class="ml-2 inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-bold bg-indigo-100 text-indigo-700 border border-indigo-200 dark:bg-indigo-950/60 dark:text-indigo-300 dark:border-indigo-800">Final</span>`
    : `<span class="ml-2 inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-100 text-emerald-700 border border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800"><span class="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse"></span>Live</span>`;
  labelEl.innerHTML = `${escapeHtml(formatWeekRangeLabel(data.week_start, data.week_end))}${statusPill}`;
  document.getElementById("next-week-btn").disabled = weekOffsetDays >= 0;

  const estBadge = document.getElementById("estimated-badge");
  if (estBadge) {
    estBadge.classList.toggle("hidden", !data.has_estimated);
  }

  const tbody = document.getElementById("year-leaderboard-tbody");
  const mobile = document.getElementById("year-leaderboard-mobile");
  const entries = data.entries || [];

  if (entries.length === 0) {
    const emptyMsg = "No problems solved yet this week";
    tbody.innerHTML = `<tr><td colspan="6" class="py-12 text-center text-slate-400">${escapeHtml(emptyMsg)}</td></tr>`;
    mobile.innerHTML = `<div class="py-10 text-center text-sm text-slate-400">${escapeHtml(emptyMsg)}</div>`;
    return;
  }

  tbody.innerHTML = entries
    .map((r, idx) => {
      const top3Cls = r.rank <= 3
        ? "bg-gradient-to-r from-amber-50/50 via-white to-white dark:from-amber-950/15 dark:via-slate-900 dark:to-slate-900"
        : "hover:bg-slate-50/90 dark:hover:bg-slate-800/50";
      return `
      <tr class="${top3Cls} transition-colors cursor-pointer" onclick="window.location='/students?student=${r.id}'">
        <td class="py-3.5 px-5">${renderRankBadge(r.rank)}</td>
        <td class="py-3.5 px-4">
          <div class="flex items-center gap-3">
            ${renderAvatar(r.name, "w-9 h-9 text-xs")}
            <div>
              <div class="font-bold text-slate-900 dark:text-white">${escapeHtml(r.name)}</div>
              <div class="text-xs text-slate-500 dark:text-slate-400">${escapeHtml(r.register_number)}</div>
            </div>
          </div>
        </td>
        <td class="py-3.5 px-4">
          <span class="px-2.5 py-0.5 rounded-lg text-xs font-bold bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300 border border-indigo-100 dark:border-indigo-800">
            Sec ${escapeHtml(r.section)}
          </span>
        </td>
        <td class="py-3.5 px-4 text-right">
          <span id="ns-${r.id}" class="text-lg font-extrabold text-emerald-600 dark:text-emerald-400">+${r.newly_solved}</span>${renderLagHint(r.newly_solved, r.submissions)}
        </td>
        <td class="py-3.5 px-4 text-right text-xs font-medium text-slate-400">${r.submissions}</td>
        <td class="py-3.5 px-5 text-right whitespace-nowrap">
          <span class="px-2 py-0.5 rounded-md bg-emerald-50 text-emerald-700 border border-emerald-200 dark:bg-emerald-950/50 dark:text-emerald-300 dark:border-emerald-800 text-xs font-bold">${r.easy_solved} E</span>
          <span class="px-2 py-0.5 rounded-md bg-amber-50 text-amber-700 border border-amber-200 dark:bg-amber-950/50 dark:text-amber-300 dark:border-amber-800 text-xs font-bold ml-1">${r.medium_solved} M</span>
          <span class="px-2 py-0.5 rounded-md bg-rose-50 text-rose-700 border border-rose-200 dark:bg-rose-950/50 dark:text-rose-300 dark:border-rose-800 text-xs font-bold ml-1">${r.hard_solved} H</span>
        </td>
      </tr>`;
    })
    .join("");

  entries.forEach((r) => animateCountUp(document.getElementById(`ns-${r.id}`), r.newly_solved, "+"));

  mobile.innerHTML = entries
    .map(
      (r, idx) => `
      <div onclick="window.location='/students?student=${r.id}'" class="p-4 rounded-2xl border border-slate-200/80 dark:border-slate-800 bg-white dark:bg-slate-900 space-y-2.5 cursor-pointer stagger-item" style="--i:${idx}">
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-2.5 min-w-0">
            ${renderRankBadge(r.rank)}
            ${renderAvatar(r.name, "w-9 h-9 text-xs")}
            <div class="min-w-0">
              <div class="font-bold text-sm truncate">${escapeHtml(r.name)}</div>
              <div class="text-xs text-slate-500">${escapeHtml(r.register_number)} &middot; Sec ${escapeHtml(r.section)}</div>
            </div>
          </div>
          <div class="text-right shrink-0">
            <div class="font-extrabold text-emerald-600">+${r.newly_solved}${renderLagHint(r.newly_solved, r.submissions)}</div>
            <div class="text-[11px] text-slate-500">${r.submissions} subs</div>
          </div>
        </div>
        <div class="flex gap-1.5 text-xs">
          <span class="px-2 py-0.5 rounded-md bg-emerald-50 text-emerald-700 font-bold">${r.easy_solved} E</span>
          <span class="px-2 py-0.5 rounded-md bg-amber-50 text-amber-700 font-bold">${r.medium_solved} M</span>
          <span class="px-2 py-0.5 rounded-md bg-rose-50 text-rose-700 font-bold">${r.hard_solved} H</span>
        </div>
      </div>`
    )
    .join("");
}

function getWeekParam() {
  if (weekOffsetDays === -7) return "last";
  if (weekOffsetDays < 0) return getWeekMondayDate(weekOffsetDays).toISOString().slice(0, 10);
  return "current";
}

async function loadYearLeaderboard() {
  const weekParam = getWeekParam();
  const [overview, data] = await Promise.all([
    apiGet(`/api/overview?year=${selectedYear}&week=${encodeURIComponent(weekParam)}`),
    apiGet(`/api/leaderboard/weekly?year=${selectedYear}&section=${encodeURIComponent(selectedSection)}&week=${encodeURIComponent(weekParam)}&limit=10`),
  ]);
  renderYearStatStrip(overview);
  renderLeaderboardRows(data);
  renderFooter(overview.last_updated);
}

async function loadYearPage() {
  try {
    await loadYearLeaderboard();
  } catch (err) {
    const el = document.getElementById("error-banner");
    el.textContent = `Failed to load ${getOrdinalYear(selectedYear)} data: ${err.message}`;
    el.classList.remove("hidden");
  }
}

document.addEventListener("DOMContentLoaded", () => {
  selectedYear = detectYearFromUrl();
  const title = `${getOrdinalYear(selectedYear)} - Top 10 Performers of the Week`;
  document.title = `${title} — LeetCode Tracker`;
  document.getElementById("year-page-title").textContent = title;

  const navKey = selectedYear === 1 ? "year1" : selectedYear === 2 ? "year2" : "year3";
  renderNavbar(navKey);
  renderFooter(null);
  renderSectionChips();
  loadYearPage();
});

window.addEventListener("dataupdated", loadYearPage);
