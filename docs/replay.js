'use strict';

const byId = (id) => document.getElementById(id);
const collection = byId('collection');
const scenarioSelect = byId('scenario');
const methodSelect = byId('method');
const slider = byId('tick');
const canvas = byId('map');
const ctx = canvas.getContext('2d');
const playButton = byId('play');

let replay;
let scenario;
let walls;
let exits;
let tick = 0;
let timer;

const methodsShown = () => replay.methods.filter(
  ({ id }) => methodSelect.value === 'all' || id === methodSelect.value
);
const lastTick = () => Math.max(...methodsShown().map(
  ({ id }) => scenario.runs[id].frames.length - 1
));

function reached(time) {
  return time >= 0 && tick >= time;
}

function cellStyle(cell) {
  if (walls.has(cell)) return ['#304357', ''];
  if (reached(scenario.fire_tick[cell])) return ['#ca695a', ''];
  if (exits.has(cell)) return ['#a8dfbb', 'E'];
  if (cell === scenario.blockage.cell && reached(scenario.blockage.tick)) {
    return ['#b799e0', '×'];
  }
  if (reached(scenario.heavy_smoke_tick[cell])) return ['#ae927c', ''];
  if (reached(scenario.light_smoke_tick[cell])) return ['#d6c5a9', ''];
  return ['#eef2f3', ''];
}

function makeLabel(text, x, y, size, color) {
  ctx.font = `700 ${size}px system-ui`;
  ctx.fillStyle = color;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(text, x, y);
}

function drawMap(methods) {
  const [rows, columns] = scenario.grid;
  const width = canvas.width / columns;
  const height = canvas.height / rows;
  for (let cell = 0; cell < rows * columns; cell += 1) {
    const [color, label] = cellStyle(cell);
    const x = cell % columns * width;
    const y = Math.floor(cell / columns) * height;
    ctx.fillStyle = '#d8e0e3';
    ctx.fillRect(x, y, width, height);
    ctx.fillStyle = color;
    ctx.fillRect(x, y, width - 1, height - 1);
    if (label) makeLabel(label, x + width / 2, y + height / 2, 15, '#1b3743');
  }

  const positions = new Map();
  for (const method of methods) {
    const frames = scenario.runs[method.id].frames;
    const current = frames[Math.min(tick, frames.length - 1)];
    const position = current.x * columns + current.y;
    if (!positions.has(position)) positions.set(position, []);
    positions.get(position).push(method);

    ctx.beginPath();
    ctx.strokeStyle = method.color;
    ctx.globalAlpha = 0.75;
    ctx.lineWidth = 3;
    for (let index = 0; index <= current.tick; index += 1) {
      const frame = frames[index];
      const x = (frame.y + 0.5) * width;
      const y = (frame.x + 0.5) * height;
      if (index === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.stroke();
    ctx.globalAlpha = 1;
  }

  for (const [position, group] of positions) {
    for (const [index, method] of group.entries()) {
      const shared = group.length > 1;
      const x = (position % columns + (shared ? 0.27 + 0.46 * (index % 2) : 0.5)) * width;
      const y = (Math.floor(position / columns) + (shared ? 0.27 + 0.46 * Math.floor(index / 2) : 0.5)) * height;
      ctx.beginPath();
      ctx.fillStyle = '#132837';
      ctx.strokeStyle = method.color;
      ctx.lineWidth = 2;
      ctx.arc(x, y, shared ? 7 : 12, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      makeLabel(method.icon, x, y, shared ? 9 : 14, '#fff');
    }
  }
}

function metricsText(frames, current) {
  const visited = new Set([`${frames[0].x},${frames[0].y}`]);
  let invalid = 0;
  let revisits = 0;
  let smoke = 0;
  for (let i = 1; i <= current.tick; i += 1) {
    const [previous, frame] = [frames[i - 1], frames[i]];
    const cell = `${frame.x},${frame.y}`;
    if (previous.x === frame.x && previous.y === frame.y) invalid += 1;
    else {
      if (visited.has(cell)) revisits += 1;
      visited.add(cell);
    }
    if (frame.exposure > previous.exposure) smoke += 1;
  }
  return `Reward ${current.reward.toFixed(2)} · Invalid moves ${invalid} · Revisits ${revisits} · Smoke ticks ${smoke}`;
}

function element(tag, value) {
  const node = document.createElement(tag);
  node.textContent = value;
  return node;
}

function drawCards(methods) {
  const cards = methods.map((method) => {
    const { frames, terminal } = scenario.runs[method.id];
    const frame = frames[Math.min(tick, frames.length - 1)];
    const card = document.createElement('article');
    card.className = 'panel agent';
    card.style.setProperty('--agent', method.color);
    card.append(
      element('h3', method.label),
      element('p', `${frame.outcome} · Tick ${frame.tick} · Cell (${frame.x}, ${frame.y}) · ${frame.action} · Exposure ${frame.exposure}`),
      element('p', `Recorded outcome: ${terminal.outcome} at tick ${terminal.tick}`)
    );
    if (byId('metrics').checked) card.append(element('p', metricsText(frames, frame)));
    return card;
  });
  byId('cards').replaceChildren(...cards);
}

function render() {
  const end = lastTick();
  const methods = methodsShown();
  slider.max = end;
  slider.value = tick;
  byId('tick-label').textContent = `Tick ${tick} / ${end}`;
  byId('previous').disabled = tick === 0;
  byId('next').disabled = tick >= end;
  const closure = scenario.blockage;
  byId('closure').textContent = closure.tick < 0 ? '' :
    `Corridor ${reached(closure.tick) ? 'closed at' : 'closes at'} tick ${closure.tick}.`;
  playButton.textContent = timer === undefined ? 'Play' : 'Pause';
  drawMap(methods);
  drawCards(methods);
}

function pause() {
  clearInterval(timer);
  timer = undefined;
}

function seek(value) {
  pause();
  tick = Math.max(0, Math.min(value, lastTick()));
  render();
}

function play() {
  if (tick >= lastTick()) tick = 0;
  timer = setInterval(() => {
    tick += 1;
    if (tick >= lastTick()) pause();
    render();
  }, 260 / Number(byId('speed').value));
  render();
}

function loadScenario() {
  scenario = replay.scenarios.find(({ id }) => id === scenarioSelect.value);
  walls = new Set(scenario.walls);
  exits = new Set(scenario.exits);
  byId('map-name').textContent = scenario.map_name;
  byId('scenario-info').textContent = `${scenario.issue_label} · Held-out scenario #${scenario.scenario_index} · Training seed ${scenario.training_seed}`;
  seek(0);
}

function loadCollection() {
  const scenarios = replay.scenarios.filter((item) => item.collection === collection.value);
  scenarioSelect.replaceChildren(...scenarios.map(({ label, id }) => new Option(label, id)));
  const demo = scenarios.find(({ id }) => id === 'PartB-demo/0::combined');
  if (demo) scenarioSelect.value = demo.id;
  loadScenario();
}

function showEvidence({ items, source_notebook }) {
  const evidence = items.escape_rate;
  byId('denominator').textContent = evidence.denominator.text;
  byId('source').textContent = `${source_notebook} · Section ${evidence.section} · Cell ${evidence.cell}`;
  const head = document.createElement('thead');
  const headers = document.createElement('tr');
  for (const label of ['Method', 'Part A escape', 'Part B escape', 'Part B fire', 'Part B timeout']) {
    const cell = element('th', label);
    cell.scope = 'col';
    headers.append(cell);
  }
  head.append(headers);
  const body = document.createElement('tbody');
  for (const [name, phases] of Object.entries(evidence.by_agent)) {
    const before = phases['Part A'];
    const after = phases['Part B'];
    const row = document.createElement('tr');
    const label = element('th', name);
    label.scope = 'row';
    row.append(label);
    for (const value of [before.success_pct, after.success_pct, after.fire_pct, after.timeout_pct]) {
      row.append(element('td', `${value.toFixed(2)}%`));
    }
    body.append(row);
  }
  byId('results').append(head, body);
  byId('evidence').hidden = false;
}

async function readJson(filename) {
  const response = await fetch(`./data/${filename}`);
  if (!response.ok) throw new Error(`HTTP ${response.status} while loading ${filename}`);
  return response.json();
}

async function start() {
  replay = await readJson('replays.json');
  collection.replaceChildren(...Object.entries(replay.collections).map(
    ([id, value]) => new Option(value.label, id)
  ));
  collection.value = 'PartB-demo';
  methodSelect.replaceChildren(new Option('All four agents', 'all'), ...replay.methods.map(
    ({ id, label }) => new Option(label, id)
  ));
  collection.addEventListener('change', loadCollection);
  scenarioSelect.addEventListener('change', loadScenario);
  methodSelect.addEventListener('change', () => seek(tick));
  slider.addEventListener('input', () => seek(Number(slider.value)));
  byId('metrics').addEventListener('change', render);
  byId('restart').addEventListener('click', () => seek(0));
  byId('previous').addEventListener('click', () => seek(tick - 1));
  byId('next').addEventListener('click', () => seek(tick + 1));
  byId('speed').addEventListener('change', () => {
    if (timer !== undefined) {
      pause();
      play();
    }
  });
  playButton.addEventListener('click', () => {
    if (timer === undefined) play();
    else {
      pause();
      render();
    }
  });
  loadCollection();
  byId('viewer').hidden = false;
  byId('status').hidden = true;
  showEvidence(await readJson('results_v12.json'));
}

start().catch((error) => {
  console.error(error);
  byId('status').textContent = 'Some project data could not load. Refresh to try again.';
  byId('status').hidden = false;
});
