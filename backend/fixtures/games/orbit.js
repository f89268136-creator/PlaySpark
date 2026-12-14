const canvas = document.querySelector('canvas');
const ctx = canvas.getContext('2d');
const keys = new Set();
const stars = Array.from({ length: 56 }, (_, i) => [i * 197 % 800, i * 137 % 500]);
let ship, starsCaught, target, ended;
function reset() {
  ship = { x: 400, y: 410 };
  target = { x: 210, y: 170 };
  starsCaught = 0;
  ended = false;
}
reset();
window.addEventListener('keydown', event => {
  if (event.key.startsWith('Arrow') || event.code === 'Space') event.preventDefault();
  if (event.code === 'Space') reset();
  keys.add(event.key);
});
window.addEventListener('keyup', event => keys.delete(event.key));
canvas.addEventListener('pointermove', event => {
  if (event.pointerType === 'mouse' && !event.buttons) return;
  const rect = canvas.getBoundingClientRect();
  ship.x = (event.clientX - rect.left) * 800 / rect.width;
  ship.y = (event.clientY - rect.top) * 500 / rect.height;
});
function circle(x, y, radius, color) {
  ctx.fillStyle = color;
  ctx.beginPath();
  ctx.arc(x, y, radius, 0, 2 * Math.PI);
  ctx.fill();
}
function draw(time) {
  ctx.fillStyle = '#131d37';
  ctx.fillRect(0, 0, 800, 500);
  stars.forEach(([x, y]) => circle(x, y, 1, '#6a7eac'));
  const hazards = [0, 2.1, 4.2].map(angle => [
    400 + Math.cos(time / 750 + angle) * 245,
    250 + Math.sin(time / 750 + angle) * 165,
  ]);
  if (!ended) {
    ship.x = Math.max(15, Math.min(785, ship.x + 5 * (Number(keys.has('ArrowRight')) - Number(keys.has('ArrowLeft')))));
    ship.y = Math.max(25, Math.min(475, ship.y + 5 * (Number(keys.has('ArrowDown')) - Number(keys.has('ArrowUp')))));
    if (Math.hypot(ship.x - target.x, ship.y - target.y) < 30) {
      starsCaught++;
      target = { x: 60 + Math.random() * 680, y: 72 + Math.random() * 365 };
    }
    ended = hazards.some(([x, y]) => Math.hypot(ship.x - x, ship.y - y) < 26);
  }
  hazards.forEach(([x, y]) => circle(x, y, 17, '#b774fb'));
  circle(target.x, target.y, 12, '#ffd76b');
  ctx.fillStyle = '#c7fffa';
  ctx.beginPath();
  ctx.moveTo(ship.x, ship.y - 16);
  ctx.lineTo(ship.x - 13, ship.y + 12);
  ctx.lineTo(ship.x + 13, ship.y + 12);
  ctx.fill();
  ctx.font = '20px system-ui';
  ctx.fillText('得分 ' + starsCaught, 25, 35);
  if (ended) ctx.fillText('撞上了碎片 · 空格重开', 290, 250);
  requestAnimationFrame(draw);
}
requestAnimationFrame(draw);
