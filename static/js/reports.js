/**
 * Monthly Reports page: list generated months newest-first, open web view with
 * 1st / 2nd / 3rd year tabs, and provide PDF & Excel downloads.
 */

let currentReport = null;
let currentYearKey = "1";

async function loadReportsList() {
  const container = document.getElementById("reports-list");
  try {
    const data = await apiGet("/api/reports");
    const reports = data.reports || [];
    if (reports.length === 0) {
      container.innerHTML = `
        <div class="col-span-full bg-white dark:bg-slate-900 rounded-2xl border border-slate-200/80 dark:border-slate-800 p-8 text-center soft-card">
          <div class="text-sm font-bold text-slate-700 dark:text-slate-200">No monthly reports generated yet</div>
          <p class="text-xs text-slate-500 mt-1">Completed months are automatically generated on the 1st of the next month, or an admin can generate one anytime from the Admin console.</p>
        </div>`;
      return;
    }

    container.innerHTML = reports
      .map((r, idx) => {
        const badge =
          r.status === "partial"
            ? `<span class="px-2 py-0.5 rounded-full text-[10px] font-bold bg-amber-100 text-amber-800 border border-amber-200">Partial (Estimated)</span>`
            : `<span class="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-100 text-emerald-700 border border-emerald-200">Complete</span>`;
        return `
          <button onclick="openReport('${escapeHtml(r.month)}')" class="text-left bg-white dark:bg-slate-900 rounded-2xl border border-slate-200/80 dark:border-slate-800 p-5 soft-card card-lift stagger-item hover:border-indigo-300 transition" style="--i:${idx}">
            <div class="flex items-center justify-between gap-2">
              <span class="text-base font-extrabold text-slate-900 dark:text-white">${escapeHtml(r.month_label)}</span>
              ${badge}
            </div>
            <div class="mt-2 text-xs text-slate-500">Generated ${escapeHtml(formatISTDateTime(r.generated_at))}</div>
            <div class="mt-3 text-xs font-bold text-indigo-600 dark:text-indigo-400">Open Report &rarr;</div>
          </button>`;
      })
      .join("");

    // Auto-open newest report
    openReport(reports[0].month);
  } catch (err) {
    const el = document.getElementById("error-banner");
    el.textContent = `Failed to load monthly reports: ${err.message}`;
    el.classList.remove("hidden");
  }
}

async function openReport(monthStr) {
  try {
    const data = await apiGet(`/api/reports/${encodeURIComponent(monthStr)}`);
    currentReport = data.report;
    document.getElementById("report-viewer").classList.remove("hidden");
    document.getElementById("report-viewer-title").textContent = `${currentReport.month_label} — Report`;
    document.getElementById("report-estimated-note").classList.toggle("hidden", !currentReport.has_estimated);

    const actions = document.getElementById("report-download-actions");
    actions.classList.remove("hidden");
    document.getElementById("btn-download-pdf").href = `/api/reports/${encodeURIComponent(monthStr)}/pdf`;
    document.getElementById("btn-download-xlsx").href = `/api/reports/${encodeURIComponent(monthStr)}/xlsx`;

    selectReportYear(currentYearKey);
  } catch (err) {
    showToast(err.message, "error");
  }
}

function selectReportYear(yearKey) {
  currentYearKey = yearKey;
  document.querySelectorAll(".ryear-tab").forEach((btn) => {
    const active = btn.dataset.ryear === yearKey;
    btn.className = `ryear-tab px-4 py-1.5 rounded-xl text-xs font-bold transition ${
      active ? "bg-indigo-600 text-white shadow-sm" : "text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
    }`;
  });
  renderReportYearContent();
}

function renderReportYearContent() {
  if (!currentReport) return;
  const ydata = currentReport.years[currentYearKey];
  const container = document.getElementById("report-year-content");
  if (!ydata) {
    container.innerHTML = `<div class="p-6 text-center text-slate-400">No data for this year.</div>`;
    return;
  }

  const sm = ydata.summary;
  const summaryHtml = `
    <div class="grid grid-cols-2 sm:grid-cols-5 gap-3">
      <div class="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200/80 dark:border-slate-800 p-4 soft-card">
        <div class="text-xs text-slate-500">Students</div>
        <div class="mt-1 text-2xl font-extrabold">${sm.students}</div>
      </div>
      <div class="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200/80 dark:border-slate-800 p-4 soft-card">
        <div class="text-xs text-slate-500">Problems Solved</div>
        <div class="mt-1 text-2xl font-extrabold text-emerald-600">+${sm.problems_solved}</div>
      </div>
      <div class="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200/80 dark:border-slate-800 p-4 soft-card">
        <div class="text-xs text-slate-500">Submissions</div>
        <div class="mt-1 text-2xl font-extrabold text-indigo-600">${sm.submissions}</div>
      </div>
      <div class="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200/80 dark:border-slate-800 p-4 soft-card">
        <div class="text-xs text-slate-500">Active Students</div>
        <div class="mt-1 text-2xl font-extrabold text-amber-600">${sm.active_students}</div>
      </div>
      <div class="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200/80 dark:border-slate-800 p-4 soft-card">
        <div class="text-xs text-slate-500">Needs Attention</div>
        <div class="mt-1 text-2xl font-extrabold text-rose-600">${sm.needs_attention_count}</div>
      </div>
    </div>`;

  const monthlyTopRows = (ydata.monthly_top_10 || [])
    .map(
      (r) => `
      <tr class="${r.rank <= 3 ? "bg-amber-50/40 dark:bg-amber-950/10" : ""}">
        <td class="py-2.5 px-4 font-bold">#${r.rank}</td>
        <td class="py-2.5 px-4 font-semibold">${escapeHtml(r.name)}</td>
        <td class="py-2.5 px-4 text-xs text-slate-500">${escapeHtml(r.register_number)}</td>
        <td class="py-2.5 px-4 text-xs">Sec ${escapeHtml(r.section)}</td>
        <td class="py-2.5 px-4 text-right font-extrabold text-emerald-600">+${r.solved}</td>
        <td class="py-2.5 px-4 text-right text-xs text-slate-500">${r.easy}E / ${r.medium}M / ${r.hard}H</td>
        <td class="py-2.5 px-4 text-right text-xs text-slate-500">${r.submissions}</td>
      </tr>`
    )
    .join("");

  const consistentRows = (ydata.most_consistent || [])
    .map(
      (r) => `
      <tr>
        <td class="py-2.5 px-4 font-semibold">${escapeHtml(r.name)}</td>
        <td class="py-2.5 px-4 text-xs text-slate-500">${escapeHtml(r.register_number)}</td>
        <td class="py-2.5 px-4 text-xs">Sec ${escapeHtml(r.section)}</td>
        <td class="py-2.5 px-4 text-right font-extrabold text-indigo-600">${r.appearances}x</td>
        <td class="py-2.5 px-4 text-right text-xs">#${r.best_rank}</td>
        <td class="py-2.5 px-4 text-right text-xs font-bold text-emerald-600">+${r.total_solved_in_top10}</td>
      </tr>`
    )
    .join("");

  const weeklyTablesHtml = (ydata.weekly_tables || [])
    .map((wt) => {
      const rows = (wt.entries || [])
        .map(
          (e) => `
          <tr class="${e.is_weekly_topper ? "bg-amber-50/50 dark:bg-amber-950/15" : ""}">
            <td class="py-2 px-4 font-bold">${e.is_weekly_topper ? `&#11088; #${e.rank}` : `#${e.rank}`}</td>
            <td class="py-2 px-4 font-semibold">${escapeHtml(e.name)}</td>
            <td class="py-2 px-4 text-xs text-slate-500">${escapeHtml(e.register_number)}</td>
            <td class="py-2 px-4 text-xs">Sec ${escapeHtml(e.section)}</td>
            <td class="py-2 px-4 text-right font-extrabold text-emerald-600">+${e.solved_this_week}</td>
            <td class="py-2 px-4 text-right text-xs text-slate-500">${e.submissions}</td>
          </tr>`
        )
        .join("");
      return `
        <div class="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200/80 dark:border-slate-800 soft-card overflow-hidden">
          <div class="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
            <h4 class="font-extrabold text-sm">${escapeHtml(wt.label)}</h4>
            <span class="text-[11px] font-semibold text-amber-700 bg-amber-50 px-2.5 py-0.5 rounded-full border border-amber-200">Top 3 = Weekly Toppers</span>
          </div>
          <div class="overflow-x-auto">
            <table class="w-full text-left text-sm">
              <thead>
                <tr class="text-[11px] uppercase text-slate-500 bg-slate-50 dark:bg-slate-800/40">
                  <th class="py-2 px-4">Rank</th><th class="py-2 px-4">Name</th><th class="py-2 px-4">Reg No</th><th class="py-2 px-4">Sec</th><th class="py-2 px-4 text-right">Solved</th><th class="py-2 px-4 text-right">Subs</th>
                </tr>
              </thead>
              <tbody class="divide-y divide-slate-100 dark:divide-slate-800">${rows || `<tr><td colspan="6" class="py-6 text-center text-slate-400">No entries</td></tr>`}</tbody>
            </table>
          </div>
        </div>`;
    })
    .join("");

  container.innerHTML = `
    ${summaryHtml}
    <div class="grid grid-cols-1 lg:grid-cols-2 gap-6">
      <div class="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200/80 dark:border-slate-800 soft-card overflow-hidden">
        <div class="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 font-extrabold text-sm">Monthly Top 10</div>
        <div class="overflow-x-auto">
          <table class="w-full text-left text-sm">
            <thead>
              <tr class="text-[11px] uppercase text-slate-500 bg-slate-50 dark:bg-slate-800/40">
                <th class="py-2 px-4">#</th><th class="py-2 px-4">Name</th><th class="py-2 px-4">Reg No</th><th class="py-2 px-4">Sec</th><th class="py-2 px-4 text-right">Solved</th><th class="py-2 px-4 text-right">E/M/H</th><th class="py-2 px-4 text-right">Subs</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-100 dark:divide-slate-800">${monthlyTopRows || `<tr><td colspan="7" class="py-6 text-center text-slate-400">No solves this month</td></tr>`}</tbody>
          </table>
        </div>
      </div>

      <div class="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200/80 dark:border-slate-800 soft-card overflow-hidden">
        <div class="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 font-extrabold text-sm">Most Consistent (Weekly Top 10 Appearances)</div>
        <div class="overflow-x-auto">
          <table class="w-full text-left text-sm">
            <thead>
              <tr class="text-[11px] uppercase text-slate-500 bg-slate-50 dark:bg-slate-800/40">
                <th class="py-2 px-4">Name</th><th class="py-2 px-4">Reg No</th><th class="py-2 px-4">Sec</th><th class="py-2 px-4 text-right">Weeks</th><th class="py-2 px-4 text-right">Best</th><th class="py-2 px-4 text-right">Solved</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-100 dark:divide-slate-800">${consistentRows || `<tr><td colspan="6" class="py-6 text-center text-slate-400">No data</td></tr>`}</tbody>
          </table>
        </div>
      </div>
    </div>

    <div class="space-y-4">
      <h3 class="text-base font-extrabold text-slate-900 dark:text-white">Week-by-Week Top 10</h3>
      ${weeklyTablesHtml}
    </div>
  `;
}

document.addEventListener("DOMContentLoaded", async () => {
  renderNavbar("reports");
  renderFooter(null);
  loadReportsList();
  try {
    const st = await apiGet("/api/status");
    renderFooter(st.last_updated);
  } catch (_) {}
});
