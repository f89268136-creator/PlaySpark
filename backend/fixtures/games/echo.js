const canvas = document.querySelector('canvas');
const ctx = canvas.getContext('2d');
const colors = ['#ef8bb4', '#99e2c9', '#aab6ff', '#ffd385'];
let sequence = [], cursor = 0, lit = -1, text = '按空格开始', generation = 0, accepting = false;
function render() {
  ctx.fillStyle = '#2a182f';
  ctx.fillRect(0, 0, 800, 500);
  ctx.font = '24px system-ui';
  ctx.fillStyle = '#fff3f8';
  ctx.textAlign = 'center';
  ctx.fillText(text, 400, 128);
  colors.forEach((color, i) => {
    ctx.globalAlpha = lit === i ? 1 : .4;
    ctx.fillStyle = color;
    ctx.fillRect(92 + i * 157, 185, 140, 135);
    ctx.globalAlpha = 1;
    ctx.fillStyle = '#fff3f8';
    ctx.fillText(String(i + 1), 162 + i * 157, 367);
  });
}
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
async function show() {
  const turn = ++generation;
  accepting = false;
  cursor = 0;
  text = '记住顺序';
  render();
  await wait(400);
  for (const index of sequence) {
    if (turn !== generation) return;
    lit = index;
    render();
    await wait(480);
    if (turn !== generation) return;
    lit = -1;
    render();
    await wait(140);
  }
  if (turn === generation) {
    accepting = true;
    text = '轮到你 · 关卡 ' + sequence.length;
    render();
  }
}
function choose(index) {
  if (!accepting || index < 0 || index > 3) return;
  if (index !== sequence[cursor++]) {
    accepting = false;
    lit = index;
    text = '顺序错了 · 空格重开';
    render();
  } else if (cursor === sequence.length) {
    sequence.push(Math.floor(Math.random() * 4));
    void show();
  } else {
    lit = index;
    render();
  }
}
window.addEventListener('keydown', event => {
  if (event.code === 'Space') {
    event.preventDefault();
    sequence = [Math.floor(Math.random() * 4)];
    lit = -1;
    void show();
  } else choose(Number(event.key) - 1);
});
canvas.addEventListener('pointerdown', event => {
  const box = canvas.getBoundingClientRect();
  if (sequence.length === 0) {
    sequence = [Math.floor(Math.random() * 4)];
    void show();
  } else {
    const x = (event.clientX - box.left) * 800 / box.width;
    if (x >= 92 && x <= 705) choose(Math.floor((x - 92) / 157));
  }
});
render();
