// Twelfth — the whole app. Two backends, one UI:
//   http  : the local Python server (twelfth/server.py) runs relate over data/twelfth.rl, read-only
//   wasm  : this page loads @relate/relate-wasm and replays data/seed.cypher in memory
// Everything else — the network, the supply number, the stand-in ranking — is computed here from Cypher results.

const CONFIG = window.TWELFTH_CONFIG || { backend: "http" };

/* ---------------------------------------------------------------- backend */

let query = async () => {
  throw new Error("backend not ready");
};

function httpBackend() {
  query = async (statement, params) => {
    const response = await fetch("api/query", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ statement, params: params || {} }),
    });
    const data = await response.json();
    if (!response.ok || data.error) throw new Error(data.error || response.statusText);
    return data;
  };
  return Promise.resolve();
}

function wasmBackend() {
  return new Promise((resolve, reject) => {
    const worker = new Worker(new URL("./worker.js", import.meta.url), { type: "module" });
    const pending = new Map();
    let nextId = 0;

    const call = (message) =>
      new Promise((res, rej) => {
        const id = nextId++;
        pending.set(id, { res, rej });
        worker.postMessage({ id, ...message });
      });

    worker.onmessage = (event) => {
      const { id, ok, payload, error } = event.data;
      const entry = pending.get(id);
      if (!entry) return;
      pending.delete(id);
      if (ok) entry.res(payload);
      else entry.rej(new Error(error || "engine error"));
    };
    worker.onerror = (event) => reject(new Error(event.message || "worker failed"));

    query = async (statement, params) => {
      const envelope = await call({ statement, params: params || {} });
      if (envelope.error) throw new Error(envelope.error);
      return { columns: envelope.columns || [], rows: envelope.rows || [], stats: envelope.stats };
    };

    (async () => {
      await call({ type: "boot" });
      const seed = await (await fetch("seed.cypher")).text();
      await call({ type: "script", script: seed });
      resolve();
    })().catch(reject);
  });
}

/* --------------------------------------------------------------- max flow */

// Edmonds–Karp over the passing graph. Capacities are pass counts; the source is
// the defensive line and the sink the forward line. `removed` cuts a player's links.
function maxFlow(edges, sources, sinks, removed) {
  // With `removed`, the player's own links and his source/sink edge are cut too.
  const kept = removed ? edges.filter((e) => e.source !== removed && e.target !== removed) : edges;
  const src = sources.filter((s) => s !== removed);
  const snk = sinks.filter((s) => s !== removed);
  const adj = new Map();
  const get = (u) => (adj.has(u) ? adj.get(u) : (adj.set(u, new Map()), adj.get(u)));
  for (const e of kept) {
    get(e.source).set(e.target, (get(e.source).get(e.target) || 0) + e.passes);
    get(e.target).set(e.source, get(e.target).get(e.source) || 0);
  }
  const S = "__source";
  const T = "__sink";
  for (const s of src) get(S).set(s, 1e6);
  for (const t of snk) get(t).set(T, 1e6);
  let flow = 0;
  for (;;) {
    const parent = new Map([[S, null]]);
    const queue = [S];
    for (let i = 0; i < queue.length && !parent.has(T); i++) {
      for (const [v, c] of get(queue[i])) {
        if (c > 0 && !parent.has(v)) {
          parent.set(v, queue[i]);
          queue.push(v);
        }
      }
    }
    if (!parent.has(T)) return flow;
    let b = Infinity;
    let v = T;
    while (parent.get(v) !== null) {
      b = Math.min(b, get(parent.get(v)).get(v));
      v = parent.get(v);
    }
    v = T;
    while (parent.get(v) !== null) {
      const u = parent.get(v);
      get(u).set(v, get(u).get(v) - b);
      get(v).set(u, get(v).get(u) + b);
      v = u;
    }
    flow += b;
  }
}

/* ------------------------------------------------------------------ state */

const state = {
  players: [],
  byName: new Map(),
  edges: [],
  matches: [],
  baseline: 0,
  sources: [],
  sinks: [],
  selected: null,
  twin: null,
  supply: new Map(),
};

const $ = (id) => document.getElementById(id);
const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (value) => `${(Math.round(value * 10) / 10).toFixed(1)}%`;

const CYPHER = {
  players: `MATCH (p:Player)
RETURN p.name AS name, p.position AS position, p.role AS role,
       p.minutes AS minutes, p.passes AS passes, p.receives AS receives,
       p.progressive AS progressive, p.shot_assists AS shotAssists,
       p.appearances AS appearances, p.avg_x AS avgX, p.avg_y AS avgY, p.style AS style
ORDER BY p.passes DESC`,
  edges: `MATCH (a:Player)-[r:PASSED_TO]->(b:Player)
RETURN a.name AS source, b.name AS target, r.passes AS passes,
       r.progressive AS progressive, r.shot_assists AS shotAssists
ORDER BY r.passes DESC`,
  matches: `MATCH (m:Match) RETURN m.date AS date, m.opponent AS opponent, m.stage AS stage,
       m.score_for AS scoreFor, m.score_against AS scoreAgainst ORDER BY m.date`,
  twins: `MATCH (p:Player {name: $name})
CALL db.index.vector.queryNodes('player_style', $k, p.style) YIELD node, score
WHERE node.role = p.role AND node.name <> p.name
RETURN node.name AS name, score ORDER BY score DESC`,
};

/* --------------------------------------------------------------- helpers */

function neighbours(name) {
  const set = new Set();
  for (const e of state.edges) {
    if (e.source === name) set.add(e.target);
    if (e.target === name) set.add(e.source);
  }
  return set;
}

function outEdges(name) {
  return state.edges.filter((e) => e.source === name);
}

function passesTo(target, exclude) {
  let total = 0;
  for (const e of state.edges) if (e.target === target && e.source !== exclude) total += e.passes;
  return total;
}

function cosine(a, b) {
  let dot = 0;
  let na = 0;
  let nb = 0;
  for (let i = 0; i < a.length; i++) {
    dot += a[i] * b[i];
    na += a[i] * a[i];
    nb += b[i] * b[i];
  }
  if (!na || !nb) return 0;
  return dot / Math.sqrt(na * nb);
}

function jaccard(a, b) {
  const A = neighbours(a);
  const B = neighbours(b);
  if (!A.size && !B.size) return 0;
  let shared = 0;
  for (const item of A) if (B.has(item)) shared += 1;
  return shared / (A.size + B.size - shared);
}

function linkCoverage(from, by) {
  const out = outEdges(from);
  const total = out.reduce((sum, e) => sum + e.passes, 0) || 1;
  const covered = out.reduce((sum, e) => {
    const other = state.edges.find((x) => x.source === by && x.target === e.target);
    return sum + Math.min(e.passes, other ? other.passes : 0);
  }, 0);
  return covered / total;
}

function supplyOf(name) {
  const withPlayer = state.baseline;
  const without = maxFlow(state.edges, state.sources, state.sinks, name);
  if (!withPlayer) return { share: 0, withPlayer, without };
  return { share: Math.max(0, (withPlayer - without) / withPlayer) * 100, withPlayer, without };
}

/* ------------------------------------------------------------------ boot */

async function boot() {
  try {
    if (CONFIG.backend === "wasm") await wasmBackend();
    else await httpBackend();

    const [players, edges, matches] = await Promise.all([
      query(CYPHER.players),
      query(CYPHER.edges),
      query(CYPHER.matches),
    ]);

    state.players = players.rows;
    state.byName = new Map(state.players.map((p) => [p.name, p]));
    state.edges = edges.rows;
    state.matches = matches.rows;
    state.sources = state.players.filter((p) => p.role === "GK" || p.role === "DEF").map((p) => p.name);
    state.sinks = state.players.filter((p) => p.role === "FWD").map((p) => p.name);
    state.baseline = maxFlow(state.edges, state.sources, state.sinks, null);

    for (const player of state.players) state.supply.set(player.name, supplyOf(player.name));

    $("dataset").textContent = `${state.players.length} players · ${state.edges.length} links · ${state.matches.length} matches · ${CONFIG.backend === "wasm" ? "relate in this page" : "relate, read-only"}`;
    $("teamline").innerHTML = state.matches
      .map((m) => `<span>${esc(m.date)} · ${esc(m.opponent)} ${m.scoreFor}–${m.scoreAgainst}</span>`)
      .join("");
    renderPitch();
    renderBoard();
  } catch (error) {
    $("dataset").textContent = "graph unavailable";
    $("panel-intro").innerHTML = `<div class="error-box"><b>The graph could not be loaded.</b><br />${esc(error.message)}
      <br /><br />Local run: <code>python -m twelfth serve</code> in the repository, then open the printed address.</div>`;
    console.error(error);
  }
}

/* ------------------------------------------------------------------ pitch */

const PITCH = { width: 120, height: 80 };
const PITCH_WIDTH = PITCH.width;
const PITCH_HEIGHT = PITCH.height;

function shortName(name) {
  // StatsBomb writes Korean names as "Given-Given Surname"; show "Surname GI"
  const parts = name.split(" ").filter(Boolean);
  if (parts.length < 2) return name;
  const surname = parts[parts.length - 1];
  const initials = parts.slice(0, -1).map((part) => part[0]).join("");
  return `${surname} ${initials}`;
}

function layoutNodes() {
  // a player who never passed has no place in the network (and no coordinates)
  const points = state.players
    .filter((p) => p.passes > 0)
    .map((p) => ({ name: p.name, x: p.avgX, y: p.avgY, passes: p.passes }));
  for (let iteration = 0; iteration < 60; iteration++) {
    for (let i = 0; i < points.length; i++) {
      for (let j = i + 1; j < points.length; j++) {
        const a = points[i];
        const b = points[j];
        let dx = b.x - a.x;
        let dy = b.y - a.y;
        let distance = Math.hypot(dx, dy);
        const minimum = 8.4;
        if (distance < minimum) {
          if (distance < 0.01) {
            dx = Math.random() - 0.5;
            dy = Math.random() - 0.5;
            distance = Math.hypot(dx, dy) || 1;
          }
          const push = (minimum - distance) / 2;
          const ux = dx / distance;
          const uy = dy / distance;
          a.x -= ux * push;
          a.y -= uy * push;
          b.x += ux * push;
          b.y += uy * push;
        }
      }
    }
  }
  for (const point of points) {
    point.x = Math.max(3, Math.min(PITCH.width - 3, point.x));
    point.y = Math.max(3, Math.min(PITCH.height - 3, point.y));
  }
  return points;
}


// Greedy label placement: try the eight positions around the circle and keep the
// one that overlaps the fewest labels already placed. The middle of this network is
// crowded, so labels would otherwise sit on top of each other.
function placeLabel(point, radius, text, placed) {
  const width = text.length * 1.62;
  const height = 3.6;
  const gap = 1.5;
  const offsets = [];
  for (const distance of [gap, gap + 2.2]) {
    const box = radius + distance;
    offsets.push(
      [box, 0, "start"],
      [-box, 0, "end"],
      [0, -box, "middle"],
      [0, box + 1.2, "middle"],
      [box * 0.72, -box * 0.72, "start"],
      [-box * 0.72, -box * 0.72, "end"],
      [box * 0.72, box * 0.72 + 0.8, "start"],
      [-box * 0.72, box * 0.72 + 0.8, "end"]
    );
  }
  let best = null;
  for (const [dx, dy, anchor] of offsets) {
    const x = point.x + dx;
    const y = point.y + dy;
    const left = anchor === "start" ? x : anchor === "end" ? x - width : x - width / 2;
    const box = { left, right: left + width, top: y - height * 0.8, bottom: y + height * 0.2 };
    box.left = Math.max(0, box.left);
    box.right = Math.min(PITCH_WIDTH, box.right);
    box.top = Math.max(-4, box.top);
    box.bottom = Math.min(PITCH_HEIGHT + 2, box.bottom);
    let overlap = 0;
    for (const other of placed) {
      const w = Math.min(box.right, other.right) - Math.max(box.left, other.left);
      const h = Math.min(box.bottom, other.bottom) - Math.max(box.top, other.top);
      if (w > 0 && h > 0) overlap += w * h;
    }
    // prefer positions nearer the circle, and above/right over below/left
    overlap += Math.abs(dx) * 0.05 + Math.abs(dy) * 0.05;
    if (!best || overlap < best.overlap) best = { overlap, box, x, y, anchor };
  }
  return { x: best.x.toFixed(2), y: best.y.toFixed(2), anchor: best.anchor, box: best.box };
}

let nodePositions = new Map();

function renderPitch() {
  const svg = $("pitch");
  const parts = [];
  parts.push(`<rect class="turf" x="0" y="0" width="120" height="80" rx="1" />`);
  parts.push(`<rect class="pitch-line" x="0" y="0" width="120" height="80" />`);
  parts.push(`<line class="pitch-line" x1="60" y1="0" x2="60" y2="80" />`);
  parts.push(`<circle class="pitch-line" cx="60" cy="40" r="9.15" />`);
  parts.push(`<rect class="pitch-line" x="0" y="13.85" width="16.5" height="52.3" />`);
  parts.push(`<rect class="pitch-line" x="103.5" y="13.85" width="16.5" height="52.3" />`);
  parts.push(`<rect class="pitch-line" x="0" y="24.85" width="5.5" height="30.3" />`);
  parts.push(`<rect class="pitch-line" x="114.5" y="24.85" width="5.5" height="30.3" />`);
  parts.push(`<rect class="pitch-line" x="-2" y="34" width="2" height="12" />`);
  parts.push(`<rect class="pitch-line" x="120" y="34" width="2" height="12" />`);
  for (const x of [40, 80]) parts.push(`<line class="zone-line" x1="${x}" y1="0" x2="${x}" y2="80" />`);
  for (const y of [26.67, 53.33]) parts.push(`<line class="zone-line" x1="0" y1="${y}" x2="120" y2="${y}" />`);
  parts.push(`<text class="channel-label" x="1" y="12">L</text>`);
  parts.push(`<text class="channel-label" x="1" y="41">C</text>`);
  parts.push(`<text class="channel-label" x="1" y="70">R</text>`);

  const points = layoutNodes();
  nodePositions = new Map(points.map((p) => [p.name, p]));

  const selected = state.selected;
  const twin = state.twin;
  const focus = new Set();
  if (selected) {
    focus.add(selected);
    for (const e of state.edges) {
      if (e.source === selected) focus.add(e.target);
      if (e.target === selected) focus.add(e.source);
    }
  }

  const edgeMarkup = [];
  for (const edge of state.edges) {
    const a = nodePositions.get(edge.source);
    const b = nodePositions.get(edge.target);
    if (!a || !b) continue;
    const width = 0.28 + Math.min(1.5, edge.passes / 28);
    const opacity = 0.1 + Math.min(0.55, edge.passes / 120);
    let cls = "edge";
    if (selected) {
      if (edge.source === selected) cls += " hot";
      else if (twin && edge.source === twin) cls += " twin";
      else if (focus.has(edge.source) && focus.has(edge.target)) cls += " dim";
      else cls += " dim";
    }
    edgeMarkup.push(
      `<line class="${cls}" x1="${a.x.toFixed(2)}" y1="${a.y.toFixed(2)}" x2="${b.x.toFixed(2)}" y2="${b.y.toFixed(2)}" stroke-width="${width.toFixed(2)}" opacity="${opacity.toFixed(2)}"><title>${esc(edge.source)} → ${esc(edge.target)}: ${edge.passes} passes</title></line>`
    );
  }
  parts.push(edgeMarkup.join(""));

  // nodes are obstacles too, so a label never lands on top of another player
  const placed = points.map((point) => {
    const radius = 1.9 + Math.sqrt(point.passes) / 9;
    return { left: point.x - radius, right: point.x + radius, top: point.y - radius, bottom: point.y + radius };
  });
  for (const point of points) {
    const player = state.byName.get(point.name);
    const r = 1.9 + Math.sqrt(player.passes) / 9;
    const label = placeLabel(point, r, shortName(point.name), placed);
    placed.push(label.box);
    let cls = "node";
    if (selected === point.name) cls += " sel";
    else if (twin === point.name) cls += " buddy";
    else if (selected && !focus.has(point.name)) cls += " faded";
    const supply = state.supply.get(point.name);
    parts.push(
      `<g class="${cls}" data-name="${esc(point.name)}"><title>${esc(point.name)} · ${esc(player.position)} · ${player.passes} passes · ${supply ? pct(supply.share) : "—"} of supply</title>` +
        `<circle cx="${point.x.toFixed(2)}" cy="${point.y.toFixed(2)}" r="${r.toFixed(2)}" />` +
        `<text x="${label.x}" y="${label.y}" text-anchor="${label.anchor}">${esc(shortName(point.name))}</text></g>`
    );
  }

  svg.innerHTML = parts.join("");
  svg.querySelectorAll(".node").forEach((element) => {
    element.addEventListener("click", () => selectPlayer(element.getAttribute("data-name")));
  });
  $("pitch-hint").textContent = selected
    ? "Green links leave the selected player. Blue dashed links leave his stand-in."
    : "Click a player to ask what he carries.";
}

/* ------------------------------------------------------------------ board */

function renderBoard() {
  const ranked = [...state.players]
    .map((p) => ({ player: p, supply: state.supply.get(p.name) }))
    .filter((row) => row.supply && row.supply.share > 0.4)
    .sort((a, b) => b.supply.share - a.supply.share)
    .slice(0, 6);
  const max = ranked.length ? ranked[0].supply.share : 1;
  $("board").innerHTML = ranked
    .map(
      ({ player, supply }) => `<li data-name="${esc(player.name)}">
        <div class="who">${esc(player.name)}<small>${esc(player.position)} · ${player.passes} passes</small></div>
        <div class="pct">${pct(supply.share)}</div>
        <div class="bar"><i style="width:${Math.max(4, (supply.share / max) * 100)}%"></i></div>
      </li>`
    )
    .join("");
  $("board").querySelectorAll("li").forEach((element) => {
    element.addEventListener("click", () => selectPlayer(element.getAttribute("data-name")));
  });
}

/* ------------------------------------------------------------------ panel */

function selectPlayer(name, options = {}) {
  state.selected = name;
  if (!options.keepTwin) state.twin = null;
  $("panel-intro").hidden = true;
  $("panel-player").hidden = false;
  renderPitch();
  renderPlayer();
}

function renderPlayer() {
  const player = state.byName.get(state.selected);
  if (!player) return;
  const supply = state.supply.get(state.selected);

  $("p-name").textContent = player.name;
  $("p-sub").textContent = `${player.position} · ${player.role} · ${player.minutes} minutes in ${player.appearances} matches`;

  $("p-stats").innerHTML = [
    ["passes", player.passes],
    ["received", player.receives],
    ["progressive", player.progressive],
    ["shot assists", player.shotAssists],
  ]
    .map(([label, value]) => `<div class="stat"><b>${value}</b><span>${label}</span></div>`)
    .join("");

  $("p-supply").textContent = pct(supply.share);
  $("p-supply-bar").style.width = `${Math.min(100, supply.share * 2.2)}%`;
  $("p-supply-note").textContent = `Defence → forward supply: ${supply.withPlayer} with him, ${supply.without} without his links. Capacity = pass counts over the tournament.`;

  renderTwins();
  renderCompare();
  $("p-cypher").textContent = `${CYPHER.twins}\n\n// supply: max-flow over :PASSED_TO (capacities = r.passes)\n// from ${state.sources.length} defensive players to ${state.sinks.length} forwards, re-run with his links cut`;
}

async function twinCandidates(player) {
  let rows = [];
  try {
    const result = await query(CYPHER.twins, { name: player.name, k: Math.max(8, state.players.length) });
    rows = result.rows;
  } catch (error) {
    console.warn("vector index unavailable, falling back to cosine in the page:", error.message);
    rows = state.players.filter((p) => p.role === player.role && p.name !== player.name).map((p) => ({ name: p.name }));
  }
  return rows
    .map((row) => {
      const candidate = state.byName.get(row.name);
      if (!candidate || !candidate.passes) return null; // no passes, no place in the network
      const style = cosine(player.style, candidate.style);
      const shared = jaccard(player.name, candidate.name);
      const coverage = linkCoverage(player.name, candidate.name);
      const fit = 0.5 * style + 0.3 * shared + 0.2 * coverage;
      return { player: candidate, style, shared, coverage, fit };
    })
    .filter(Boolean)
    .sort((a, b) => b.fit - a.fit)
    .slice(0, 5);
}

async function renderTwins() {
  const player = state.byName.get(state.selected);
  $("twins").innerHTML = `<li class="loading">ranking stand-ins…</li>`;
  const ranked = await twinCandidates(player);
  if (state.selected !== player.name) return;
  if (!ranked.length) {
    $("twins").innerHTML = `<li class="hint">No player shares his role in this squad.</li>`;
    return;
  }
  $("twins").innerHTML = ranked
    .map(
      (row) => `<li data-name="${esc(row.player.name)}" class="${state.twin === row.player.name ? "on" : ""}">
        <div class="who">${esc(row.player.name)}<small>${esc(row.player.position)} · ${row.player.minutes} min</small></div>
        <div class="fit">${(row.fit * 100).toFixed(0)}</div>
        <div class="parts"><span>style ${row.style.toFixed(2)}</span><span>shared links ${row.shared.toFixed(2)}</span><span>covers ${(row.coverage * 100).toFixed(0)}%</span></div>
      </li>`
    )
    .join("");
  $("twins").querySelectorAll("li[data-name]").forEach((element) => {
    element.addEventListener("click", () => {
      const name = element.getAttribute("data-name");
      state.twin = state.twin === name ? null : name;
      renderPitch();
      renderTwins();
      renderCompare();
    });
  });
}

function renderCompare() {
  const box = $("compare");
  if (!state.twin) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  const player = state.byName.get(state.selected);
  const twin = state.byName.get(state.twin);
  const coverage = linkCoverage(player.name, twin.name);
  const out = outEdges(player.name).sort((a, b) => b.passes - a.passes);
  const shared = out.filter((edge) => state.edges.some((x) => x.source === twin.name && x.target === edge.target)).length;

  const shares = out
    .map((edge) => {
      const others = passesTo(edge.target, player.name);
      return { target: edge.target, his: edge.passes, others, share: edge.passes / (edge.passes + others || 1) };
    })
    .sort((a, b) => b.share - a.share || b.his - a.his);
  const main = shares.filter((row) => row.share >= 0.25).length;

  $("compare-title").textContent = `${twin.name} in place of ${player.name}`;
  $("compare-summary").innerHTML = `${esc(twin.name)} already sends the ball to <b>${shared} of ${out.length}</b> targets ${esc(player.name)} looks for, and takes <b>${(coverage * 100).toFixed(0)}%</b> of his outgoing pass volume. ${esc(player.name)} is the main supplier for <b>${main}</b> of ${out.length} of them.`;

  const top = shares.filter((row) => row.share >= 0.15).slice(0, 5);
  $("compare-links").innerHTML = top.length
    ? top
        .map(
          (row) =>
            `<li><b>→ ${esc(row.target)}</b><span>${row.his} of ${row.his + row.others} passes in (${(row.share * 100).toFixed(0)}%)</span></li>`
        )
        .join("")
    : `<li class="hint">His load is shared — no target depends on him more than on the rest of the squad.</li>`;
}

function clearSelection() {
  state.selected = null;
  state.twin = null;
  $("panel-player").hidden = true;
  $("panel-intro").hidden = false;
  renderPitch();
}

/* ---------------------------------------------------------------- console */

const PRESETS = [
  {
    label: "Top passers",
    statement: `MATCH (p:Player)
RETURN p.name AS player, p.position AS position, p.passes AS passes, p.progressive AS progressive
ORDER BY passes DESC LIMIT 8`,
    params: {},
  },
  {
    label: "Vector index: style neighbours",
    statement: `MATCH (p:Player {name: 'In-Beom Hwang'})
CALL db.index.vector.queryNodes('player_style', 5, p.style) YIELD node, score
RETURN node.name AS player, node.position AS position, round(score, 3) AS score
ORDER BY score DESC`,
    params: {},
  },
  {
    label: "Links only one player holds",
    statement: `MATCH (p:Player {name: 'Heung-Min Son'})-[r:PASSED_TO]->(target:Player)
OPTIONAL MATCH (other:Player)-[o:PASSED_TO]->(target)
WHERE other.name <> p.name
WITH target, r.passes AS his, coalesce(sum(o.passes), 0) AS others
RETURN target.name AS target, his, others, round(toFloat(his) / (his + others), 2) AS share
ORDER BY his DESC LIMIT 8`,
    params: {},
  },
  {
    label: "Zone profile",
    statement: `MATCH (p:Player {name: 'In-Beom Hwang'})-[r:OPERATED_IN]->(z:Zone)
RETURN z.name AS zone, r.made AS made, r.received AS received
ORDER BY zone`,
    params: {},
  },
  {
    label: "The graph itself",
    statement: `MATCH (n) RETURN labels(n)[0] AS label, count(*) AS nodes ORDER BY nodes DESC`,
    params: {},
  },
];

function renderPresets() {
  $("presets").innerHTML = PRESETS.map((preset, index) => `<button data-index="${index}">${esc(preset.label)}</button>`).join("");
  $("presets").querySelectorAll("button").forEach((button) => {
    button.addEventListener("click", () => {
      const preset = PRESETS[Number(button.getAttribute("data-index"))];
      $("cypher-input").value = preset.statement;
      $("params-input").value = JSON.stringify(preset.params);
      runConsole();
    });
  });
  $("cypher-input").value = PRESETS[0].statement;
}

function renderRows(columns, rows) {
  if (!rows.length) return `<div class="empty">No rows.</div>`;
  const head = columns.map((column) => `<th>${esc(column)}</th>`).join("");
  const body = rows
    .map(
      (row) =>
        `<tr>${columns
          .map((column) => {
            const value = row[column];
            const text = typeof value === "object" && value !== null ? JSON.stringify(value) : String(value ?? "");
            return `<td>${esc(text)}</td>`;
          })
          .join("")}</tr>`
    )
    .join("");
  return `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

async function runConsole() {
  const status = $("console-status");
  const result = $("console-result");
  status.className = "status";
  status.textContent = "running…";
  let params = {};
  try {
    const raw = $("params-input").value.trim();
    params = raw ? JSON.parse(raw) : {};
  } catch (error) {
    status.className = "status err";
    status.textContent = "parameters are not valid JSON";
    return;
  }
  const started = performance.now();
  try {
    const data = await query($("cypher-input").value, params);
    const elapsed = (performance.now() - started).toFixed(0);
    status.textContent = `${data.rows.length} rows · ${elapsed} ms`;
    result.innerHTML = renderRows(data.columns, data.rows);
  } catch (error) {
    status.className = "status err";
    status.textContent = "engine error";
    result.innerHTML = `<div class="error-box">${esc(error.message)}</div>`;
  }
}

/* ------------------------------------------------------------------- tabs */

function initTabs() {
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((other) => other.classList.toggle("active", other === tab));
      const view = tab.getAttribute("data-view");
      for (const section of document.querySelectorAll(".view")) {
        section.hidden = section.id !== `view-${view}`;
      }
    });
  });
}

/* ------------------------------------------------------------------- init */

initTabs();
renderPresets();
$("run").addEventListener("click", runConsole);
$("cypher-input").addEventListener("keydown", (event) => {
  if ((event.metaKey || event.ctrlKey) && event.key === "Enter") runConsole();
});
$("p-clear").addEventListener("click", clearSelection);
$("p-clear2").addEventListener("click", clearSelection);

boot();
