/* Procedural pixel art. No image files, no external fonts. */

const BODY = [
  '................',
  '....HHHHHH......',
  '...HHHHHHHH.....',
  '...HHSSSSHH.....',
  '...HSSSSSSH.....',
  '...HSSSSSSH.....',
  '...HSSSSSSH.....',
  '....SSSSSS......',
  '....SSSSSS......',
  '...CCCCCCCC.....',
  '..CCCCACCCCC....',
  '..CCCCCCCCCC....',
  '..CCCCCCCCCC....',
  '...CCCCCCCC.....',
  '...CCCCCCCC.....',
];

export const AGENT_STYLES = {
  manager:        { skin: '#E8B990', hair: '#3C2E2A', shirt: '#5C5470', shirtDark: '#4A435B', pants: '#2B2A33', shoe: '#1B1A20', accent: '#D97757', accessory: 'tie' },
  intake_clerk:   { skin: '#D9A47A', hair: '#5A3D2E', shirt: '#6CA6C1', shirtDark: '#56869C', pants: '#2B2A33', shoe: '#1B1A20', accent: '#F5E6CA', accessory: 'lanyard' },
  sheet_builder:  { skin: '#F0C8A0', hair: '#2F2A28', shirt: '#5B8C5A', shirtDark: '#4A7449', pants: '#3B3A36', shoe: '#1B1A20', accent: '#E9B44C', accessory: 'glasses' },
  gatekeeper:     { skin: '#C98E67', hair: '#2E333A', shirt: '#A05A4A', shirtDark: '#85493C', pants: '#2B2A33', shoe: '#1B1A20', accent: '#E9B44C', accessory: 'badge' },
  desk_assistant: { skin: '#E8B990', hair: '#7A4B2A', shirt: '#D97757', shirtDark: '#BA6044', pants: '#3B3A36', shoe: '#1B1A20', accent: '#F5E6CA', accessory: 'headset' },
  tracker:        { skin: '#D9A47A', hair: '#3C2E2A', shirt: '#6CA6C1', shirtDark: '#56869C', pants: '#2B2A33', shoe: '#1B1A20', accent: '#E9B44C', accessory: 'cap' },
  courier:        { skin: '#C98E67', hair: '#2E333A', shirt: '#E9B44C', shirtDark: '#C89936', pants: '#3B3A36', shoe: '#1B1A20', accent: '#A05A4A', accessory: 'cap' },
  formatter:      { skin: '#F0C8A0', hair: '#5A3D2E', shirt: '#7A6E9E', shirtDark: '#655B85', pants: '#2B2A33', shoe: '#1B1A20', accent: '#F5E6CA', accessory: 'glasses' },
  inspector:      { skin: '#E8B990', hair: '#3C2E2A', shirt: '#5B8C5A', shirtDark: '#4A7449', pants: '#3B3A36', shoe: '#1B1A20', accent: '#E9B44C', accessory: 'magnifier' },
  dispatcher:     { skin: '#C98E67', hair: '#7A4B2A', shirt: '#A05A4A', shirtDark: '#85493C', pants: '#2B2A33', shoe: '#1B1A20', accent: '#F5E6CA', accessory: 'cap' },
  watchdog:       { skin: '#D9A47A', hair: '#2E333A', shirt: '#5C5470', shirtDark: '#4A435B', pants: '#3B3A36', shoe: '#1B1A20', accent: '#B5483A', accessory: 'headset' },
};

export const STATE_COLORS = {
  idle: '#8F8A82',
  walking: '#D97757',
  working: '#D97757',
  thinking: '#B0A3D6',
  waiting_human: '#DDAA55',
  success: '#7FB07E',
  warning: '#DDAA55',
  error: '#D8695B',
};

function px(ctx, x, y, color, size = 1) {
  ctx.fillStyle = color;
  ctx.fillRect(Math.round(x), Math.round(y), size, size);
}

function applyMatrix(ctx, matrix, x, y, colors) {
  for (let row = 0; row < matrix.length; row += 1) {
    const line = matrix[row];
    for (let col = 0; col < line.length; col += 1) {
      const key = line[col];
      if (key === '.') continue;
      let color = colors[key];
      if (key === 'W') color = '#FFFFFF';
      if (key === 'K') color = '#2B2A33';
      if (key === 'G') color = '#6B6A65';
      if (!color) continue;
      px(ctx, x + col, y + row, color);
    }
  }
}

function drawLegs(ctx, x, y, frame, state, colors) {
  const walking = state === 'walking' || state === 'working_walk';
  const bob = walking ? [0, 1, 0, -1][frame % 4] : (state === 'idle' ? (frame % 2) : 0);
  const leftX = walking ? x + 4 + [0, 1, 0, -1][frame % 4] : x + 4;
  const rightX = walking ? x + 9 + [0, -1, 0, 1][frame % 4] : x + 9;
  const legTop = y + 15 + Math.max(0, bob);
  const legBottom = y + 20;
  for (let row = legTop; row < legBottom; row += 1) {
    px(ctx, leftX, row, colors.P);
    px(ctx, rightX, row, colors.P);
  }
  px(ctx, leftX - 1, legBottom, colors.B, 2);
  px(ctx, rightX, legBottom, colors.B, 2);
  px(ctx, leftX + 1, legBottom + 1, '#1B1A20', 2);
  px(ctx, rightX + 1, legBottom + 1, '#1B1A20', 2);
}

function drawArms(ctx, x, y, frame, state, colors) {
  const typing = state === 'working' || state === 'typing';
  const f = frame % 4;
  if (typing) {
    const dx = f === 1 ? 1 : 0;
    px(ctx, x + 2, y + 10, colors.C, 2);
    px(ctx, x + 13, y + 10, colors.C, 2);
    px(ctx, x + 1, y + 12 + dx, colors.S, 2);
    px(ctx, x + 14, y + 12 + (f === 2 ? 1 : 0), colors.S, 2);
    return;
  }
  const swing = state === 'walking' ? [0, 1, 0, -1][f] : 0;
  px(ctx, x + 2, y + 10, colors.C, 2);
  px(ctx, x + 13, y + 10, colors.C, 2);
  px(ctx, x + 1, y + 12 + swing, colors.S, 2);
  px(ctx, x + 14, y + 12 - swing, colors.S, 2);
}

function drawAccessory(ctx, x, y, style) {
  const type = style.accessory;
  if (type === 'tie') {
    px(ctx, x + 8, y + 10, style.accent, 1);
    px(ctx, x + 8, y + 11, style.accent, 1);
    px(ctx, x + 8, y + 12, style.accent, 1);
  } else if (type === 'lanyard') {
    px(ctx, x + 7, y + 10, style.accent, 2);
    px(ctx, x + 7, y + 11, style.accent, 1);
  } else if (type === 'glasses') {
    px(ctx, x + 5, y + 5, '#2B2A33', 2);
    px(ctx, x + 10, y + 5, '#2B2A33', 2);
    px(ctx, x + 7, y + 5, '#2B2A33', 3);
  } else if (type === 'badge') {
    px(ctx, x + 12, y + 10, style.accent, 1);
    px(ctx, x + 12, y + 11, style.accent, 1);
  } else if (type === 'headset') {
    px(ctx, x + 4, y + 3, '#2B2A33', 8);
    px(ctx, x + 3, y + 4, '#2B2A33', 1);
    px(ctx, x + 12, y + 4, '#2B2A33', 1);
    px(ctx, x + 2, y + 5, '#2B2A33', 1);
  } else if (type === 'cap') {
    px(ctx, x + 4, y + 1, style.accent, 8);
    px(ctx, x + 3, y + 2, style.accent, 10);
    px(ctx, x + 2, y + 3, style.accent, 2);
  } else if (type === 'magnifier') {
    px(ctx, x + 14, y + 10, '#6B6A65', 3);
    px(ctx, x + 15, y + 12, '#6B6A65', 3);
    px(ctx, x + 14, y + 9, '#F5E6CA', 2);
  }
}

export function drawCharacter(ctx, agentId, x, y, frame = 0, direction = 'down', state = 'idle') {
  const style = AGENT_STYLES[agentId] || AGENT_STYLES.manager;
  const colors = {
    H: style.hair,
    S: style.skin,
    C: style.shirt,
    D: style.shirtDark,
    P: style.pants,
    B: style.shoe,
    A: style.accent,
  };
  ctx.save();
  ctx.translate(Math.round(x), Math.round(y));
  if (direction === 'left') {
    ctx.translate(16, 0);
    ctx.scale(-1, 1);
  }
  const breathing = state === 'idle' && frame % 2 === 1 ? 1 : 0;
  applyMatrix(ctx, BODY, 0, breathing, colors);
  // shirt shadow
  px(ctx, 5, 12 + breathing, style.shirtDark, 6);
  // eyes (skip when facing up)
  if (direction !== 'up') {
    px(ctx, 6, 5 + breathing, '#2B2A33', 1);
    px(ctx, 10, 5 + breathing, '#2B2A33', 1);
  }
  drawAccessory(ctx, 0, breathing, style);
  drawLegs(ctx, 0, 0, frame, state, colors);
  drawArms(ctx, 0, 0, frame, state, colors);
  // small shadow
  ctx.globalAlpha = 0.22;
  ctx.fillStyle = '#000000';
  ctx.beginPath();
  ctx.ellipse(8, 22, 6, 2, 0, 0, Math.PI * 2);
  ctx.fill();
  ctx.globalAlpha = 1;
  ctx.restore();
}

export function drawCharacterWithBubble(ctx, agentId, x, y, frame, direction, state, text) {
  drawCharacter(ctx, agentId, x, y, frame, direction, state);
  if (!text) return;
  drawSpeechBubble(ctx, x + 8, y - 8, text, state);
}

export function drawSpeechBubble(ctx, centerX, bottomY, text, state = 'working') {
  const clean = String(text || '').slice(0, 28);
  if (!clean) return;
  const font = '5px "Courier New", monospace';
  ctx.save();
  ctx.font = font;
  const textWidth = Math.ceil(ctx.measureText(clean).width);
  const width = Math.min(132, Math.max(32, textWidth + 10));
  const height = 14;
  let x = Math.round(centerX - width / 2);
  let y = Math.round(bottomY - height);
  x = Math.max(2, Math.min(480 - width - 2, x));
  y = Math.max(2, y);
  ctx.fillStyle = 'rgba(250,249,245,.96)';
  ctx.strokeStyle = STATE_COLORS[state] || '#D97757';
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(x + 4, y);
  ctx.lineTo(x + width - 4, y);
  ctx.quadraticCurveTo(x + width, y, x + width, y + 4);
  ctx.lineTo(x + width, y + height - 3);
  ctx.quadraticCurveTo(x + width, y + height, x + width - 3, y + height);
  ctx.lineTo(x + width / 2 + 3, y + height);
  ctx.lineTo(x + width / 2, y + height + 4);
  ctx.lineTo(x + width / 2 - 3, y + height);
  ctx.lineTo(x + 3, y + height);
  ctx.quadraticCurveTo(x, y + height, x, y + height - 3);
  ctx.lineTo(x, y + 4);
  ctx.quadraticCurveTo(x, y, x + 4, y);
  ctx.closePath();
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = '#2B2A33';
  ctx.textBaseline = 'middle';
  ctx.fillText(clean, x + 5, y + 7);
  ctx.restore();
}

export function drawStateEmote(ctx, x, y, state, time) {
  if (state === 'idle') return;
  const color = STATE_COLORS[state] || '#D97757';
  const bob = Math.sin(time * 0.004) * 1.5;
  ctx.save();
  ctx.translate(Math.round(x), Math.round(y + bob));
  if (state === 'thinking') {
    drawSpark(ctx, 0, 0, 5, color);
  } else if (state === 'waiting_human') {
    ctx.fillStyle = '#DDAA55';
    ctx.fillRect(-1, -10, 3, 7);
    ctx.fillRect(-1, -1, 3, 2);
  } else if (state === 'success') {
    ctx.fillStyle = color;
    ctx.fillRect(-5, -3, 2, 2);
    ctx.fillRect(-1, -6, 2, 2);
    ctx.fillRect(3, -4, 2, 2);
    ctx.fillRect(-2, -1, 2, 2);
  } else if (state === 'warning' || state === 'error') {
    ctx.fillStyle = state === 'error' ? '#D8695B' : color;
    ctx.beginPath();
    ctx.moveTo(0, -10);
    ctx.lineTo(5, 0);
    ctx.lineTo(-5, 0);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = '#1F1E1D';
    ctx.fillRect(-0.5, -6, 1.5, 4);
  } else if (state === 'working' || state === 'walking') {
    ctx.globalAlpha = 0.55;
    ctx.strokeStyle = color;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.arc(0, 3, 6, 0.2, Math.PI * 1.5);
    ctx.stroke();
  }
  ctx.restore();
}

export function drawSpark(ctx, x, y, size, color = '#D97757') {
  ctx.save();
  ctx.translate(x, y);
  ctx.fillStyle = color;
  for (let i = 0; i < 4; i += 1) {
    ctx.rotate(Math.PI / 4);
    ctx.fillRect(-0.5, -size, 1.4, size * 2);
  }
  ctx.restore();
}

export function drawZzz(ctx, x, y, time) {
  const phase = (time * 0.0006) % 3;
  ctx.save();
  ctx.fillStyle = 'rgba(245,230,202,.75)';
  ctx.font = '6px "Courier New", monospace';
  for (let i = 0; i < 3; i += 1) {
    const t = (phase + i * 0.95) % 3;
    ctx.globalAlpha = Math.max(0, 1 - t / 3);
    ctx.fillText('z', x + i * 5, y - i * 6 - t * 9);
  }
  ctx.restore();
}

export function drawRing(ctx, x, y, color, size = 9) {
  ctx.save();
  ctx.strokeStyle = color;
  ctx.lineWidth = 1;
  ctx.globalAlpha = 0.9;
  ctx.beginPath();
  ctx.arc(x, y, size, 0, Math.PI * 2);
  ctx.stroke();
  ctx.restore();
}

export function drawAgentPortrait(canvas, agentId, size = 32) {
  if (!canvas) return;
  const dpr = Math.max(1, Math.min(2, window.devicePixelRatio || 1));
  canvas.width = Math.round(size * dpr);
  canvas.height = Math.round(size * dpr);
  canvas.style.width = `${size}px`;
  canvas.style.height = `${size}px`;
  const ctx = canvas.getContext('2d');
  ctx.imageSmoothingEnabled = false;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, size, size);
  const scale = Math.max(1, Math.floor(size / 18));
  ctx.save();
  ctx.translate(1, Math.max(0, (size - 24 * scale) / 2));
  ctx.scale(scale, scale);
  drawCharacter(ctx, agentId, 0, 0, 0, 'down', 'idle');
  ctx.restore();
}

export function drawBrandMark(canvas) {
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  ctx.imageSmoothingEnabled = false;
  ctx.clearRect(0, 0, 32, 32);
  // A tiny office facade with a warm door and a pixel agent inside.
  const p = (x, y, w, h, c) => { ctx.fillStyle = c; ctx.fillRect(x, y, w, h); };
  p(4, 6, 24, 22, '#D97757');
  p(6, 9, 20, 19, '#F5E6CA');
  p(9, 13, 14, 15, '#5C5470');
  p(13, 3, 6, 4, '#E9B44C');
  p(12, 7, 8, 2, '#2B2A33');
  p(10, 17, 3, 3, '#FFFFFF');
  p(19, 17, 3, 3, '#FFFFFF');
  p(10, 20, 12, 8, '#D97757');
  p(14, 22, 4, 6, '#2B2A33');
  p(7, 27, 18, 2, '#2B2A33');
}

export function drawIdleBanner(canvas) {
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  ctx.imageSmoothingEnabled = false;
  const w = canvas.width;
  const h = canvas.height;
  ctx.clearRect(0, 0, w, h);
  // dim office floor
  ctx.fillStyle = '#24232A';
  ctx.fillRect(0, 0, w, h);
  const floor = ctx.createLinearGradient(0, 30, 0, h);
  floor.addColorStop(0, '#35323C');
  floor.addColorStop(1, '#292830');
  ctx.fillStyle = floor;
  ctx.fillRect(8, 28, w - 16, h - 36);
  // wall line + windows
  ctx.fillStyle = '#1D1C22';
  ctx.fillRect(8, 28, w - 16, 4);
  for (let i = 0; i < 4; i += 1) {
    ctx.fillStyle = '#3D3A46';
    ctx.fillRect(40 + i * 110, 12, 62, 14);
    ctx.fillStyle = '#4A4655';
    ctx.fillRect(43 + i * 110, 15, 56, 8);
    ctx.fillStyle = '#E9B44C';
    ctx.fillRect(58 + i * 110, 18, 3, 3);
    ctx.fillRect(88 + i * 110, 18, 3, 3);
  }
  // desks
  const desks = [60, 150, 250, 350, 425];
  const agents = ['intake_clerk', 'sheet_builder', 'tracker', 'formatter', 'inspector'];
  for (let i = 0; i < desks.length; i += 1) {
    const x = desks[i];
    ctx.fillStyle = '#4A3A33';
    ctx.fillRect(x - 10, 96, 38, 6);
    ctx.fillStyle = '#3A3030';
    ctx.fillRect(x - 8, 102, 3, 16);
    ctx.fillRect(x + 23, 102, 3, 16);
    ctx.fillStyle = '#2B2A33';
    ctx.fillRect(x + 2, 82, 14, 12);
    ctx.fillStyle = '#6CA6C1';
    ctx.fillRect(x + 4, 84, 10, 8);
    ctx.globalAlpha = 0.55;
    drawCharacter(ctx, agents[i], x - 4, 112, 0, 'up', 'idle');
    ctx.globalAlpha = 1;
    drawZzz(ctx, x + 16, 102, performance.now() + i * 600);
  }
  // plant and door silhouettes
  ctx.fillStyle = '#3A3730';
  ctx.fillRect(w - 40, 74, 16, 38);
  ctx.fillStyle = '#5B8C5A';
  ctx.fillRect(w - 44, 66, 8, 10);
  ctx.fillRect(w - 34, 62, 8, 14);
  ctx.fillStyle = '#B5483A';
  ctx.fillRect(w - 62, 60, 12, 28);
  ctx.fillStyle = '#F5E6CA';
  ctx.font = '6px "Courier New", monospace';
  ctx.globalAlpha = 0.6;
  ctx.fillText('OFFICE ASLEEP', 18, 22);
  ctx.globalAlpha = 1;
}
