/**
 * Home page: Hero slogans, 4 number cards, and 2nd Year / 3rd Year Top 3 cards.
 */

function renderStatCards(overview) {
  const staleBadge = overview.is_stale
    ? `<span class="ml-1.5 px-1.5 py-0.5 rounded-md bg-amber-100 text-amber-700 border border-amber-200 text-[10px] font-bold">STALE &gt;24h</span>`
    : "";

  const cards = [
    {
      label: "Total Students",
      val: overview.total_students,
      prefix: "",
      sub: `${overview.tracked_students} synced profiles`,
      accent: "text-indigo-600 dark:text-indigo-400",
    },
    {
      label: "Solved This Week",
      val: overview.total_solved_this_week,
      prefix: "+",
      sub: `${overview.week_start} to ${overview.week_end}`,
      accent: "text-emerald-600 dark:text-emerald-400",
    },
    {
      label: "Submissions This Week",
      val: overview.total_submissions_this_week,
      prefix: "",
      sub: "Sun–Sat (IST)",
      accent: "text-amber-600 dark:text-amber-400",
    },
  ];

  const container = document.getElementById("stat-cards");
  const numCardsHtml = cards
    .map(
      (c, i) => `
      <div class="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200/80 dark:border-slate-800 p-5 soft-card card-lift stagger-item" style="--i:${i}">
        <div class="text-xs font-semibold text-slate-500 dark:text-slate-400">${escapeHtml(c.label)}</div>
        <div id="home-stat-${i}" class="mt-2 text-2xl sm:text-3xl font-extrabold tracking-tight ${c.accent}">0</div>
        <div class="mt-1 text-xs text-slate-500 dark:text-slate-400 truncate">${escapeHtml(c.sub)}</div>
      </div>`
    )
    .join("");

  const lastUpdatedCard = `
    <div class="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200/80 dark:border-slate-800 p-5 soft-card card-lift stagger-item" style="--i:3">
      <div class="text-xs font-semibold text-slate-500 dark:text-slate-400 flex items-center gap-1.5">
        <span class="w-2 h-2 rounded-full bg-emerald-500 animate-pulse"></span>
        Last Updated
        ${staleBadge}
      </div>
      <div class="mt-2 text-xl sm:text-2xl font-extrabold tracking-tight text-slate-900 dark:text-white">${escapeHtml(formatRelativeTime(overview.last_updated))}</div>
      <div class="mt-1 text-xs text-slate-500 dark:text-slate-400 truncate">By: ${escapeHtml(overview.last_refreshed_by || "—")}</div>
    </div>
  `;

  container.innerHTML = numCardsHtml + lastUpdatedCard;
  cards.forEach((c, i) => animateCountUp(document.getElementById(`home-stat-${i}`), c.val, c.prefix));
}

function renderTop3List(containerId, entries) {
  const el = document.getElementById(containerId);
  if (!entries || entries.length === 0) {
    el.innerHTML = `<div class="py-8 text-center text-sm text-slate-400">No problems solved yet this week.</div>`;
    return;
  }

  const medalStyles = {
    1: "bg-gradient-to-r from-amber-50 to-yellow-50/60 dark:from-amber-950/30 dark:to-slate-900 border-amber-200 dark:border-amber-800 top3-shine",
    2: "bg-gradient-to-r from-slate-50 to-slate-100/60 dark:from-slate-800/70 dark:to-slate-900 border-slate-200 dark:border-slate-700 top3-shine",
    3: "bg-gradient-to-r from-orange-50/70 to-amber-50/40 dark:from-orange-950/25 dark:to-slate-900 border-orange-200 dark:border-orange-800 top3-shine",
  };
  const badgeColors = {
    1: "bg-amber-400 text-slate-950",
    2: "bg-slate-300 text-slate-900",
    3: "bg-orange-400 text-white",
  };

  el.innerHTML = entries
    .slice(0, 3)
    .map((r, idx) => {
      const crown = r.rank === 1 ? `<span class="crown-bob mr-1" title="Rank #1">&#128081;</span>` : "";
      return `
      <a href="/students?student=${r.id}" class="flex items-center justify-between gap-3 p-3.5 rounded-2xl border ${medalStyles[r.rank] || ""} card-lift stagger-item" style="--i:${idx}">
        <div class="flex items-center gap-3 min-w-0">
          <span class="w-7 h-7 rounded-full ${badgeColors[r.rank] || "bg-slate-200"} text-xs font-extrabold flex items-center justify-center shrink-0 shadow-sm">${r.rank}</span>
          ${renderAvatar(r.name, "w-10 h-10 text-xs")}
          <div class="min-w-0">
            <div class="font-bold text-sm text-slate-900 dark:text-white truncate">${crown}${escapeHtml(r.name)}</div>
            <div class="text-xs text-slate-500 dark:text-slate-400 truncate">${escapeHtml(r.register_number)} &middot; Sec ${escapeHtml(r.section)}</div>
          </div>
        </div>
        <div class="text-right shrink-0">
          <div class="text-sm font-extrabold text-emerald-600 dark:text-emerald-400">+${r.newly_solved} solved${renderLagHint(r.newly_solved, r.submissions)}</div>
          <div class="text-[11px] text-slate-500 dark:text-slate-400">${r.submissions} subs &middot; ${r.easy_solved}E/${r.medium_solved}M/${r.hard_solved}H</div>
        </div>
      </a>`;
    })
    .join("");
}

async function loadHomeData() {
  try {
    const [overview, y1, y2, y3] = await Promise.all([
      apiGet("/api/overview"),
      apiGet("/api/leaderboard/weekly?year=1&week=current&limit=3"),
      apiGet("/api/leaderboard/weekly?year=2&week=current&limit=3"),
      apiGet("/api/leaderboard/weekly?year=3&week=current&limit=3"),
    ]);

    document.getElementById("siragu-slogan-text").textContent = overview.siragu_slogan || "SIRAGU_SLOGAN_HERE";
    renderStatCards(overview);
    renderTop3List("year1-top3", y1.entries);
    renderTop3List("year2-top3", y2.entries);
    renderTop3List("year3-top3", y3.entries);
    renderFooter(overview.last_updated);
  } catch (err) {
    const el = document.getElementById("error-banner");
    el.textContent = `Failed to load dashboard: ${err.message}`;
    el.classList.remove("hidden");
  }
}

document.addEventListener("DOMContentLoaded", () => {
  renderNavbar("home");
  renderFooter(null);
  loadHomeData();
});

window.addEventListener("dataupdated", loadHomeData);
