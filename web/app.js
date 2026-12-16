/* FEARLESS ROOM — front end. Vanilla JS, no build step, no external assets. */

const ROLES = ["Top", "Jungle", "Mid", "Bot", "Support"];

const state = {
  meta: null,
  teams: [],
  champs: [],
  champByName: {},
  our: null,
  opp: null,
  side: "blue",
  format: 3,
  gameNo: 1,
  games: {},
  mode: "ban-us",
  role: "",
  search: "",
  prob: null,
  recs: null,
  scout: null,
  labSort: { key: "contest_rate", dir: -1 },
  science: null,
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

/* ------------------------------------------------------------------ utils */
function pct(x, digits = 0) {
  if (x === null || x === undefined || Number.isNaN(x)) return "—";
  return `${(x * 100).toFixed(digits)}%`;
}
function signedPts(x) {
  if (x === null || x === undefined) return "—";
  const v = Math.round(x * 100);
  return `${v >= 0 ? "+" : ""}${v} pts`;
}
function el(tag, cls, html) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (html !== undefined) e.innerHTML = html;
  return e;
}
function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

/** Picks are kept as a fixed 5-slot array indexed by ROLES so the board never
 *  shifts a champion into the wrong role. Empty slots are null. */
function emptyPicks() { return [null, null, null, null, null]; }
function game(n = state.gameNo) {
  if (!state.games[n]) state.games[n] = { ourPicks: emptyPicks(), oppPicks: emptyPicks(), ourBans: [], oppBans: [] };
  return state.games[n];
}
function fill(arr) { return (arr || []).filter(Boolean); }
function allUsed(n = state.gameNo) {
  const g = game(n);
  return [...fill(g.ourPicks), ...fill(g.oppPicks), ...g.ourBans, ...g.oppBans];
}
function lockedFor(_team, beforeGame = state.gameNo) {
  /* 2026 rules: Fearless is GLOBAL — a champion picked by either team in an
     earlier game of the series is unavailable to both teams for the rest of it.
     (LoL Esports 2025-03-16; the data audit finds 0 re-use events either way.) */
  const set = new Set();
  for (let i = 1; i < beforeGame; i++) {
    if (!state.games[i]) continue;
    fill(state.games[i].ourPicks).forEach((c) => set.add(c));
    fill(state.games[i].oppPicks).forEach((c) => set.add(c));
  }
  return set;
}

/* ------------------------------------------------------------------- init */
async function init() {
  const [meta, teams, champs] = await Promise.all([
    fetch("/api/meta").then((r) => r.json()),
    fetch("/api/teams").then((r) => r.json()),
    fetch("/api/champions").then((r) => r.json()),
  ]);
  state.meta = meta;
  state.teams = teams.teams;
  state.champs = champs.champions;
  state.champByName = Object.fromEntries(state.champs.map((c) => [c.champion, c]));

  $("#datasetChip").textContent = `${meta.games.toLocaleString()} pro games · ${meta.teams} teams · through ${meta.data_through}`;
  $("#footMeta").textContent = `data: Leaguepedia · ${meta.games.toLocaleString()} games / ${meta.series} series / ${meta.patches.length} patches`;

  const pickDefault = (name) => state.teams.find((t) => t.team === name);
  state.our = (pickDefault("Cloud9") || state.teams[0]).team;
  state.opp = (pickDefault("T1") || state.teams[1]).team;

  const opts = state.teams.map((t) => `<option value="${escapeHtml(t.team)}">${escapeHtml(t.team)} · ${t.league} (${t.games})</option>`).join("");
  $("#ourTeam").innerHTML = opts;
  $("#oppTeam").innerHTML = opts;
  $("#scoutTeam").innerHTML = opts;
  $("#scoutVs").innerHTML = '<option value="">— none —</option>' + opts;
  $("#ourTeam").value = state.our;
  $("#oppTeam").value = state.opp;
  $("#scoutTeam").value = state.opp;
  $("#scoutVs").value = state.our;

  const leagues = Object.keys(meta.leagues).sort();
  $("#labLeague").innerHTML = '<option value="">All leagues</option>' + leagues.map((l) => `<option>${l}</option>`).join("");

  $("#roleFilter").innerHTML = `<button data-role="" class="on">All</button>` +
    ROLES.map((r) => `<button data-role="${r}">${r}</button>`).join("");

  bindEvents();
  renderWarRoom();
}

function bindEvents() {
  $$("#tabs .tab").forEach((b) => b.addEventListener("click", () => {
    $$("#tabs .tab").forEach((x) => x.classList.remove("active"));
    b.classList.add("active");
    $$(".panel").forEach((p) => p.classList.remove("active"));
    $(`#tab-${b.dataset.tab}`).classList.add("active");
    if (b.dataset.tab === "scout") loadScout();
    if (b.dataset.tab === "lab") renderLab();
    if (b.dataset.tab === "science") loadScience();
    if (b.dataset.tab === "method") loadScience().then(renderMethod);
  }));

  $("#ourTeam").addEventListener("change", (e) => { state.our = e.target.value; resetSeries(); renderWarRoom(); });
  $("#oppTeam").addEventListener("change", (e) => { state.opp = e.target.value; resetSeries(); renderWarRoom(); });

  $$("#sideToggle button").forEach((b) => b.addEventListener("click", () => {
    $$("#sideToggle button").forEach((x) => x.classList.remove("on"));
    b.classList.add("on");
    state.side = b.dataset.side;
    renderWarRoom();
  }));

  $$("#formatToggle button").forEach((b) => b.addEventListener("click", () => {
    $$("#formatToggle button").forEach((x) => x.classList.remove("on"));
    b.classList.add("on");
    state.format = Number(b.dataset.format);
    renderWarRoom();
  }));

  $("#modeToggle").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    $$("#modeToggle button").forEach((x) => x.classList.remove("on"));
    b.classList.add("on");
    state.mode = b.dataset.mode;
    renderPool();
    updateDraft();   // recommendations depend on phase: refetch, do not reuse stale list
  });

  $("#roleFilter").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    $$("#roleFilter button").forEach((x) => x.classList.remove("on"));
    b.classList.add("on");
    state.role = b.dataset.role;
    renderPool();
  });

  $("#champSearch").addEventListener("input", (e) => { state.search = e.target.value.toLowerCase(); renderPool(); });
  $("#resetSeries").addEventListener("click", () => { resetSeries(); renderWarRoom(); });
  $("#exportPlan").addEventListener("click", exportPlan);

  $("#scoutTeam").addEventListener("change", loadScout);
  $("#scoutVs").addEventListener("change", loadScout);

  $("#labLeague").addEventListener("change", renderLab);
  $("#labRole").addEventListener("change", renderLab);
  $("#labSearch").addEventListener("input", (e) => { state.labSearch = e.target.value.toLowerCase(); renderLab(); });
  $$("#labTable th[data-sort]").forEach((th) => th.addEventListener("click", () => {
    const key = th.dataset.sort;
    state.labSort = { key, dir: state.labSort.key === key ? -state.labSort.dir : -1 };
    renderLab();
  }));
}

function resetSeries() {
  state.games = {};
  state.gameNo = 1;
}

/* ---------------------------------------------------------------- war room */
function renderWarRoom() {
  renderSeriesStrip();
  renderBoard();
  renderPool();
  renderRecs();
  renderLedger();
  updateDraft();
  ensureProfiles().then(renderLedger);
}

function renderSeriesStrip() {
  const strip = $("#seriesStrip");
  strip.innerHTML = "";
  for (let i = 1; i <= state.format; i++) {
    const g = state.games[i];
    const filled = g ? allUsed(i).length : 0;
    const pill = el("button", "game-pill" + (i === state.gameNo ? " active" : "") + (filled >= 20 ? " done" : ""));
    pill.innerHTML = `<b>Game ${i}</b>${filled}/20 slots${i === state.gameNo ? " · editing" : ""}`;
    pill.addEventListener("click", () => { state.gameNo = i; renderWarRoom(); });
    strip.appendChild(pill);
  }
}

function slotHtml(champ, cls, role, removable, meta2) {
  const kind = cls.includes("ban") ? "ban" : "pick";
  const sideKey = meta2 || "";
  if (!champ) return `<div class="slot ${cls}" data-kind="${kind}" data-side="${sideKey}"><small>${role || ""}</small><span>—</span></div>`;
  const sub = "";
  return `<div class="slot filled ${cls}" data-kind="${kind}" data-side="${sideKey}">
    <small>${role || ""}</small>
    <span>${escapeHtml(champ)}${removable ? '<span class="x" data-remove="1">×</span>' : ""}</span>
    <small>${sub}</small></div>`;
}

function renderBoard() {
  const g = game();
  const board = $("#draftBoard");
  const makeSide = (label, cls, bans, picks, team) => {
    const banSlots = Array.from({ length: 5 }, (_, i) => slotHtml(bans[i], "ban", `BAN ${i + 1}`, true, team)).join("");
    const pickSlots = ROLES.map((r, i) => slotHtml(picks[i] || null, cls, r, true, team)).join("");
    return `<div class="side ${cls}">
      <h3>${label} <span>${team === "us" ? (state.side === "blue" ? "BLUE SIDE" : "RED SIDE") : (state.side === "blue" ? "RED SIDE" : "BLUE SIDE")}</span></h3>
      <div class="slot-row">${banSlots}</div>
      <div class="slot-row">${pickSlots}</div>
    </div>`;
  };
  board.innerHTML = makeSide(escapeHtml(state.our), "us", g.ourBans, g.ourPicks, "us") +
    makeSide(escapeHtml(state.opp), "them", g.oppBans, g.oppPicks, "them");

  board.querySelectorAll("[data-remove]").forEach((x) => x.addEventListener("click", (ev) => {
    ev.stopPropagation();
    const slot = x.closest(".slot");
    const team = slot.dataset.side === "us" ? "our" : "opp";
    const isBan = slot.dataset.kind === "ban";
    const champ = slot.querySelector("span").textContent.replace("×", "").trim();
    if (isBan) {
      const arr = team === "our" ? g.ourBans : g.oppBans;
      const i = arr.indexOf(champ);
      if (i >= 0) arr.splice(i, 1);
    } else {
      const arr = team === "our" ? g.ourPicks : g.oppPicks;
      const i = arr.indexOf(champ);
      if (i >= 0) arr[i] = null;
    }
    renderWarRoom();
  }));
}

function availableChampions() {
  const used = new Set(allUsed());
  const lockedUs = lockedFor("us");
  const lockedThem = lockedFor("them");
  return state.champs.filter((c) => {
    if (used.has(c.champion)) return false;
    if (state.role) {
      const inRole = (c.roles[state.role] || 0) >= Math.max(3, c.picks * 0.25);
      if (!inRole) return false;
    }
    if (state.search && !c.champion.toLowerCase().includes(state.search)) return false;
    return true;
  }).sort((a, b) => b.contest_rate - a.contest_rate);
}

function renderPool() {
  const pool = $("#champPool");
  const list = availableChampions();
  const lockedUs = lockedFor("us");
  const lockedThem = lockedFor("them");
  pool.innerHTML = list.map((c) => {
    const lockUs = lockedUs.has(c.champion), lockThem = lockedThem.has(c.champion);
    const role = ROLES.reduce((best, r) => ((c.roles[r] || 0) > (c.roles[best] || 0) ? r : best), "Top");
    const locked = lockUs || lockThem;
    const lockWho = lockUs && lockThem ? "both teams" : lockUs ? state.our : state.opp;
    return `<button class="champ ${locked ? "locked" : ""}" data-champ="${escapeHtml(c.champion)}"
      title="${locked ? `Fearless lock — ${escapeHtml(lockWho)} already picked it in this series` : ""}">
      ${locked ? "" : `<span class="tag">${pct(c.contest_rate)}</span>`}
      <b>${escapeHtml(c.champion)}</b>
      <small>${locked ? "picked this series" : `${role} · ${pct(c.win_rate)} win · ${c.picks} picks`}</small>
    </button>`;
  }).join("");
  pool.querySelectorAll("[data-champ]").forEach((b) => b.addEventListener("click", () => addChampion(b.dataset.champ)));
}

function addChampion(name) {
  const g = game();
  const meta = state.champByName[name];
  if (!meta) return;
  const already = allUsed().includes(name);
  if (already) return;
  if (state.mode === "ban-us") { if (g.ourBans.length < 5) g.ourBans.push(name); }
  else if (state.mode === "ban-them") { if (g.oppBans.length < 5) g.oppBans.push(name); }
  else if (state.mode === "pick-us" || state.mode === "pick-them") {
    const key = state.mode === "pick-us" ? "ourPicks" : "oppPicks";
    const locked = lockedFor(state.mode === "pick-us" ? "us" : "them");
    if (locked.has(name)) return;
    const arr = g[key];
    // only roles this champion actually plays (>2 picks), best first
    const played = ROLES.filter((r) => (meta.roles[r] || 0) >= 3)
      .sort((a, b) => (meta.roles[b] || 0) - (meta.roles[a] || 0));
    const target = played.find((r) => !arr[ROLES.indexOf(r)]);
    if (!target) return;            // no free role this champion can actually fill
    arr[ROLES.indexOf(target)] = name;
  }
  renderWarRoom();
}

async function updateDraft() {
  const g = game();
  const body = {
    our_team: state.our, opp_team: state.opp, our_side: state.side,
    our_picks: fill(g.ourPicks), opp_picks: fill(g.oppPicks),
    bans: [...g.ourBans, ...g.oppBans],
    phase: state.mode.startsWith("pick") ? "pick" : "ban",
    game_no: state.gameNo,
  };
  try {
    const res = await fetch("/api/draft", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const data = await res.json();
    state.prob = data.winprob;
    state.recs = data;
    renderProb();
    renderRecs();
  } catch (err) {
    console.error(err);
  }
}

function renderProb() {
  const p = state.prob;
  if (!p) return;
  $("#probValue").textContent = pct(p.prob, 1);
  $("#probFill").style.width = `${Math.max(2, Math.min(98, p.prob * 100))}%`;
  $("#probMeta").innerHTML = `<span>team-strength prior <b>${pct(p.prior, 1)}</b></span>
    <span>draft effect <b>${(p.delta * 100 >= 0 ? "+" : "") + (p.delta * 100).toFixed(1)} pts</b></span>`;
  $("#probComponents").innerHTML = p.components.slice(0, 5).map((c) =>
    `<div><span>${escapeHtml(c.champion)}</span><span>${(c.value >= 0 ? "+" : "") + c.value.toFixed(3)}</span></div>`).join("");
}

function renderRecs() {
  const data = state.recs;
  if (!data) return;
  const pick = state.mode.startsWith("pick");
  $("#recTitle").textContent = pick ? "Our best available picks" : "Ban targets";
  $("#recSub").textContent = pick ? `from ${state.our} pool` : `deny ${state.opp}`;
  const list = $("#recList");
  let recs = data.recommendations || [];
  if (pick) {
    // only suggest champions that fit a role we still have to fill
    const g = game();
    const freeRoles = new Set(ROLES.filter((r, i) => !g.ourPicks[i]));
    recs = recs.filter((r) => {
      const meta = state.champByName[r.champion];
      if (!meta) return false;
      return ROLES.some((role) => freeRoles.has(role) && (meta.roles[role] || 0) >= 3);
    });
  }
  list.innerHTML = recs.slice(0, 7).map((r) => `
    <div class="rec">
      <div class="rec-top"><b>${escapeHtml(r.champion)}</b><span class="score">${r.score.toFixed(3)}</span></div>
      <div class="muted">${r.role} · score</div>
      <ul>${r.reasons.map((x) => `<li>${escapeHtml(x)}</li>`).join("")}</ul>
      <button class="add" data-add="${escapeHtml(r.champion)}">Add to ${pick ? "our picks" : "our bans"}</button>
    </div>`).join("");
  list.querySelectorAll("[data-add]").forEach((b) => b.addEventListener("click", () => {
    if (state.mode === "ban-them") { state.mode = "ban-us"; }
    addChampion(b.dataset.add);
  }));
  renderSeriesSummary();
}

function renderSeriesSummary() {
  const lines = [];
  for (let i = 1; i <= state.format; i++) {
    const g = state.games[i];
    if (!g || allUsed(i).length === 0) { lines.push(`Game ${i}: empty`); continue; }
    lines.push(`Game ${i}  —  bans us: ${g.ourBans.join(", ") || "—"} | them: ${g.oppBans.join(", ") || "—"}`);
    lines.push(`        picks us: ${fill(g.ourPicks).join(", ") || "—"} | them: ${fill(g.oppPicks).join(", ") || "—"}`);
    const lockedUs = lockedFor("us", i + 1);
    if (lockedUs.size) lines.push(`        fearless lock (us): ${Array.from(lockedUs).join(", ")}`);
  }
  $("#seriesSummary").textContent = lines.join("\n");
}

async function ensureProfiles() {
  state.profiles = state.profiles || {};
  for (const name of [state.our, state.opp]) {
    if (state.profiles[name]) continue;
    try {
      const r = await fetch(`/api/team/${encodeURIComponent(name)}`);
      state.profiles[name] = (await r.json()).team;
    } catch (e) { /* offline-safe */ }
  }
}

function renderLedger() {
  const box = $("#poolLedger");
  if (!box) return;
  const us = state.profiles && state.profiles[state.our];
  const them = state.profiles && state.profiles[state.opp];
  if (!us || !them) { box.innerHTML = ""; return; }
  const lockedUs = lockedFor("us"), lockedThem = lockedFor("them");
  const row = (label, prof, locked, cls) => ROLES.map((r) => {
    const total = prof.pool_depth.unique[r] || 0;
    const used = (prof.pools[r] || []).filter((c) => locked.has(c.champion)).length;
    const left = Math.max(0, total - used);
    return `<div class="ledger-cell ${cls}"><span>${r}</span><b>${left}<i>/${total}</i></b><small>${used} locked</small></div>`;
  }).join("");
  box.innerHTML = `<div class="ledger-title">Fearless pool ledger · game ${state.gameNo}</div>
    <div class="ledger-grid"><div class="ledger-row us"><span class="who">${escapeHtml(state.our)}</span>${row("us", us, lockedUs, "us")}</div>
    <div class="ledger-row them"><span class="who">${escapeHtml(state.opp)}</span>${row("them", them, lockedThem, "them")}</div></div>`;
}

function exportPlan() {
  const payload = { our_team: state.our, opponent: state.opp, side: state.side, format: `Bo${state.format}`, games: [] };
  for (let i = 1; i <= state.format; i++) {
    const g = state.games[i];
    if (!g) continue;
    payload.games.push({ game: i, our_bans: g.ourBans, opp_bans: g.oppBans, our_picks: fill(g.ourPicks), opp_picks: fill(g.oppPicks) });
  }
  const csv = ["game,side,team,picks,bans"];
  for (const g of payload.games) {
    csv.push(`${g.game},blue,${payload.our_team},"${g.our_picks.join(" ")}","${g.our_bans.join(" ")}"`);
    csv.push(`${g.game},red,${payload.opponent},"${g.opp_picks.join(" ")}","${g.opp_bans.join(" ")}"`);
  }
  download(`fearless-room_${state.our}_vs_${state.opp}.csv`, csv.join("\n"));
  download(`fearless-room_${state.our}_vs_${state.opp}.json`, JSON.stringify(payload, null, 2));
}

function download(name, text) {
  const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
}

/* ------------------------------------------------------------------ scout */
async function loadScout() {
  const team = $("#scoutTeam").value;
  const vs = $("#scoutVs").value;
  const url = `/api/report?team=${encodeURIComponent(team)}${vs ? `&vs=${encodeURIComponent(vs)}` : ""}`;
  const data = await fetch(url).then((r) => r.json());
  state.scout = data;
  renderScout(data);
}

function renderScout(data) {
  const t = data.team;
  const body = $("#scoutBody");
  const kpi = (label, value) => `<div class="kpi">${label}<b>${value}</b></div>`;
  let html = `<div class="team-head">
    <div><h2>${escapeHtml(t.team)}</h2><div class="muted">${t.league} · ${t.games} games · last ${t.last_game || "—"} · patches ${(t.patches || []).join(", ")}</div></div>
    <div class="kpis">
      ${kpi("record", `${t.wins}–${t.games - t.wins}`)}
      ${kpi("win rate", pct(t.win_rate))}
      ${kpi("elo", t.elo)}
      ${kpi("blue", pct(t.blue.win_rate))}
      ${kpi("red", pct(t.red.win_rate))}
      ${kpi("form", t.recent_form.join(""))}
    </div>
  </div>`;

  html += `<div class="insights">${data.insights.map((i) => `
    <div class="insight"><h4>${escapeHtml(i.title)}</h4><p>${escapeHtml(i.body)}</p></div>`).join("")}</div>`;

  // pools + ban targets
  const poolCols = ROLES.map((r) => {
    const champs = (t.pools[r] || []).slice(0, 7);
    const max = Math.max(1, ...champs.map((c) => c.share));
    return `<div class="pool-col"><h4>${r}<span>${t.pool_depth.unique[r]} unique</span></h4>${champs.map((c) => `
      <div class="bar-row"><div class="name"><span>${escapeHtml(c.champion)}</span><span>${c.picks} · ${pct(c.win_rate)}</span></div>
      <div class="bar"><i style="width:${(c.share / max) * 100}%"></i></div></div>`).join("")}</div>`;
  }).join("");

  const banRows = (data.ban_plan || []).map((b) => `<tr><td>${escapeHtml(b.champion)}</td><td>${b.role}</td><td class="num">${b.n}</td>
    <td class="num">${pct(b.share)}</td><td class="num">${pct(b.win_rate)}</td><td>${escapeHtml(b.reasons[1] || "")}</td></tr>`).join("");

  html += `<div class="card"><h3>Champion pools by role</h3><div class="pools">${poolCols}</div></div>`;
  html += `<div class="grid-2">
    <div class="card"><h3>Ban plan (what to deny first)</h3>
      <table class="data"><thead><tr><th>Champion</th><th>Role</th><th class="num">n</th><th class="num">Share</th><th class="num">Win</th><th>Note</th></tr></thead>
      <tbody>${banRows}</tbody></table></div>
    <div class="card"><h3>What opponents ban against them</h3>
      <table class="data"><thead><tr><th>Champion</th><th class="num">Bans</th><th class="num">Rate</th></tr></thead>
      <tbody>${(t.ban_targets || []).slice(0, 10).map((b) => `<tr><td>${escapeHtml(b.champion)}</td><td class="num">${b.n}</td><td class="num">${pct(b.rate)}</td></tr>`).join("")}</tbody></table></div>
  </div>`;

  html += `<div class="grid-2">
    <div class="card"><h3>Fearless Draft behaviour</h3>
      <table class="data"><thead><tr><th>Game</th><th class="num">Games</th><th class="num">Win rate</th><th class="num">New champions</th></tr></thead>
      <tbody>${(t.fearless || []).map((f) => `<tr><td>Game ${f.game_no}</td><td class="num">${f.games}</td><td class="num">${pct(f.win_rate)}</td><td class="num">${f.avg_new_champions ?? "—"}</td></tr>`).join("")}</tbody></table>
      <p class="muted" style="margin-top:8px">Pool depth — unique / repeated picks: ${ROLES.map((r) => `${r} ${t.pool_depth.unique[r]}/${t.pool_depth.viable[r]}`).join(" · ")}</p></div>
    <div class="card"><h3>Players</h3>
      <table class="data"><thead><tr><th>Player</th><th>Role</th><th class="num">Games</th><th class="num">KDA</th><th>Most played</th></tr></thead>
      <tbody>${(t.players || []).slice(0, 8).map((p) => `<tr><td>${escapeHtml(p.player)}</td><td>${p.role || ""}</td><td class="num">${p.games}</td><td class="num">${p.kda}</td><td>${p.top_champions.map((c) => c.champion).join(", ")}</td></tr>`).join("")}</tbody></table></div>
  </div>`;

  if (data.h2h && data.h2h.games) {
    html += `<div class="card"><h3>Head-to-head vs ${escapeHtml(data.opponent.team)}</h3>
      <p>${data.h2h.a_game_wins}–${data.h2h.b_game_wins} in games across ${data.h2h.series.length} series.
      ${data.h2h.series.slice(0, 4).map((s) => `<span class="pill">${s.date ? s.date.slice(0, 10) : ""} ${s.a_wins}-${s.b_wins}</span>`).join("")}</p></div>`;
  }

  if (data.recent_series && data.recent_series.length) {
    html += `<div class="card"><h3>Recent series</h3><table class="data"><thead><tr><th>Date</th><th>Opponent</th><th class="num">Result</th><th>Patch</th></tr></thead>
      <tbody>${data.recent_series.map((s) => `<tr><td>${(s.date || "").slice(0, 10)}</td><td>${escapeHtml(s.opponent || "")}</td><td class="num">${s.wins}–${s.losses}</td><td>${s.patch || ""}</td></tr>`).join("")}</tbody></table></div>`;
  }

  body.innerHTML = html;
}

/* -------------------------------------------------------------------- lab */
function renderLab() {
  const league = $("#labLeague").value;
  const role = $("#labRole").value;
  const search = (state.labSearch || "").toLowerCase();
  let rows = state.champs.filter((c) => {
    if (search && !c.champion.toLowerCase().includes(search)) return false;
    if (role && (c.roles[role] || 0) < Math.max(3, c.picks * 0.25)) return false;
    if (league && !(c.leagues[league] > 0)) return false;
    return true;
  });
  const { key, dir } = state.labSort;
  rows.sort((a, b) => {
    const av = a[key], bv = b[key];
    if (typeof av === "string") return dir * av.localeCompare(bv);
    return dir * ((bv || 0) - (av || 0));
  });
  $("#labCount").textContent = `${rows.length} champions`;
  $("#labTable tbody").innerHTML = rows.map((c) => {
    const roles = Object.entries(c.roles).filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1]).map(([r, n]) => `${r} ${n}`).join(" · ");
    return `<tr><td><b>${escapeHtml(c.champion)}</b></td><td class="num">${pct(c.contest_rate)}</td>
      <td class="num">${c.bans}</td><td class="num">${c.picks}</td><td class="num">${pct(c.win_rate)}</td>
      <td class="num">${c.flex}</td><td class="muted">${roles}</td></tr>`;
  }).join("");
}

/* ----------------------------------------------------------------- method */
/* ---------------------------------------------------------------- science */
async function loadScience() {
  if (!state.science) {
    try {
      state.science = await fetch("/api/science").then((r) => r.json());
    } catch (err) {
      $("#scienceKpis").innerHTML = `<div class="kpi"><span>data</span><b>—</b><small>science.json not built</small></div>`;
      return;
    }
  }
  renderScience();
}

function ci(arr) {
  return `${arr[0].toFixed(3)} to ${arr[1].toFixed(3)}`;
}

function renderScience() {
  const s = state.science;
  if (!s) return;
  const m = s.model.metrics, a = s.audit, d = s.model.draft_effect, lk = s.model.leakage_audit;
  const kpi = (label, value, note) => `<div class="kpi"><span>${label}</span><b>${value}</b><small>${note}</small></div>`;
  $("#scienceStamp").textContent = `data through ${a.dates.last.slice(0, 10)} · ${a.games.toLocaleString()} games · built ${a.generated_at}`;
  $("#scienceKpis").innerHTML = [
    kpi("Games scored out-of-sample", m.n_oos.toLocaleString(), "5 rolling blocks, each game scored once"),
    kpi("AUC · Elo + draft", m.draft.auc.toFixed(3), `Elo alone ${m.elo_only.auc.toFixed(3)}`),
    kpi("Accuracy", pct(m.draft.accuracy, 1), `Elo alone ${pct(m.elo_only.accuracy, 1)}`),
    kpi("Calibration error", pct(m.draft.ece, 1), "ECE, 10 bins"),
    kpi("Blue-side edge", `+${s.model.blue_advantage_pp_at_even.toFixed(1)} pts`, "fitted, at equal team strength"),
    kpi("Draft swing (5th–95th)", `${d.pp_at_even_5_95[0].toFixed(1)} / +${d.pp_at_even_5_95[1].toFixed(1)} pts`, "at equal team strength"),
  ].join("");

  $("#scienceVerdict").innerHTML = `
    <div class="v"><h4>Team strength is the game</h4>
      <p>The rating does the work: AUC ${m.elo_only.auc.toFixed(3)} from Elo alone.
      Adding 274 champion-role terms moves it to ${m.draft.auc.toFixed(3)} and accuracy from
      ${pct(m.elo_only.accuracy, 1)} to ${pct(m.draft.accuracy, 1)} — real, but small.
      That is why the gauge always shows the team-strength prior separately.</p></div>
    <div class="v"><h4>The draft is real, and modest</h4>
      <p>Out of sample, the draft edge carries a positive slope (β = ${m.draft_edge_oos.coef.toFixed(2)},
      95% CI ${ci(m.draft_edge_oos.ci95)}). At equal team strength the 5th–95th percentile draft is worth
      roughly −5.6 to +5.6 points of win probability. Enough to decide a close series, not enough to
      overturn a bad matchup.</p></div>
    <div class="v"><h4>Blue side is worth more than a good draft</h4>
      <p>Blue wins ${pct(a.blue_slot.share, 1)} of ${a.games.toLocaleString().toLocaleString()} games
      (95% CI ${pct(a.blue_slot.wilson95[0], 1)}–${pct(a.blue_slot.wilson95[1], 1)}), and the fitted
      edge is +${s.model.blue_advantage_pp_at_even.toFixed(1)} points at equal strength — about the size of
      a strong draft, available for free by winning the coin flip.</p></div>`;

  const figs = [
    ["f1_data_coverage.png", "The dataset", `${a.games.toLocaleString()} games across ${Object.keys(a.leagues).length} competitions, ${a.series.toLocaleString()} series, ${a.teams} teams and ${a.champions} champions — one full 2026 season, stored offline.`],
    ["f2_blue_side.png", "Side", `Blue wins ${pct(a.blue_slot.share, 1)} overall. The edge is not uniform: it is largest in games 1–3 and disappears in games 4–5, when the series is already decided by deeper pools.`],
    ["f9_leakage.png", "Leakage audit", `The first build rated every game with the end-of-season table (AUC ${lk.end_of_season_ratings.auc.toFixed(3)}). With strictly point-in-time ratings the same design scores ${lk.point_in_time_ratings.auc.toFixed(3)}. We ship the honest number.`],
    ["f3_model_compare.png", "Model comparison", `Out of sample: AUC ${m.draft.auc.toFixed(3)} vs ${m.elo_only.auc.toFixed(3)}, log loss ${m.draft.logloss.toFixed(4)} vs ${m.elo_only.logloss.toFixed(4)} (paired Δ ${m.paired_logloss_elo_minus_draft.mean.toFixed(4)}, 95% CI ${ci(m.paired_logloss_elo_minus_draft.ci95)}).`],
    ["f4_calibration.png", "Calibration", `Predicted probabilities mean what they say: ECE ${pct(m.draft.ece, 1)}, and the Brier skill score against a coin flip is ${m.draft.brier_skill_vs_climatology.toFixed(3)}.`],
    ["f5_folds.png", "Rolling blocks", `Five time blocks. The draft block never hurts and never rescues a wrong rating — the pattern you want from an honest feature.`],
    ["f6_champion_values.png", "Champion value", `Per champion and role, with 95% intervals. No single champion-role effect clears zero on its own: the draft matters in aggregate, not through one magic pick.`],
    ["f7_draft_edge.png", "Draft edge", `Distribution of the draft edge and its out-of-sample slope. The top decile wins more; the effect is monotone-ish and small, which is exactly what the model claims.`],
    ["f8_fearless_pool.png", "Fearless pressure", `By game 5 a team has lost ${pct(s.fearless_pool[s.fearless_pool.length - 1].mean_share_of_favourites_locked, 0)} of its signature picks. This is the number the series board is built around.`],
  ];
  $("#scienceFigs").innerHTML = figs.map(([file, title, cap]) => `
    <figure class="fig"><img src="/figures/${file}" alt="${title}" loading="lazy">
      <figcaption><b>${title}</b> — ${cap}</figcaption></figure>`).join("");

  const vals = s.champion_values.filter((c) => c.picks >= 40);
  const top = vals.slice(0, 8), bottom = vals.slice(-8).reverse();
  const row = (c) => `<tr><td>${escapeHtml(c.champion)}</td><td>${c.role}</td>
      <td class="num">${c.picks}</td><td class="num">${c.delta_pp > 0 ? "+" : ""}${c.delta_pp.toFixed(1)}</td>
      <td class="num">${c.ci95[0].toFixed(2)} / ${c.ci95[1].toFixed(2)}</td></tr>`;
  $("#scienceChamps").innerHTML = `
    <h3>Draft value ledger (pp when your team picks it)</h3>
    <p class="muted" style="font-size:12px;margin-bottom:8px">Point estimate and 95% interval. Read it as
      "direction and size", not "certainty" — ${s.credible_counts.z95} of ${s.champion_values.length}
      champion-role cells clear zero at 95%.</p>
    <table class="data"><thead><tr><th>Champion</th><th>Role</th><th class="num">n</th>
      <th class="num">Δ pts</th><th class="num">95% CI (logit)</th></tr></thead>
      <tbody>${top.map(row).join("")}
      <tr><td colspan="5" class="muted" style="text-align:center;padding:6px">…</td></tr>
      ${bottom.map(row).join("")}</tbody></table>`;

  const ab = s.ablations || { tests: [] };
  const base = ab.tests.find((t) => t.experiment.startsWith("Elo only"));
  const rows = ab.tests.filter((t) => !t.experiment.startsWith("Elo only")).map((t) =>
    `<tr><td>${escapeHtml(t.experiment)}</td><td class="num">${t.auc.toFixed(4)}</td>
     <td class="num">${t.logloss.toFixed(4)}</td></tr>`).join("");
  $("#scienceRejected").innerHTML = `
    <h3>What we tried and rejected</h3>
    <p class="muted" style="font-size:12px;margin-bottom:8px">Same folds, same data. Baseline
      Elo-only: AUC ${base ? base.auc.toFixed(4) : "—"}, log loss ${base ? base.logloss.toFixed(4) : "—"}.</p>
    <table class="data"><thead><tr><th>Variant</th><th class="num">AUC</th><th class="num">Log loss</th></tr></thead>
      <tbody>${rows}</tbody></table>
    <p class="muted" style="font-size:11.5px;margin-top:8px">Kept the simplest model that survives the protocol.
      Margin-of-victory Elo, player-level Elo, a blended rating, form/rest/patch exposure and team fixed
      effects all failed to beat it; recency-weighted champion values scored 0.63–0.64 AUC and were dropped.</p>`;
}

/* ----------------------------------------------------------------- method */
function renderMethod() {
  const m = state.meta;
  const sci = state.science;
  const metric = (label, value, note = "") => `<div class="metric"><span>${label}</span><b>${value}</b>${note ? `<div class="muted">${note}</div>` : ""}</div>`;
  const met = sci ? sci.model.metrics : null;
  const audit = sci ? sci.audit : null;

  $("#methodBody").innerHTML = `
  <div class="card">
    <h2>How this works</h2>
    <p>FEARLESS ROOM is a pre-match draft tool for a pro League of Legends coaching staff. It turns raw
       pick/ban data into the three things a coach needs before walking on stage: what the opponent
       actually does, what to ban, and what changes in game 3 of a fearless series.</p>
    <h3>Data</h3>
    <ul>
      <li><b>Source:</b> Leaguepedia Cargo API (ScoreboardGames / ScoreboardPlayers) — the community match
          record that pro analysts work from, including full picks, bans, roles, patches and objectives.</li>
      <li><b>Coverage:</b> ${m.games.toLocaleString()} games, ${m.series.toLocaleString()} series, ${m.teams} teams,
          ${m.champions} champions, patches ${m.patches[0]}–${m.patches[m.patches.length - 1]},
          through ${m.data_through}.</li>
      <li><b>Leagues:</b> ${Object.entries(m.leagues).map(([k, v]) => `${k} ${v}`).join(" · ")}.</li>
      <li><b>Offline:</b> the repository ships the raw JSON, the SQLite build and every artefact, so the app
          runs with no network, no API key and no account.</li>
    </ul>
    <h3>Data audit</h3>
    <ul>
      <li><b>Fearless compliance:</b> ${audit ? audit.fearless.same_team_champion_reuse : "—"} same-team and
          ${audit ? audit.fearless.cross_team_champion_reuse : "—"} cross-team re-use events across
          ${audit ? audit.fearless.multi_game_series.toLocaleString() : "—"} multi-game series
          (${audit ? audit.fearless.games_after_game1.toLocaleString() : "—"} games after game 1). The lock is
          <b>global</b> — a champion picked by either team is gone for both — so every pool number is computed on
          what a team can still pick.</li>
      <li><b>Completeness:</b> ${audit ? audit.bans_per_game_zero : "—"} games carry no ban rows and
          ${audit ? audit.missing_patch : "—"} carry no patch tag in the source; both are flagged rather than imputed.</li>
      <li><b>Blue side = Team1.</b> Checked against the Leaguepedia scoreboard markup: the team in the
          <code>side-blue</code> cell is the one stored as Team1, and its gold figure matches the game row.</li>
    </ul>
    <h3>Win-probability model</h3>
    <p><code>logit P(win) = b0 + w_elo·(elo1 − elo2)/400 + Σ w(champion, role)</code></p>
    <p>The rating is computed in date order and stored <b>before</b> each game updates it, so no result leaks
       into its own feature. Champion terms are ridge-penalised and never see a game from the future.</p>
    <div class="metric-grid">
      ${met ? metric("out-of-sample AUC", met.draft.auc.toFixed(3), `n=${met.n_oos.toLocaleString()}, 5 rolling blocks`) : ""}
      ${met ? metric("Elo-only AUC", met.elo_only.auc.toFixed(3), "same games") : ""}
      ${met ? metric("accuracy", pct(met.draft.accuracy, 1), "") : ""}
      ${met ? metric("log loss", met.draft.logloss.toFixed(4), "") : ""}
      ${met ? metric("calibration (ECE)", pct(met.draft.ece, 1), "10 bins") : ""}
      ${sci ? metric("blue-side edge", `+${sci.model.blue_advantage_pp_at_even.toFixed(1)} pts`, "at equal strength") : ""}
    </div>
    <p class="muted">Honest read: team strength explains most of a pro game. The draft is real but small —
      the 5th–95th percentile draft is worth about ±5.6 points at equal strength — so the gauge shows the
      team-strength prior and the draft effect separately instead of pretending the draft is destiny.
      The Draft Science tab carries the tests, intervals and rejected variants.</p>
    <h3>Recommendation logic</h3>
    <p>Ban score = comfort density (share of role picks) + win-rate lift over the team baseline + flex +
       how often rivals already ban it against them + a bonus when their pool in that role is thin.
       Every recommendation prints its own evidence (n, share, lift), so a coach can reject it.</p>
    <h3>Limitations</h3>
    <ul>
      <li>No scrim data and no in-game macro telemetry (GRID was optional); macro context is limited to
          objective and gold totals per game.</li>
      <li>Champion values are patch-sensitive: a 26.10 pool is weaker evidence for a 26.20 match.</li>
      <li>Player-level pools depend on public scoreboard coverage, which is thinner for some regions.</li>
      <li>Fearless lock is global: a champion picked by either team is unavailable to both for the rest of the
          series. The audit (0 same-team, 0 cross-team re-use across 868 series) is how the 2026 season was played.</li>
    </ul>
    <h3>Built with</h3>
    <p>Python 3 standard library for the server and the app pipeline (numpy for model fitting, matplotlib for
       the figures), vanilla JavaScript/CSS for the UI, SQLite for storage. JetBrains project files and a Junie
       guideline file are included so the workspace opens as a PyCharm project.</p>
  </div>`;
}

/* -------------------------------------------------------------------- boot */
init().catch((err) => {
  console.error(err);
  $("#datasetChip").textContent = "data failed to load";
});
