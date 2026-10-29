/* Pixel office canvas engine: rooms, A* waypoint routes, sprites and handoffs. */
import {
  AGENT_STYLES,
  STATE_COLORS,
  drawCharacter,
  drawRing,
  drawSpark,
  drawSpeechBubble,
  drawStateEmote,
  drawZzz,
} from './sprites.js';

const W = 480;
const H = 270;
const COLORS = {
  bg: '#1C1B21',
  wall: '#2B2A33',
  wallTop: '#383641',
  floor: '#4A4038',
  floorAlt: '#51463C',
  corridor: '#302D34',
  corridorAlt: '#38343C',
  cream: '#F5E6CA',
  paper: '#F7F0DF',
  accent: '#D97757',
  gold: '#E9B44C',
  green: '#5B8C5A',
  blue: '#6CA6C1',
  red: '#B5483A',
  violet: '#7A6E9E',
  ink: '#1F1E1D',
  white: '#FFFFFF',
};

export const ROOMS = [
  { id: 'manager_cabin', label: 'MANAGER', agent: 'manager', rect: [8, 34, 110, 66], door: [63, 100], desk: [62, 79], prop: 'manager' },
  { id: 'reception', label: 'RECEPTION', agent: 'intake_clerk', rect: [126, 34, 110, 66], door: [181, 100], desk: [180, 80], prop: 'reception' },
  { id: 'records_desk', label: 'RECORDS', agent: 'sheet_builder', rect: [244, 34, 110, 66], door: [299, 100], desk: [298, 79], prop: 'records' },
  { id: 'security_room', label: 'SECURITY', agent: 'watchdog', rect: [362, 34, 110, 66], door: [417, 100], desk: [416, 79], prop: 'security' },
  { id: 'portal_gate', label: 'PORTAL GATE', agent: 'gatekeeper', rect: [8, 112, 110, 66], door: [63, 178], desk: [74, 157], prop: 'portal' },
  { id: 'front_office', label: 'FRONT OFFICE', agent: 'desk_assistant', rect: [126, 112, 110, 66], door: [181, 178], desk: [180, 158], prop: 'front' },
  { id: 'tracking_room', label: 'TRACKING ROOM', agent: 'tracker', rect: [244, 112, 110, 66], door: [299, 178], desk: [298, 157], prop: 'tracking' },
  { id: 'download_bay', label: 'DOWNLOAD BAY', agent: 'courier', rect: [362, 112, 110, 66], door: [417, 178], desk: [416, 157], prop: 'download' },
  { id: 'finishing_studio', label: 'FINISHING', agent: 'formatter', rect: [8, 190, 146, 66], door: [81, 190], desk: [80, 239], prop: 'finishing', doorTop: true },
  { id: 'qa_desk', label: 'QA DESK', agent: 'inspector', rect: [162, 190, 116, 66], door: [220, 190], desk: [220, 239], prop: 'qa', doorTop: true },
  { id: 'outbox', label: 'OUTBOX', agent: 'dispatcher', rect: [286, 190, 186, 66], door: [379, 190], desk: [379, 239], prop: 'outbox', doorTop: true },
];

const AGENT_ROOM = Object.fromEntries(ROOMS.map((room) => [room.agent, room.id]));
const ROOM_BY_ID = Object.fromEntries(ROOMS.map((room) => [room.id, room]));
const AGENT_NAMES = {
  manager: 'Manager', intake_clerk: 'Intake Clerk', sheet_builder: 'Sheet Builder',
  gatekeeper: 'Gatekeeper', desk_assistant: 'Desk Assistant', tracker: 'Tracker',
  courier: 'Courier', formatter: 'Formatter', inspector: 'Inspector',
  dispatcher: 'Dispatcher', watchdog: 'Watchdog',
};

function roomCenter(room) {
  return [room.rect[0] + room.rect[2] / 2, room.rect[1] + room.rect[3] / 2];
}

function distance(a, b) {
  return Math.hypot(a[0] - b[0], a[1] - b[1]);
}

/* ---- A* over the corridor waypoint graph ---- */
function corridorNodes() {
  const xs = [4, 63, 181, 299, 417, 476];
  const nodes = new Map();
  for (const y of [106, 184]) {
    xs.forEach((x) => nodes.set(`c:${x}:${y}`, [x, y]));
  }
  const edges = new Map();
  const connect = (a, b) => {
    if (!edges.has(a)) edges.set(a, []);
    if (!edges.has(b)) edges.set(b, []);
    edges.get(a).push(b);
    edges.get(b).push(a);
  };
  for (const y of [106, 184]) {
    for (let i = 0; i < xs.length - 1; i += 1) connect(`c:${xs[i]}:${y}`, `c:${xs[i + 1]}:${y}`);
    connect(`c:4:${y}`, `c:4:${y === 106 ? 184 : 106}`);
    connect(`c:476:${y}`, `c:476:${y === 106 ? 184 : 106}`);
  }
  return { nodes, edges };
}

const CORRIDOR = corridorNodes();

function nearestCorridor(roomId) {
  const room = ROOM_BY_ID[roomId];
  if (!room) return null;
  const x = room.door[0];
  const y = room.rect[1] < 100 ? 106 : 184;
  return `c:${x}:${y}`;
}

function doorPath(fromRoom, toRoom) {
  if (!ROOM_BY_ID[fromRoom] || !ROOM_BY_ID[toRoom]) return [];
  const start = nearestCorridor(fromRoom);
  const goal = nearestCorridor(toRoom);
  if (!start || !goal) return [];
  if (start === goal) return [ROOM_BY_ID[fromRoom].door, ROOM_BY_ID[toRoom].door];
  const open = new Set([start]);
  const came = new Map();
  const g = new Map([[start, 0]]);
  const f = new Map([[start, distance(CORRIDOR.nodes.get(start), CORRIDOR.nodes.get(goal))]]);
  while (open.size) {
    let current = null;
    let best = Infinity;
    for (const node of open) {
      const score = f.get(node) ?? Infinity;
      if (score < best) { best = score; current = node; }
    }
    if (!current) break;
    if (current === goal) {
      const nodes = [current];
      while (came.has(current)) {
        current = came.get(current);
        nodes.unshift(current);
      }
      return [ROOM_BY_ID[fromRoom].door, ...nodes.map((n) => CORRIDOR.nodes.get(n)), ROOM_BY_ID[toRoom].door];
    }
    open.delete(current);
    const currentPoint = CORRIDOR.nodes.get(current);
    for (const neighbor of CORRIDOR.edges.get(current) || []) {
      const tentative = (g.get(current) ?? Infinity) + distance(currentPoint, CORRIDOR.nodes.get(neighbor));
      if (tentative < (g.get(neighbor) ?? Infinity)) {
        came.set(neighbor, current);
        g.set(neighbor, tentative);
        f.set(neighbor, tentative + distance(CORRIDOR.nodes.get(neighbor), CORRIDOR.nodes.get(goal)));
        open.add(neighbor);
      }
    }
  }
  return [ROOM_BY_ID[fromRoom].door, ROOM_BY_ID[toRoom].door];
}

function routeFor(fromRoom, toRoom) {
  if (!fromRoom || !toRoom || fromRoom === toRoom) {
    const room = ROOM_BY_ID[toRoom] || ROOM_BY_ID[fromRoom];
    return room ? [room.desk] : [];
  }
  const from = ROOM_BY_ID[fromRoom];
  const to = ROOM_BY_ID[toRoom];
  const path = [from.desk, ...doorPath(fromRoom, toRoom), to.desk];
  const deduped = [];
  for (const point of path) {
    if (!deduped.length || distance(deduped[deduped.length - 1], point) > 0.5) deduped.push(point);
  }
  return deduped;
}

export class OfficeEngine {
  constructor({ onAgentClick, onRoomClick, onHover } = {}) {
    this.canvas = document.createElement('canvas');
    this.canvas.className = 'office-canvas';
    this.canvas.setAttribute('role', 'img');
    this.canvas.setAttribute('aria-label', 'Animated pixel-art office showing eleven agents working');
    this.ctx = this.canvas.getContext('2d');
    this.ctx.imageSmoothingEnabled = false;
    this.host = null;
    this.resizeObserver = null;
    this.dpr = 1;
    this.scale = 2;
    this.run = null;
    this.speed = 1;
    this.demo = false;
    this.spotlight = true;
    this.follow = true;
    this.activeAgent = null;
    this.activeRoom = null;
    this.agents = {};
    this.events = [];
    this.handoffs = [];
    this.companies = [];
    this.completed = false;
    this.idle = true;
    this.zoomRoom = null;
    this.camera = { x: 0, y: 0, zoom: 1, targetX: 0, targetY: 0, targetZoom: 1 };
    this.lastFrame = 0;
    this.time = 0;
    this.frameHandle = null;
    this.hovered = null;
    this.onAgentClick = onAgentClick;
    this.onRoomClick = onRoomClick;
    this.onHover = onHover;
    this._resize = this._resize.bind(this);
    this._loop = this._loop.bind(this);
    this.canvas.addEventListener('click', (event) => this._click(event));
    this.canvas.addEventListener('mousemove', (event) => this._move(event));
    this.canvas.addEventListener('mouseleave', () => {
      this.hovered = null;
      this.onHover?.(null, null);
    });
    for (let i = 0; i < 60; i += 1) this._spawnSpark();
    this.sparkles = [];
    this._initAgents();
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) this._stopLoop();
      else this._startLoop();
    });
  }

  _initAgents() {
    for (const room of ROOMS) {
      this.agents[room.agent] = {
        id: room.agent,
        name: AGENT_NAMES[room.agent],
        room: room.id,
        x: room.desk[0],
        y: room.desk[1],
        path: [],
        pathIndex: 0,
        state: 'idle',
        direction: 'down',
        frame: 0,
        animClock: 0,
        speech: '',
        speechUntil: 0,
        stateUntil: 0,
        pendingState: null,
        lastEvent: 'Waiting for a run',
        events: [],
        blink: Math.random() * 5,
      };
    }
  }

  attach(host) {
    if (!host || this.host === host) return;
    this.host = host;
    host.innerHTML = '';
    host.appendChild(this.canvas);
    if (this.resizeObserver) this.resizeObserver.disconnect();
    this.resizeObserver = new ResizeObserver(() => this._resize());
    this.resizeObserver.observe(host);
    this._resize();
    this._startLoop();
  }

  _resize() {
    if (!this.host) return;
    const rect = this.host.getBoundingClientRect();
    const availableW = Math.max(280, rect.width);
    // Integer scaling only: the canvas is exactly 480x270 logical pixels.
    // Height follows the chosen integer scale so the host never clips it.
    let scale = Math.floor(availableW / W);
    scale = Math.max(1, Math.min(3, scale));
    this.scale = scale;
    this.dpr = Math.max(1, Math.min(2, window.devicePixelRatio || 1));
    this.canvas.width = Math.round(W * scale * this.dpr);
    this.canvas.height = Math.round(H * scale * this.dpr);
    this.canvas.style.width = `${W * scale}px`;
    this.canvas.style.height = `${H * scale}px`;
    this.ctx = this.canvas.getContext('2d');
    this.ctx.imageSmoothingEnabled = false;
  }

  setSpeed(speed) { this.speed = Number(speed) || 1; }
  setDemo(on) { this.demo = Boolean(on); }
  setSpotlight(on) { this.spotlight = Boolean(on); }
  setFollow(on) { this.follow = Boolean(on); }
  resetCamera() { this.zoomRoom = null; this.camera.targetZoom = 1; this.camera.targetX = 0; this.camera.targetY = 0; }
  focusRoom(roomId) {
    if (!roomId || this.zoomRoom === roomId) {
      this.resetCamera();
      return;
    }
    const room = ROOM_BY_ID[roomId];
    if (!room) return;
    this.zoomRoom = roomId;
    const [cx, cy] = roomCenter(room);
    this.camera.targetZoom = 2;
    this.camera.targetX = (W / 2 - cx) * (this.camera.targetZoom - 1);
    this.camera.targetY = (H / 2 - cy) * (this.camera.targetZoom - 1);
  }

  setRun(run) {
    const previousStatus = this.run?.status;
    this.run = run;
    this.idle = !run || ['idle', 'completed', 'completed_with_warnings', 'failed', 'cancelled'].includes(run.status);
    this.completed = Boolean(run && ['completed', 'completed_with_warnings'].includes(run.status));
    this.companies = run?.companies || [];
    if (run?.agents) {
      for (const [id, info] of Object.entries(run.agents)) {
        const visual = this.agents[id];
        if (!visual) continue;
        this._applyState(id, info.state || 'idle', info.task || '', false);
      }
    }
    if (this.completed && previousStatus !== run?.status) {
      for (const visual of Object.values(this.agents)) {
        visual.state = 'success';
        visual.speech = 'All done';
        visual.speechUntil = this.time + 3400;
        this._spawnSparkle(visual.x, visual.y - 8);
      }
    }
    if (run?.status === 'completed_with_warnings' || run?.status === 'failed') {
      this.activeAgent = 'manager';
      this.activeRoom = 'manager_cabin';
    }
  }

  applyEvent(event) {
    if (!event) return;
    this.events.push(event);
    if (this.events.length > 80) this.events.shift();
    const agentId = event.to_agent || event.agent;
    if (agentId && this.agents[agentId]) {
      const visual = this.agents[agentId];
      visual.events.unshift(event);
      if (visual.events.length > 3) visual.events.pop();
      if (event.task) visual.lastEvent = event.task;
    }
    if (event.type === 'handoff' && event.from_agent && event.to_agent) {
      try {
        this._startHandoff(event.from_agent, event.to_agent, event.payload?.file || event.company || 'work', event);
      } catch (error) {
        console.warn('Handoff animation skipped:', error);
      }
      this.activeAgent = event.to_agent;
      this.activeRoom = AGENT_ROOM[event.to_agent] || null;
      return;
    }
    if (event.type === 'file_ready') {
      const room = ROOM_BY_ID.outbox;
      this._spawnSparkle(room.desk[0], room.desk[1] - 10);
    }
    if (event.type === 'company_progress' || event.type === 'queue_update') {
      this.companies = event.payload?.companies || this.companies;
      // Queue bookkeeping is not an agent action; keep the visual focus on the
      // agent that is actually working.
      return;
    }
    if (event.type === 'preview_updated' || event.type === 'eta_update') return;
    if (event.type === 'step_changed') {
      const company = event.company;
      if (company) {
        const active = this.companies.find((c) => c.name === company);
        if (active) this.activeCompany = active.name;
      }
    }
    if (agentId && this.agents[agentId]) {
      this.activeAgent = agentId;
      this.activeRoom = AGENT_ROOM[agentId] || null;
      const state = event.state || (event.type === 'error' ? 'error' : event.type === 'warning' ? 'warning' : 'working');
      if (event.type === 'step_changed' && event.state === 'working' && agentId === 'manager') {
        // Manager walk is only visual; don't uproot every agent.
      }
      this._applyState(agentId, state, event.task || event.plain_english || '', true);
    }
  }

  _applyState(agentId, state, task, withHold = true) {
    const visual = this.agents[agentId];
    if (!visual) return;
    const normalized = state === 'warning' ? 'warning' : state === 'error' ? 'error' : state;
    if (this.demo && withHold && visual.state !== normalized && visual.stateUntil > this.time) {
      visual.pendingState = { state: normalized, task };
      return;
    }
    visual.state = normalized;
    visual.stateUntil = this.time + (this.demo ? 600 : 0);
    visual.pendingState = null;
    if (task) {
      visual.speech = String(task).slice(0, 28);
      visual.speechUntil = this.time + Math.max(2300, String(task).length * 90);
    }
    if (normalized === 'success' || normalized === 'warning' || normalized === 'error') {
      this._spawnSparkle(visual.x, visual.y - 10);
    }
    if (normalized === 'working' || normalized === 'thinking' || normalized === 'idle') {
      this._walkTo(visual, visual.room, normalized);
    } else if (normalized === 'waiting_human') {
      if (agentId === 'gatekeeper') {
        visual.path = [[74, 157], [72, 164], [48, 160]];
        visual.pathIndex = 0;
        visual.direction = 'left';
      } else {
        this._walkTo(visual, visual.room, normalized);
      }
    } else if (normalized === 'walking') {
      // A handoff event moves only the visual; keep the agent at its desk unless
      // an explicit route was queued by _startHandoff.
    }
  }

  _walkTo(visual, targetRoom, state) {
    if (!targetRoom) return;
    if (visual.room === targetRoom && distance([visual.x, visual.y], ROOM_BY_ID[targetRoom].desk) < 1) {
      visual.targetState = state;
      return;
    }
    const points = routeFor(visual.room, targetRoom);
    visual.path = [[visual.x, visual.y], ...points];
    visual.pathIndex = 1;
    visual.room = targetRoom;
    visual.targetState = state;
  }

  _startHandoff(fromAgent, toAgent, label, event) {
    const fromRoom = AGENT_ROOM[fromAgent];
    const toRoom = AGENT_ROOM[toAgent];
    if (!fromRoom || !toRoom) return;
    const points = routeFor(fromRoom, toRoom);
    this.handoffs.push({
      fromAgent, toAgent, label: String(label).slice(0, 20),
      points, index: 1, x: points[0][0], y: points[0][1],
      color: event.type === 'file_ready' ? COLORS.green : COLORS.gold,
      age: 0,
      kind: /download|raw/i.test(String(label)) ? 'box' : /final|tracked|sheet/i.test(String(label)) ? 'paper' : 'paper',
    });
    if (this.handoffs.length > 4) this.handoffs.shift();
    const receiver = this.agents[toAgent];
    if (receiver) {
      receiver.speech = label;
      receiver.speechUntil = this.time + 1900;
    }
    this._spawnSparkle(points[0][0], points[0][1] - 8);
  }

  _spawnSpark() {
    // Precompute nothing; sparks are spawned on events so the idle office stays calm.
  }

  _spawnSparkle(x, y) {
    this.sparkles.push({
      x, y,
      vx: (Math.random() - 0.5) * 18,
      vy: -10 - Math.random() * 12,
      life: 0.6 + Math.random() * 0.4,
      color: Math.random() > 0.5 ? COLORS.gold : COLORS.accent,
    });
    if (this.sparkles.length > 30) this.sparkles.shift();
  }

  _startLoop() {
    if (this.frameHandle) return;
    this.lastFrame = performance.now();
    this.frameHandle = requestAnimationFrame(this._loop);
  }

  _stopLoop() {
    if (this.frameHandle) cancelAnimationFrame(this.frameHandle);
    this.frameHandle = null;
  }

  _loop(now) {
    const dt = Math.min(0.05, Math.max(0, (now - this.lastFrame) / 1000));
    this.lastFrame = now;
    this.time += dt * 1000;
    this._update(dt);
    this._draw();
    this.frameHandle = requestAnimationFrame(this._loop);
  }

  _update(dt) {
    const scaled = dt * this.speed;
    for (const agent of Object.values(this.agents)) {
      if (agent.pendingState && this.time >= agent.stateUntil) {
        const pending = agent.pendingState;
        agent.pendingState = null;
        this._applyState(agent.id, pending.state, pending.task, false);
      }
      agent.animClock += scaled;
      agent.frame = Math.floor(agent.animClock * 6) % 4;
      if (agent.path.length && agent.pathIndex < agent.path.length) {
        const target = agent.path[agent.pathIndex];
        const dx = target[0] - agent.x;
        const dy = target[1] - agent.y;
        const dist = Math.hypot(dx, dy);
        const step = 30 * scaled;
        if (dist <= step || dist < 0.5) {
          agent.x = target[0];
          agent.y = target[1];
          agent.pathIndex += 1;
          if (agent.pathIndex >= agent.path.length) {
            agent.path = [];
            if (agent.targetState) {
              agent.state = agent.targetState;
              agent.targetState = null;
            }
          }
        } else {
          agent.x += (dx / dist) * step;
          agent.y += (dy / dist) * step;
          agent.direction = Math.abs(dx) > Math.abs(dy) ? (dx < 0 ? 'left' : 'right') : (dy < 0 ? 'up' : 'down');
          agent.state = 'walking';
        }
      } else if (agent.targetState) {
        agent.state = agent.targetState;
        agent.targetState = null;
      }
      if (agent.state === 'idle' && this.time > agent.blink) {
        agent.blink = this.time + 2400 + Math.random() * 3600;
      }
    }
    for (const handoff of this.handoffs) {
      handoff.age += scaled;
      if (handoff.index >= handoff.points.length) continue;
      const target = handoff.points[handoff.index];
      const dx = target[0] - handoff.x;
      const dy = target[1] - handoff.y;
      const dist = Math.hypot(dx, dy);
      const step = 58 * scaled;
      if (dist <= step) {
        handoff.x = target[0];
        handoff.y = target[1];
        handoff.index += 1;
      } else {
        handoff.x += (dx / dist) * step;
        handoff.y += (dy / dist) * step;
      }
      if (Math.random() < 0.3) this._spawnSparkle(handoff.x, handoff.y - 2);
    }
    this.handoffs = this.handoffs.filter((h) => h.index < h.points.length || h.age < 1.2);
    for (const spark of this.sparkles) {
      spark.x += spark.vx * scaled;
      spark.y += spark.vy * scaled;
      spark.vy += 22 * scaled;
      spark.life -= scaled;
    }
    this.sparkles = this.sparkles.filter((s) => s.life > 0);
    // camera easing
    const cam = this.camera;
    cam.zoom += (cam.targetZoom - cam.zoom) * Math.min(1, scaled * 5);
    cam.x += (cam.targetX - cam.x) * Math.min(1, scaled * 5);
    cam.y += (cam.targetY - cam.y) * Math.min(1, scaled * 5);
    if (this.follow && this.activeAgent && !this.zoomRoom && this.activeRoom) {
      const room = ROOM_BY_ID[this.activeRoom];
      if (room) {
        const [cx, cy] = roomCenter(room);
        cam.targetX = (W / 2 - cx) * 0.10;
        cam.targetY = (H / 2 - cy) * 0.06;
        cam.targetZoom = 1.035;
      }
    } else if (!this.zoomRoom) {
      cam.targetX = 0; cam.targetY = 0; cam.targetZoom = this.idle ? 0.98 : 1;
    }
  }

  _draw() {
    const ctx = this.ctx;
    const { scale, dpr } = this;
    ctx.setTransform(scale * dpr, 0, 0, scale * dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    ctx.imageSmoothingEnabled = false;
    ctx.save();
    ctx.translate(this.camera.x, this.camera.y);
    ctx.scale(this.camera.zoom, this.camera.zoom);
    this._drawBackground(ctx);
    this._drawRooms(ctx);
    this._drawCorridors(ctx);
    this._drawProps(ctx);
    this._drawCompanyCrates(ctx);
    this._drawHandoffRoutes(ctx);
    this._drawActors(ctx);
    this._drawHandoffs(ctx);
    this._drawSparkles(ctx);
    this._drawTopBar(ctx);
    this._drawLighting(ctx);
    ctx.restore();
  }

  _drawBackground(ctx) {
    ctx.fillStyle = COLORS.bg;
    ctx.fillRect(0, 0, W, H);
    // wall panel pattern
    ctx.fillStyle = '#232229';
    ctx.fillRect(0, 24, W, 240);
    ctx.strokeStyle = 'rgba(255,255,255,.025)';
    ctx.lineWidth = 1;
    for (let x = 0; x < W; x += 24) {
      ctx.beginPath(); ctx.moveTo(x, 24); ctx.lineTo(x, 264); ctx.stroke();
    }
  }

  _drawCorridors(ctx) {
    ctx.fillStyle = COLORS.corridor;
    ctx.fillRect(0, 100, W, 12);
    ctx.fillRect(0, 178, W, 12);
    ctx.fillRect(0, 24, 8, 240);
    ctx.fillRect(W - 8, 24, 8, 240);
    ctx.fillRect(0, 256, W, 8);
    ctx.fillStyle = COLORS.corridorAlt;
    for (let x = 16; x < W; x += 32) {
      ctx.fillRect(x, 105, 12, 2);
      ctx.fillRect(x + 8, 183, 12, 2);
    }
    // side corridor tile hints
    for (let y = 34; y < 256; y += 24) {
      ctx.fillRect(2, y + 8, 4, 2);
      ctx.fillRect(W - 6, y + 14, 4, 2);
    }
  }

  _drawRooms(ctx) {
    for (const room of ROOMS) {
      const [x, y, w, h] = room.rect;
      const active = this.activeRoom === room.id;
      if (this.spotlight && this.activeRoom && !active) {
        ctx.globalAlpha = 0.55;
      }
      // wall and floor
      ctx.fillStyle = COLORS.wall;
      ctx.fillRect(x - 2, y - 2, w + 4, h + 4);
      ctx.fillStyle = COLORS.floor;
      ctx.fillRect(x, y, w, h);
      // floor tiles
      ctx.fillStyle = COLORS.floorAlt;
      for (let ty = y + 4; ty < y + h - 2; ty += 8) {
        for (let tx = x + 4; tx < x + w - 2; tx += 12) {
          if (((tx + ty) / 4) % 2 < 1) ctx.fillRect(tx, ty, 11, 7);
        }
      }
      // wall trim
      ctx.fillStyle = COLORS.wallTop;
      ctx.fillRect(x, y, w, 3);
      ctx.fillRect(x, y, 3, h);
      ctx.fillRect(x + w - 3, y, 3, h);
      // door gap
      const doorX = room.door[0] - 7;
      if (room.doorTop) {
        ctx.fillStyle = COLORS.corridor;
        ctx.fillRect(doorX, y - 1, 14, 4);
        ctx.fillStyle = COLORS.gold;
        ctx.fillRect(doorX + 6, y, 2, 3);
      } else {
        ctx.fillStyle = COLORS.corridor;
        ctx.fillRect(doorX, y + h - 3, 14, 4);
        ctx.fillStyle = COLORS.gold;
        ctx.fillRect(doorX + 6, y + h - 2, 2, 2);
      }
      // signboard
      const labelWidth = Math.min(w - 10, 8 + room.label.length * 3.1);
      const lx = x + w / 2 - labelWidth / 2;
      const ly = y + 4;
      ctx.fillStyle = '#24232A';
      ctx.fillRect(Math.round(lx), ly, Math.round(labelWidth), 8);
      ctx.fillStyle = COLORS.cream;
      ctx.font = '5px "Courier New", monospace';
      ctx.textBaseline = 'middle';
      ctx.fillText(room.label, Math.round(lx + 4), ly + 4.5);
      ctx.fillStyle = '#8F8A82';
      ctx.font = '4px "Courier New", monospace';
      const name = AGENT_NAMES[room.agent] || '';
      ctx.fillText(name, Math.round(lx + 4), ly + 9.5);
      if (this.zoomRoom === room.id) {
        ctx.strokeStyle = COLORS.accent;
        ctx.lineWidth = 1;
        ctx.strokeRect(x - 1.5, y - 1.5, w + 3, h + 3);
      } else if (active && this.spotlight) {
        ctx.strokeStyle = 'rgba(217,119,87,.75)';
        ctx.lineWidth = 1;
        ctx.strokeRect(x - 1, y - 1, w + 2, h + 2);
      }
      ctx.globalAlpha = 1;
    }
  }

  _drawProps(ctx) {
    for (const room of ROOMS) {
      const [x, y, w, h] = room.rect;
      const cx = x + w / 2;
      const bottom = y + h;
      switch (room.prop) {
        case 'manager':
          // glass wall
          ctx.strokeStyle = 'rgba(108,166,193,.45)';
          ctx.strokeRect(x + 8.5, y + 13.5, w - 17, h - 25);
          // big desk
          ctx.fillStyle = '#7A4B2A';
          ctx.fillRect(cx - 18, bottom - 21, 36, 6);
          ctx.fillStyle = '#5A3923';
          ctx.fillRect(cx - 16, bottom - 15, 3, 12);
          ctx.fillRect(cx + 13, bottom - 15, 3, 12);
          this._monitor(ctx, cx - 2, bottom - 32, 10, 8);
          // wall board
          ctx.fillStyle = '#3B3A36';
          ctx.fillRect(x + 14, y + 15, 28, 16);
          ctx.fillStyle = COLORS.green;
          ctx.fillRect(x + 16, y + 18, 8, 2);
          ctx.fillStyle = COLORS.gold;
          ctx.fillRect(x + 16, y + 22, 14, 2);
          ctx.fillStyle = COLORS.accent;
          ctx.fillRect(x + 16, y + 26, 11, 2);
          break;
        case 'reception':
          ctx.fillStyle = '#7A4B2A';
          ctx.fillRect(cx - 22, bottom - 22, 44, 9);
          ctx.fillStyle = '#5A3923';
          ctx.fillRect(cx - 20, bottom - 13, 3, 10);
          ctx.fillRect(cx + 18, bottom - 13, 3, 10);
          // plant
          ctx.fillStyle = '#A05A4A';
          ctx.fillRect(x + w - 15, bottom - 14, 8, 9);
          ctx.fillStyle = COLORS.green;
          ctx.fillRect(x + w - 17, bottom - 22, 4, 8);
          ctx.fillRect(x + w - 11, bottom - 25, 4, 11);
          ctx.fillRect(x + w - 20, bottom - 18, 5, 4);
          // inbox tray
          ctx.fillStyle = COLORS.paper;
          ctx.fillRect(cx + 16, bottom - 26, 11, 3);
          ctx.fillStyle = '#D8D3C5';
          ctx.fillRect(cx + 17, bottom - 29, 9, 3);
          break;
        case 'records':
          ctx.fillStyle = '#5A3923';
          ctx.fillRect(cx - 20, bottom - 21, 40, 5);
          this._monitor(ctx, cx - 14, bottom - 32, 11, 8);
          this._monitor(ctx, cx + 2, bottom - 32, 11, 8);
          // printer
          ctx.fillStyle = '#3B3A36';
          ctx.fillRect(x + w - 20, bottom - 18, 14, 10);
          ctx.fillStyle = COLORS.paper;
          ctx.fillRect(x + w - 18, bottom - 20, 10, 3);
          // paper stack
          ctx.fillStyle = COLORS.paper;
          ctx.fillRect(cx - 20, bottom - 27, 14, 2);
          ctx.fillRect(cx - 19, bottom - 30, 14, 2);
          break;
        case 'security':
          // monitor wall
          ctx.fillStyle = '#1F1E23';
          ctx.fillRect(x + 12, y + 17, w - 24, 22);
          for (let i = 0; i < 4; i += 1) {
            ctx.fillStyle = i % 2 ? '#3E4A3E' : '#39434C';
            ctx.fillRect(x + 16 + i * 21, y + 20, 17, 9);
            ctx.fillStyle = i === 1 ? COLORS.red : COLORS.green;
            ctx.fillRect(x + 18 + i * 21, y + 27, 2, 2);
          }
          ctx.fillStyle = '#2B2A33';
          ctx.fillRect(cx - 16, bottom - 20, 32, 5);
          break;
        case 'portal':
          this._drawDoor(ctx, x + 19, y + 18, this.agents.gatekeeper?.state);
          // ID scanner
          ctx.fillStyle = '#3B3A36';
          ctx.fillRect(x + 44, y + 38, 7, 15);
          ctx.fillStyle = COLORS.blue;
          ctx.fillRect(x + 46, y + 40, 3, 4);
          // waiting chair
          ctx.fillStyle = '#7A4B2A';
          ctx.fillRect(x + 8, bottom - 24, 12, 4);
          ctx.fillRect(x + 8, bottom - 20, 2, 10);
          ctx.fillRect(x + 18, bottom - 20, 2, 10);
          break;
        case 'front':
          // signboard Tracking > Bulk Tracking
          ctx.fillStyle = '#24232A';
          ctx.fillRect(x + 12, y + 16, w - 24, 16);
          ctx.fillStyle = COLORS.cream;
          ctx.font = '5px "Courier New", monospace';
          ctx.fillText('TRACKING', x + 18, y + 23);
          ctx.fillStyle = COLORS.accent;
          ctx.fillText('▸', x + 47, y + 23);
          ctx.fillStyle = COLORS.gold;
          ctx.fillText('BULK', x + 55, y + 23);
          ctx.fillStyle = '#5A3923';
          ctx.fillRect(cx - 16, bottom - 19, 32, 5);
          break;
        case 'tracking':
          // map wall with route lines
          ctx.fillStyle = '#27313C';
          ctx.fillRect(x + 12, y + 16, w - 24, 28);
          ctx.fillStyle = '#5B7C69';
          ctx.fillRect(x + 18, y + 23, 22, 13);
          ctx.fillStyle = COLORS.accent;
          ctx.fillRect(x + 44, y + 21, 2, 2);
          ctx.fillRect(x + 56, y + 29, 2, 2);
          ctx.fillRect(x + 70, y + 24, 2, 2);
          ctx.strokeStyle = 'rgba(217,119,87,.6)';
          ctx.beginPath();
          ctx.moveTo(x + 20, y + 29);
          ctx.lineTo(x + 44, y + 22);
          ctx.lineTo(x + 58, y + 30);
          ctx.lineTo(x + 72, y + 25);
          ctx.stroke();
          // upload machine
          ctx.fillStyle = '#3B3A36';
          ctx.fillRect(x + w - 29, bottom - 27, 18, 18);
          ctx.fillStyle = COLORS.gold;
          ctx.fillRect(x + w - 26, bottom - 23, 12, 5);
          ctx.fillStyle = '#1A191E';
          ctx.fillRect(x + w - 24, bottom - 16, 8, 2);
          // lever
          ctx.fillStyle = this.agents.tracker?.state === 'working' ? COLORS.green : COLORS.red;
          ctx.fillRect(x + w - 8, bottom - 23, 3, 8);
          ctx.fillStyle = '#2B2A33';
          ctx.fillRect(x + w - 9, bottom - 14, 5, 2);
          break;
        case 'download':
          // conveyor belt
          ctx.fillStyle = '#3B3A36';
          ctx.fillRect(x + 12, bottom - 19, w - 24, 8);
          ctx.fillStyle = '#56515F';
          for (let i = 0; i < 6; i += 1) ctx.fillRect(x + 16 + i * 14, bottom - 17, 8, 2);
          // boxes
          const pulse = Math.sin(this.time * 0.004) * 1.5;
          for (let i = 0; i < 3; i += 1) {
            ctx.fillStyle = i === 1 ? COLORS.accent : COLORS.gold;
            ctx.fillRect(x + 24 + i * 25, bottom - 31 - (i === 1 ? pulse : 0), 11, 10);
            ctx.fillStyle = 'rgba(255,255,255,.3)';
            ctx.fillRect(x + 24 + i * 25, bottom - 28, 11, 2);
          }
          // bell
          ctx.fillStyle = COLORS.gold;
          ctx.fillRect(x + w - 18, y + 18, 8, 6);
          ctx.fillStyle = '#5A3923';
          ctx.fillRect(x + w - 16, y + 24, 4, 2);
          break;
        case 'finishing':
          ctx.fillStyle = '#5A3923';
          ctx.fillRect(cx - 23, bottom - 22, 46, 6);
          ctx.fillStyle = '#3B3A36';
          ctx.fillRect(cx - 20, bottom - 30, 15, 8);
          // floating mini table with 11 columns
          ctx.fillStyle = 'rgba(250,249,245,.93)';
          ctx.fillRect(x + 81, y + 35, 47, 18);
          ctx.fillStyle = '#D8D3C5';
          for (let i = 0; i < 8; i += 1) ctx.fillRect(x + 83 + i * 5.5, y + 38, 3, 12);
          ctx.fillStyle = COLORS.accent;
          ctx.fillRect(x + 88, y + 38, 3, 12);
          ctx.fillRect(x + 93, y + 38, 3, 12);
          break;
        case 'qa':
          // checklist board
          ctx.fillStyle = '#27313C';
          ctx.fillRect(x + 12, y + 16, 30, 25);
          ctx.strokeStyle = 'rgba(245,230,202,.4)';
          ctx.strokeRect(x + 15.5, y + 19.5, 23, 18);
          ctx.fillStyle = COLORS.green;
          ctx.fillRect(x + 17, y + 22, 2, 2);
          ctx.fillRect(x + 17, y + 27, 2, 2);
          ctx.fillRect(x + 17, y + 32, 2, 2);
          // magnifier + stamp
          ctx.strokeStyle = COLORS.cream;
          ctx.lineWidth = 1;
          ctx.beginPath(); ctx.arc(x + w - 24, y + 28, 5, 0, Math.PI * 2); ctx.stroke();
          ctx.beginPath(); ctx.moveTo(x + w - 20, y + 32); ctx.lineTo(x + w - 16, y + 36); ctx.stroke();
          ctx.fillStyle = COLORS.green;
          ctx.fillRect(x + w - 30, bottom - 19, 12, 5);
          break;
        case 'outbox':
          // mail shelves
          ctx.fillStyle = '#3B3A36';
          for (let i = 0; i < 3; i += 1) {
            ctx.fillRect(x + 12, y + 19 + i * 11, 48, 2);
            for (let j = 0; j < 3; j += 1) {
              ctx.fillStyle = j % 2 ? COLORS.paper : '#E9B44C';
              ctx.fillRect(x + 16 + j * 14, y + 14 + i * 11, 10, 5);
            }
          }
          // van
          ctx.fillStyle = COLORS.accent;
          ctx.fillRect(x + w - 54, bottom - 25, 32, 14);
          ctx.fillStyle = '#C6613F';
          ctx.fillRect(x + w - 30, bottom - 30, 16, 19);
          ctx.fillStyle = '#E8E2D5';
          ctx.fillRect(x + w - 27, bottom - 27, 8, 7);
          ctx.fillStyle = '#1A191E';
          ctx.beginPath(); ctx.arc(x + w - 45, bottom - 9, 4, 0, Math.PI * 2); ctx.fill();
          ctx.beginPath(); ctx.arc(x + w - 28, bottom - 9, 4, 0, Math.PI * 2); ctx.fill();
          break;
        default:
          break;
      }
      // plant beside desks
      if (['manager', 'records', 'qa'].includes(room.prop)) {
        ctx.fillStyle = '#5A3923';
        ctx.fillRect(x + w - 12, y + h - 13, 5, 6);
        ctx.fillStyle = COLORS.green;
        ctx.fillRect(x + w - 14, y + h - 18, 3, 5);
        ctx.fillRect(x + w - 9, y + h - 20, 3, 7);
      }
    }
  }

  _drawDoor(ctx, x, y, gatekeeperState) {
    const open = gatekeeperState === 'waiting_human' || gatekeeperState === 'working' || this.completed;
    ctx.fillStyle = '#3B2F2A';
    ctx.fillRect(x - 2, y - 2, 25, 37);
    ctx.fillStyle = '#1A191E';
    ctx.fillRect(x, y, 21, 33);
    if (open) {
      ctx.fillStyle = '#C9A77F';
      ctx.fillRect(x + 2, y + 2, 17, 29);
      ctx.fillStyle = '#5A3923';
      ctx.fillRect(x + 4, y + 4, 13, 25);
      ctx.fillStyle = COLORS.gold;
      ctx.fillRect(x + 14, y + 16, 2, 2);
    } else {
      ctx.fillStyle = COLORS.gold;
      ctx.fillRect(x + 16, y + 16, 2, 2);
    }
    // door frame light
    ctx.fillStyle = open ? 'rgba(233,180,76,.45)' : 'rgba(255,255,255,.08)';
    ctx.fillRect(x + 8, y - 1, 6, 1);
  }

  _monitor(ctx, x, y, w, h) {
    ctx.fillStyle = '#2B2A33';
    ctx.fillRect(x - 1, y - 1, w + 2, h + 2);
    ctx.fillStyle = '#5B7C92';
    ctx.fillRect(x, y, w, h);
    ctx.fillStyle = 'rgba(255,255,255,.38)';
    ctx.fillRect(x + 2, y + 2, w - 5, 1);
    ctx.fillStyle = '#2B2A33';
    ctx.fillRect(x + w / 2 - 1, y + h + 1, 2, 3);
  }

  _drawCompanyCrates(ctx) {
    const active = this.companies.find((c) => c.name === this.activeAgentCompany || c.name === this.run?.current_company);
    const completed = this.companies.filter((c) => ['done', 'done_with_warnings'].includes(c.status));
    // active crate near the tracking machine
    if (active && this.run && !this.completed) {
      const room = ROOM_BY_ID.tracking_room;
      const x = room.rect[0] + room.rect[2] - 32;
      const y = room.rect[1] + room.rect[3] - 9;
      ctx.fillStyle = COLORS.gold;
      ctx.fillRect(x, y, 22, 8);
      ctx.fillStyle = '#7A4B2A';
      ctx.fillRect(x + 2, y + 2, 18, 3);
      ctx.fillStyle = COLORS.ink;
      ctx.font = '4px "Courier New", monospace';
      ctx.fillText(String(active.name).slice(0, 12), x + 2, y + 7);
      ctx.strokeStyle = COLORS.accent;
      ctx.strokeRect(x - 1.5, y - 1.5, 25, 11);
    }
    // stacked completed crates in the outbox
    const outbox = ROOM_BY_ID.outbox;
    completed.slice(-5).forEach((company, i) => {
      const x = outbox.rect[0] + 70 + (i % 3) * 27;
      const y = outbox.rect[1] + outbox.rect[3] - 18 - Math.floor(i / 3) * 9;
      ctx.fillStyle = i % 2 ? COLORS.green : COLORS.blue;
      ctx.fillRect(x, y, 23, 7);
      ctx.fillStyle = 'rgba(255,255,255,.36)';
      ctx.fillRect(x + 2, y + 1, 19, 1);
      ctx.fillStyle = COLORS.cream;
      ctx.font = '3.7px "Courier New", monospace';
      ctx.fillText(String(company.name || '').slice(0, 12), x + 1, y + 5.5);
    });
  }

  _drawHandoffRoutes(ctx) {
    for (const handoff of this.handoffs) {
      if (!handoff.points || handoff.points.length < 2) continue;
      ctx.save();
      ctx.strokeStyle = 'rgba(217,119,87,.5)';
      ctx.setLineDash([2, 3]);
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(handoff.points[0][0], handoff.points[0][1]);
      for (let i = 1; i < handoff.points.length; i += 1) ctx.lineTo(handoff.points[i][0], handoff.points[i][1]);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = COLORS.ink;
      const label = handoff.label;
      ctx.font = '4px "Courier New", monospace';
      const width = ctx.measureText(label).width + 5;
      ctx.fillStyle = 'rgba(250,249,245,.9)';
      ctx.fillRect(handoff.x - width / 2, handoff.y - 12, width, 7);
      ctx.fillStyle = COLORS.ink;
      ctx.fillText(label, handoff.x - width / 2 + 2.5, handoff.y - 7.5);
      ctx.restore();
    }
  }

  _drawActors(ctx) {
    const actors = Object.values(this.agents).sort((a, b) => a.y - b.y);
    for (const agent of actors) {
      const room = ROOM_BY_ID[agent.room];
      const dim = this.spotlight && this.activeRoom && agent.room !== this.activeRoom;
      ctx.save();
      if (dim) ctx.globalAlpha = 0.55;
      // shadow + character
      ctx.globalAlpha *= 1;
      drawCharacter(ctx, agent.id, agent.x - 8, agent.y - 20, agent.frame, agent.direction, agent.state);
      // state ring
      const stateColor = STATE_COLORS[agent.state] || '#8F8A82';
      if (agent.state !== 'idle') drawRing(ctx, agent.x, agent.y - 12, stateColor, 8);
      // emote
      drawStateEmote(ctx, agent.x + 7, agent.y - 25, agent.state, this.time);
      // name tag
      const name = AGENT_NAMES[agent.id] || agent.id;
      ctx.font = '5px "Courier New", monospace';
      const nameWidth = Math.ceil(ctx.measureText(name).width) + 5;
      const nx = Math.round(agent.x - nameWidth / 2);
      const ny = Math.round(agent.y + 2);
      ctx.globalAlpha = dim ? 0.7 : 0.95;
      ctx.fillStyle = 'rgba(24,23,29,.82)';
      ctx.fillRect(nx, ny, nameWidth, 7);
      ctx.fillStyle = '#C9C4B9';
      ctx.fillText(name, nx + 2.5, ny + 4.7);
      // idle Zzz
      if (this.idle && agent.state === 'idle') drawZzz(ctx, agent.x + 8, agent.y - 28, this.time + agent.x * 40);
      // speech
      if (agent.speech && this.time < agent.speechUntil && (agent.id === this.activeAgent || agent.state === 'waiting_human')) {
        drawSpeechBubble(ctx, agent.x, agent.y - 26, agent.speech, agent.state);
      }
      ctx.restore();
    }
  }

  _drawHandoffs(ctx) {
    for (const handoff of this.handoffs) {
      ctx.save();
      ctx.fillStyle = handoff.color;
      if (handoff.kind === 'box') {
        ctx.fillRect(handoff.x - 4, handoff.y - 6, 8, 6);
        ctx.fillStyle = 'rgba(255,255,255,.35)';
        ctx.fillRect(handoff.x - 4, handoff.y - 4, 8, 1);
      } else {
        ctx.fillRect(handoff.x - 3, handoff.y - 5, 7, 5);
        ctx.fillStyle = COLORS.ink;
        ctx.fillRect(handoff.x - 2, handoff.y - 4, 4, 1);
        ctx.fillRect(handoff.x - 2, handoff.y - 2, 4, 1);
      }
      ctx.restore();
    }
  }

  _drawSparkles(ctx) {
    for (const spark of this.sparkles) {
      ctx.globalAlpha = Math.max(0, spark.life);
      ctx.fillStyle = spark.color;
      ctx.fillRect(Math.round(spark.x), Math.round(spark.y), 1.5, 1.5);
    }
    ctx.globalAlpha = 1;
  }

  _drawTopBar(ctx) {
    ctx.fillStyle = '#17161B';
    ctx.fillRect(0, 0, W, 23);
    ctx.fillStyle = COLORS.accent;
    ctx.fillRect(0, 21, W, 2);
    ctx.fillStyle = '#F5F2E9';
    ctx.font = '6px "Courier New", monospace';
    ctx.textBaseline = 'middle';
    ctx.fillText('DTDC OFFICE', 10, 11);
    ctx.fillStyle = '#8F8A82';
    ctx.font = '4.5px "Courier New", monospace';
    const status = this.idle
      ? 'OFFICE QUIET'
      : this.completed
        ? 'RUN COMPLETE'
        : this.run
          ? `STEP ${this.run.step || 0} · ${String(this.run.step_name || '').toUpperCase()}`
          : 'READY';
    ctx.fillText(status, 77, 11);
    if (this.run && this.run.run_id) {
      ctx.fillStyle = '#8A847A';
      const label = `RUN ${String(this.run.run_id).slice(-13)}`;
      ctx.textAlign = 'right';
      ctx.fillText(label, W - 10, 11);
      ctx.textAlign = 'left';
    }
    // little antenna / potted plant
    ctx.fillStyle = COLORS.gold;
    ctx.fillRect(W - 20, 4, 2, 5);
    ctx.fillStyle = COLORS.green;
    ctx.fillRect(W - 24, 7, 3, 5);
    ctx.fillRect(W - 22, 3, 3, 7);
  }

  _drawLighting(ctx) {
    const active = !this.idle;
    if (!active) {
      ctx.fillStyle = 'rgba(9,8,13,.32)';
      ctx.fillRect(0, 23, W, H - 23);
      return;
    }
    const glow = ctx.createRadialGradient(W / 2, H / 2, 20, W / 2, H / 2, W * 0.72);
    glow.addColorStop(0, 'rgba(255,224,170,.07)');
    glow.addColorStop(1, 'rgba(10,9,14,.14)');
    ctx.fillStyle = glow;
    ctx.fillRect(0, 23, W, H - 23);
  }

  _click(event) {
    if (!this.host) return;
    const point = this._toLogical(event);
    const hit = this._agentAt(point[0], point[1]);
    if (hit) {
      this.onAgentClick?.(hit.id);
      return;
    }
    const room = this._roomAt(point[0], point[1]);
    if (room) {
      this.onRoomClick?.(room.id);
      this.focusRoom(room.id);
    }
  }

  _move(event) {
    if (!this.host) return;
    const point = this._toLogical(event);
    const hit = this._agentAt(point[0], point[1]);
    const room = this._roomAt(point[0], point[1]);
    if (hit) {
      this.canvas.style.cursor = 'pointer';
      this.onHover?.(hit, room, event);
    } else if (room) {
      this.canvas.style.cursor = 'zoom-in';
      this.onHover?.(null, room, event);
    } else {
      this.canvas.style.cursor = 'default';
      this.onHover?.(null, null, event);
    }
  }

  _toLogical(event) {
    const rect = this.canvas.getBoundingClientRect();
    const x = (event.clientX - rect.left) / rect.width * W;
    const y = (event.clientY - rect.top) / rect.height * H;
    const cx = W / 2;
    const cy = H / 2;
    return [
      (x - cx) / this.camera.zoom + cx - this.camera.x,
      (y - cy) / this.camera.zoom + cy - this.camera.y,
    ];
  }

  _agentAt(x, y) {
    for (const agent of Object.values(this.agents)) {
      if (x >= agent.x - 9 && x <= agent.x + 9 && y >= agent.y - 24 && y <= agent.y + 8) return agent;
    }
    return null;
  }

  _roomAt(x, y) {
    return ROOMS.find((room) => x >= room.rect[0] && x <= room.rect[0] + room.rect[2] && y >= room.rect[1] && y <= room.rect[1] + room.rect[3]) || null;
  }

  agentInfo(agentId) {
    return this.agents[agentId];
  }

  roomInfo(roomId) {
    return ROOM_BY_ID[roomId];
  }
}
