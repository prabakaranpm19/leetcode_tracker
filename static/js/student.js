/**
 * Standalone student profile page (numbers only, no charts).
 */

async function initStudentPage() {
  renderNavbar("students");
  renderFooter(null);
  const params = new URLSearchParams(window.location.search);
  const id = params.get("id");
  if (!id) {
    window.location.href = "/students";
    return;
  }

  try {
    const p = await apiGet(`/api/students/${encodeURIComponent(id)}`);
    document.title = `${p.name} — LeetCode Tracker`;
    document.getElementById("profile-header").innerHTML = `
      <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div class="flex items-center gap-4">
          ${renderAvatar(p.name, "w-14 h-14 text-base")}
          <div>
            <div class="flex flex-wrap items-center gap-2">
              <h1 class="text-2xl font-extrabold">${escapeHtml(p.name)}</h1>
              ${renderStatusBadge(p.fetch_status)}
            </div>
            <p class="text-sm text-slate-500 mt-0.5">${escapeHtml(p.register_number)} &middot; Year ${p.year}-${escapeHtml(p.section)}</p>
          </div>
        </div>
        <a href="${escapeHtml(p.leetcode_url)}" target="_blank" rel="noopener noreferrer" class="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-semibold self-start">
          @${escapeHtml(p.leetcode_username)} &rarr;
        </a>
      </div>
    `;

    const s = p.stats;
    const cards = [
      { label: "Total Solved", val: s.total_solved, sub: `${s.easy_solved}E / ${s.medium_solved}M / ${s.hard_solved}H` },
      { label: "This Week", val: `+${s.newly_solved_this_week}`, sub: `${s.submissions_this_week} submissions` },
      { label: "Streak", val: `${s.streak}d`, sub: `${s.total_active_days} active days` },
      { label: "Ranking", val: s.ranking ? `#${s.ranking.toLocaleString()}` : "N/A", sub: "Global" },
      { label: "Accepted Subs", val: s.total_submissions.toLocaleString(), sub: "All-time" },
    ];
    document.getElementById("student-stats").innerHTML = cards
      .map(
        (c) => `
        <div class="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200/80 dark:border-slate-800 p-4 soft-card">
          <div class="text-xs font-semibold text-slate-500">${escapeHtml(c.label)}</div>
          <div class="mt-1.5 text-2xl font-extrabold text-indigo-600 dark:text-indigo-400">${escapeHtml(c.val)}</div>
          <div class="mt-1 text-xs text-slate-500">${escapeHtml(c.sub)}</div>
        </div>`
      )
      .join("");
  } catch (err) {
    const errEl = document.getElementById("error-banner");
    errEl.textContent = `Could not load student profile: ${err.message}`;
    errEl.classList.remove("hidden");
  }
}

document.addEventListener("DOMContentLoaded", initStudentPage);
