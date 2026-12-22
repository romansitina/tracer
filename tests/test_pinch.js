// node tests/test_pinch.js — exercise the report's touch handlers without a browser.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const read = file => fs.readFileSync(__dirname + '/../' + file, 'utf8');
const html = read('skills/tracer/assets/report.html');
assert.match(html, /#viewport\s*\{[^}]*touch-action:\s*none\b/, 'Native gestures can cancel the map pointers');
const events = require('./fixtures').checkout();
const shortTitles = {'R1.H2':'New checkout'};
const captures = new Map();

class Element {
  constructor() {
    this.style = {setProperty() {}};
    this.classList = {add() {}, remove() {}, toggle() {}};
    this.listeners = {};
  }
  setAttribute() {}
  focus() {}
  prepend() {}
  append(...items) {
    for (const item of items) if (item instanceof Element) item.parentElement = this;
  }
  replaceChildren(...items) { this.append(...items); }
  setPointerCapture(id) { captures.set(id,this); }
  addEventListener(type, fn, options) {
    (this.listeners[type] ??= []).push({fn, capture:options === true || options?.capture});
  }
}

const ui = new Map();
const get = id => {
  if (!ui.has(id)) ui.set(id, new Element());
  return ui.get(id);
};
const document = {
  body:new Element(), addEventListener() {}, getElementById:get,
  createElement:() => new Element(), createElementNS:() => new Element()
};
get('trace-data').textContent = JSON.stringify({events, live:false, shortTitles});
get('results').hidden = true;
const view = get('viewport'), space = get('space'), tree = get('tree');
const port = {left:12, top:106, width:390, height:300};
Object.assign(view, {clientWidth:port.width, clientHeight:port.height, getBoundingClientRect:()=>port});
// Browsers clamp scrolling to the dimensions of the scaled space.
for (const [axis, size] of [['Left','width'], ['Top','height']]) {
  let scroll = 0;
  const max = () => Math.max(0, (parseFloat(space.style[size]) || 0) - port[size]);
  Object.defineProperty(view, 'scroll' + axis, {
    get:() => Math.min(scroll, max()),
    set:n => { scroll = Math.max(0, Math.min(n, max())); }
  });
}
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
const {cards, reveal, getCamera, shortTitle} = vm.runInNewContext(script + `
  magnify(1);
  ({cards, reveal, shortTitle, getCamera:()=>({zoom, mode, current})})
`, {
  document, location:{hash:''}, window:new Element(), clearInterval,
  matchMedia:()=>Object.assign(new Element(), {matches:true}), ResizeObserver:class { observe() {} }
});
const hypothesis={id:'R1.H2', title:'Long title'};
assert.equal(shortTitle(hypothesis),'New checkout');
assert.equal(shortTitle({...hypothesis, short_title:'Custom title'}),'Custom title');
assert.equal(shortTitle({...hypothesis, id:'R1.H99'}),'Long title');
view.scrollLeft = (parseFloat(space.style.width) - port.width) / 2;
view.scrollTop = (parseFloat(space.style.height) - port.height) / 2;
assert(view.scrollLeft > 0 && view.scrollTop > 0);

// The CSS transform and the scroll offsets give the on-screen origin and scale.
function camera() {
  const {zoom, mode} = getCamera();
  assert.equal(mode, 'manual');
  assert.equal(Number(tree.style.transform.match(/^scale\((.+)\)$/)[1]), zoom);
  return {zoom, x:parseFloat(tree.style.left)-view.scrollLeft, y:parseFloat(tree.style.top)-view.scrollTop};
}
function touch(type, pointerId, x, y, target=view) {
  if (type === 'pointerdown') target.setPointerCapture(pointerId); // implicit touch capture
  const event = {
    type, pointerId, pointerType:'touch', target:captures.get(pointerId) ?? target,
    button:type === 'pointermove' ? -1 : 0, buttons:type === 'pointerdown' || type === 'pointermove' ? 1 : 0,
    detail:type === 'click' ? 1 : 0,
    clientX:port.left+x, clientY:port.top+y, currentTarget:view,
    preventDefault() { this.defaultPrevented = true; },
    stopPropagation() { this.stopped = true; },
    stopImmediatePropagation() { this.stopped = true; }
  };
  for (const {fn,capture} of view.listeners[type] ?? []) {
    if (type !== 'click' || capture) fn.call(view, event);
  }
  if (type === 'click' && !event.stopped) event.target.onclick?.(event);
  if (type === 'pointerup' || type === 'pointercancel' || type === 'lostpointercapture') captures.delete(pointerId);
  return event;
}

const initial = camera();
const anchorX = (140-initial.x)/initial.zoom, anchorY = (130-initial.y)/initial.zoom;
function checkPinch(scale, x, y) {
  const frame = camera();
  assert(Math.abs(frame.zoom-scale) < 1e-6, `Expected zoom ${scale}, got ${frame.zoom}`);
  assert(Math.abs(frame.x + anchorX*frame.zoom - x) <= 1, 'Pinch slipped horizontally');
  assert(Math.abs(frame.y + anchorY*frame.zoom - y) <= 1, 'Pinch slipped vertically');
}
// Rotate as well as spread the contacts to exercise both axes of the distance.
touch('pointerdown', 1, 100, 100);
touch('pointerdown', 2, 180, 160);
touch('pointermove', 2, 244, 142); // 100 → 150 px
checkPinch(1.5, 172, 121);
// Cross all label thresholds, including the screen-space key, then return.
for (const distance of [67, 55, 40, 23, 12, 20, 38, 51, 65]) {
  touch('pointermove', 2, 100+distance, 100);
  checkPinch(distance/100, 100+distance/2, 100);
}
touch('pointermove', 2, 244, 142);
touch('pointermove', 1, 190, 70); // 150 → 90 px
checkPinch(.9, 217, 106);
touch('pointerup', 2, 244, 142);
touch('lostpointercapture', 2, 244, 142);
touch('pointermove', 1, 167, 86);
checkPinch(.9, 194, 122);
touch('pointerup', 1, 167, 86);
const stopped = camera();
touch('pointermove', 1, 210, 190);
assert.deepEqual(camera(), stopped);

for (const end of ['pointercancel', 'lostpointercapture']) {
  touch('pointerdown', 3, 110, 150);
  touch('pointerdown', 4, 200, 150);
  touch(end, 4, 200, 150);
  touch(end, 3, 110, 150);
  touch('pointermove', 4, 250, 170);
  touch('pointermove', 3, 60, 110);
  assert.deepEqual(camera(), stopped, end);
}

// A drag starting on a visible card must suppress a synthetic click in capture.
// The very next tap must still reach the card's real click handler.
const id = 'R1.H3.F1', card = cards.get(id);
assert(card && id !== getCamera().current);
reveal(id, true);
const centred = camera(), x = port.width/2, y = port.height/2;
touch('pointerdown', 5, x, y, card);
touch('pointermove', 5, x+24, y+10);
touch('pointerup', 5, x+24, y+10);
touch('click', 5, x+24, y+10, card);
assert.notEqual(getCamera().current, id, 'Dragging opened the card');
assert.equal(camera().x, centred.x+24);
assert.equal(camera().y, centred.y+10);
touch('pointerdown', 6, x+24, y+10, card);
touch('pointermove', 6, x+25, y+12);
const up = touch('pointerup', 6, x+25, y+12);
touch('click', 6, x+25, y+12, up.target);
assert.equal(getCamera().current, id, 'Tap failed to open the card');
console.log('Touch zoom, pan, cancellation and tap OK');
