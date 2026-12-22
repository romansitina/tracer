// node tests/test_flow.js — exercise the actual report script, without a browser.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const read = file => fs.readFileSync(__dirname + '/../' + file, 'utf8');
const fixtures = require('./fixtures');
const script = read('skills/tracer/assets/report.html').match(/<script>([\s\S]*?)<\/script>/)[1];

// Only the viewport and the SVG output matter for the horizontal map.
class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.attrs = {};
    this.style = {setProperty() {}};
    this.classList = {add() {}, remove() {}, toggle() {}};
  }
  setAttribute(key, value) { this.attrs[key] = value; }
  append(...items) {
    this.children.push(...items);
    for (const item of items) if (item instanceof Element) item.parentElement = this;
  }
  replaceChildren(...items) { this.children = []; this.append(...items); }
  prepend() {}
  focus() {}
  addEventListener() {}
  getBoundingClientRect() { return {left:0, top:0}; }
}
function openReport(events, hash='', mobile=false) {
  const ui = new Map();
  const document = {
    body:new Element(), addEventListener() {},
    getElementById(id) { if (!ui.has(id)) ui.set(id, new Element()); return ui.get(id); },
    createElement: tag => new Element(tag), createElementNS: (_, tag) => new Element(tag)
  };
  document.getElementById('trace-data').textContent = JSON.stringify({events, live:false});
  document.getElementById('results').hidden = true;
  Object.assign(document.getElementById('viewport'), mobile
    ? {clientWidth:390, clientHeight:620} : {clientWidth:960, clientHeight:480});
  return vm.runInNewContext(script + '\n;({go, draw, folded, select, positions, blocks, snapshot:()=>({W,H,edges,current,time:$("stamp").dateTime})})', {
    document, location:{hash}, window:new Element(), clearInterval,
    matchMedia:()=>Object.assign(new Element(), {matches:mobile}), ResizeObserver:class { observe() {} }
  });
}

// Include Bézier control points so the first and last pairs give both tangents.
function pointsOf(d) {
  const points = [];
  for (const [, cmd, args] of d.matchAll(/([MLQCHV])([^MLQCHV]*)/g)) {
    const values = args.trim().split(/[ ,]+/).map(Number);
    if (cmd === 'H') points.push([values[0], points.at(-1)[1]]);
    else if (cmd === 'V') points.push([points.at(-1)[0], values[0]]);
    else for (let i=0; i<values.length; i+=2) points.push([values[i], values[i+1]]);
  }
  return points;
}

function check(report, events, step) {
  const {W, H, edges, time} = report.snapshot(), points = report.positions;
  assert.equal(time, events[step-1].at);
  const ids = events.slice(0, step).filter(e=>e.action === 'create').map(e=>e.node.id)
    .filter(id=>![...report.folded].some(prefix=>id.startsWith(prefix + '.')));
  assert.equal(points.size, ids.length);
  for (const [i,id] of ids.entries()) {
    const p = points.get(id);
    assert(p && p.x>=0 && p.y>=0 && p.x+W<=edges.attrs.width && p.y+H<=edges.attrs.height,
      `Step ${step}: ${id} outside map`);
    for (const other of ids.slice(0,i)) {
      const q = points.get(other);
      assert(Math.abs(p.x-q.x)>=W || Math.abs(p.y-q.y)>=H, `Step ${step}: ${id} overlaps ${other}`);
    }
  }
  const arrows = edges.children.filter(el=>el.tag === 'path');
  for (const id of ids.slice(1)) {
    assert(arrows.some(el=>el.attrs['data-to'] === id && el.attrs['data-kind'] !== 'extra'),
      `Step ${step}: no primary arrow into ${id}`);
  }
  for (const {attrs} of arrows) {
    const from = attrs['data-from'], to = attrs['data-to'], msg = `Step ${step}: ${from} → ${to}`;
    const p = points.get(from), q = points.get(to);
    assert(p && q, msg);
    if (attrs['data-kind'] !== 'extra') {
      assert(q.x > p.x + W, msg + ' must advance to the right');
    }
    assert.match(attrs['marker-end'], /^url\(#.+\)$/, msg);
    assert.doesNotMatch(attrs.d,/NaN|undefined/,msg);
    const path = pointsOf(attrs.d);
    const [[x,y],[a,b]] = path, [[c,d],[u,v]] = path.slice(-2);
    assert(Math.abs(x-p.x-W) <= 4 && Math.abs(u-q.x) <= 4, msg);
    assert(y >= p.y && y <= p.y+H && v >= q.y && v <= q.y+H, msg);
    assert(a > x && b === y && c < u && d === v, msg + ' must leave and enter facing right');
    // Long routes have straight segments and rounded turns between columns.
    // Check each segment, including the control polygon at the turns.
    for (let i=1;i<path.length;i++) {
      const [x0,y0]=path[i-1], [x1,y1]=path[i];
      for (const [id,card] of points) {
        assert(Math.max(x0,x1)<=card.x || Math.min(x0,x1)>=card.x+W ||
               Math.max(y0,y1)<=card.y || Math.min(y0,y1)>=card.y+H,
          `${msg} crosses ${id}`);
      }
    }
  }
}

function sources(report, id) {
  return report.snapshot().edges.children.filter(el=>el.attrs['data-to']===id)
    .map(el=>el.attrs['data-from']).sort();
}

function stacked(report, ids) {
  const {H} = report.snapshot();
  for (let i=1;i<ids.length;i++) {
    const a=report.positions.get(ids[i-1]), b=report.positions.get(ids[i]);
    assert(a.x===b.x && a.y+H<=b.y, `Expected ${ids[i]} below ${ids[i-1]} in the same column`);
  }
}

function synthesis(report, id, inputs) {
  assert.deepEqual(sources(report,id), [...inputs].sort());
  const {W,edges}=report.snapshot(), target=report.positions.get(id);
  const points=inputs.map(source=>report.positions.get(source));
  assert(points.every(p=>p.x+W<target.x), `${id} must follow all its inputs`);
  const ys=points.map(p=>p.y);
  assert(target.y>Math.min(...ys) && target.y<Math.max(...ys), `${id} must sit between its inputs`);
  const arrivals=edges.children.filter(el=>el.attrs['data-to']===id)
    .map(el=>pointsOf(el.attrs.d).at(-1)[1]);
  assert.equal(new Set(arrivals).size, inputs.length, `Overlapping arrows into ${id}`);
}

const coordinates = report => [...report.positions].map(([id,{x,y}])=>[id,x,y]);

function replay(events, verify=()=>{}, mobile=false) {
  const report = openReport(events,'',mobile);
  verify(report);
  for (const {seq,node,delegation} of events) {
    report.go(seq);
    assert.equal(report.snapshot().current, node?.id || delegation.scope);
    check(report, events, seq);
  }
  const layout = coordinates(report);
  for (const id of [...report.positions.keys()]) {
    report.select(id);
    assert.deepEqual(coordinates(report), layout, `Selecting ${id} changed the layout`);
    check(report, events, events.length);
    verify(report);
  }
  report.select('R1');
  report.folded.add(events.find(e=>e.node?.parent === 'R1').node.id);
  report.draw();
  check(report, events, events.length);
}

// The main evidence chain stays visible even when another node is selected.
const demo=fixtures.chain();
assert.equal(openReport(demo,'#R1.Q1.F1').snapshot().current,'R1.Q1.F1');
assert.equal(openReport(demo,'#missing').snapshot().current,openReport(demo).snapshot().current);
replay(demo, report=>{
  const chain=['R1.Q1', 'R1.Q1.V1', 'R1.Q1.F1', 'R1.Q1.C1', 'R1.H1',
    'R1.H1.V1', 'R1.H1.RV1', 'R1.S1', 'R1.S1.C1'];
  for (let i=1;i<chain.length;i++) {
    const from=chain[i-1], to=chain[i], inputs=sources(report,to);
    assert(inputs.includes(from), `Missing ${from} → ${to}`);
    const parent=to.slice(0,to.lastIndexOf('.'));
    if (parent!==from) assert(!inputs.includes(parent), `Spurious shortcut ${parent} → ${to}`);
  }
});

// Keep the full set of references in the audit view, but don't draw a
// redundant V1 → C1 shortcut in the default view of V1 → F1 → C1.
const sample=openReport(demo);
assert.deepEqual(sources(sample,'R1.Q1.C1'),['R1.Q1.F1']);
assert.deepEqual(sources(sample,'R1.S1'),['R1.H1.RV1','R1.H1.V1','R1.Q1.F1']);
sample.select('R1.Q1.C1');
assert.deepEqual(sources(sample,'R1.Q1.C1'),['R1.Q1.F1','R1.Q1.V1']);
sample.select('R1');
sample.folded.add('R1.Q1');
sample.draw();
assert.deepEqual(sources(sample,'R1.H1'),['R1.Q1']);
sample.folded.clear();
sample.draw();
assert.deepEqual(sources(sample,'R1.H1'),['R1.Q1.C1']);

// Visits alternate between branches. A late edit must not move the original card.
const ids = ['R1', 'R1.F1', 'R1.F2', 'R1.F2.F1', 'R1.F1.F1', 'R1.F2.F2', 'R1.F1.F2'];
const interleaved = ids.map((id,i)=>({
  action:'create', seq:i+1, at:'2026-01-01T00:00:00Z', agent:'A1',
  node:{id, parent:i ? id.slice(0,id.lastIndexOf('.')) : null, type:i ? 'finding' : 'research',
    author:'A1', title:id, status:'active', evidence:[], relations:[]}
}));
const edit = interleaved[1];
interleaved.push({...edit, action:'update', seq:ids.length+1,
  node:{...edit.node, relations:[{type:'supports',target:'R1.F2.F2'}]}});
replay(interleaved, report=>{
  stacked(report, ['R1.F1','R1.F2']);
  stacked(report, ['R1.F1.F1','R1.F1.F2','R1.F2.F1','R1.F2.F2']);
});
const edited=openReport(interleaved);
const afterEdit=coordinates(edited);
edited.go(ids.length);
assert.deepEqual(coordinates(edited),afterEdit);

// Two parallel checks. F1 follows V2 in time, but the recorded input is V1.
function make(seq, id, type, relations=[], action='create') {
  return {...interleaved[0], seq, action, node:{...interleaved[0].node, id, type, parent:'R1', relations}};
}
// The initial plan precedes the branches, and never replaces an actual input.
const plan=make(2,'R1.M1','methodology',[{type:'plans',target:'R1'}]);
Object.assign(plan.node,{title:'Research plan',short_title:'Methodology',
  detail:'Compare the results of two checks.',status:'completed'});
const planned=[interleaved[0],plan,
  make(3,'R1.Q1','question',[{type:'decomposes',target:'R1'}]),
  make(4,'R1.Q2','question'),
  make(5,'R1.S1','synthesis',['R1.Q1','R1.Q2'].map(target=>({type:'synthesizes',target})))];
for (const mobile of [false,true]) {
  replay(planned, report=>{
    assert.deepEqual(sources(report,'R1.M1'),['R1']);
    stacked(report,['R1.Q1','R1.Q2']);
    for (const id of ['R1.Q1','R1.Q2']) assert.deepEqual(sources(report,id),['R1.M1']);
    synthesis(report,'R1.S1',['R1.Q1','R1.Q2']);
  },mobile);
  assert.equal(openReport(planned,'#R1.M1',mobile).snapshot().current,'R1.M1');
}
const parallel = [
  interleaved[0], make(2,'R1.V1','verification'), make(3,'R1.V2','verification'),
  make(4,'R1.F1','finding'),
  make(5,'R1.F1','finding',[{type:'derives_from',target:'R1.V1'}],'link'),
  make(6,'R1.F2','finding',[{type:'derives_from',target:'R1.V2'}]),
  make(7,'R1.S1','synthesis',['R1.F1','R1.F2'].map(target=>({type:'synthesizes',target})))
];
replay(parallel, report=>{
  stacked(report,['R1.V1','R1.V2']);
  stacked(report,['R1.F1','R1.F2']);
  assert.deepEqual(sources(report,'R1.F1'),['R1.V1']);
  assert.deepEqual(sources(report,'R1.F2'),['R1.V2']);
  synthesis(report,'R1.S1',['R1.F1','R1.F2']);
});
const lateLink = openReport(parallel);
for (const step of [4,5,4]) {
  lateLink.go(step);
  lateLink.select('R1');
  assert.deepEqual(sources(lateLink,'R1.F1'), [step===4 ? 'R1' : 'R1.V1']);
}
// A retrospective reference reverses the order in the log. The replay still
// shows only the information known at each step. A cycle stays out of layout.
const retrospective = [
  interleaved[0], make(2,'R1.F1','finding'), make(3,'R1.V1','verification'),
  make(4,'R1.F1','finding',[{type:'derives_from',target:'R1.V1'}],'link')
];
replay(retrospective, report=>{
  assert.deepEqual(sources(report,'R1.F1'),['R1.V1']);
  assert(report.positions.get('R1.F1').x>report.positions.get('R1.V1').x);
});
const beforeLink=openReport(retrospective);
beforeLink.go(3);
assert.deepEqual(sources(beforeLink,'R1.F1'),['R1']);

// A late supporting reference can point back across columns without turning
// the cited synthesis into a prerequisite for the independent finding.
const support=[...parallel,make(8,'R1.F3','finding',[{type:'supports',target:'R1.S1'}])];
const independent=openReport(support);
check(independent,support,support.length);
assert.equal(independent.positions.get('R1.F3').x, independent.positions.get('R1.V1').x);
assert.deepEqual(sources(independent,'R1.F3'),['R1','R1.S1']);
independent.select('R1');
assert.deepEqual(sources(independent,'R1.F3'),['R1']);

// H5 is a root child in the log, but continues the H2.F3 finding on the map.
// Entire subtrees need room, even where sibling cards occupy different columns.
const checkout=fixtures.checkout();
const hypotheses=['R1.H1','R1.H2','R1.H3','R1.H4'];
function checkCheckout(report) {
  const {H}=report.snapshot(), positions=report.positions;
  const review=report.blocks.get('R1.Q1'), h4=report.blocks.get('R1.H4');
  assert(review.y >= h4.y+h4.h, 'The independent check overlaps a hypothesis');
  const outer=report.blocks.get('R1.H2'), nested=report.blocks.get('R1.H5');
  assert(outer.x<nested.x && outer.x+outer.w>nested.x+nested.w);
  assert(outer.y<nested.y && outer.y+outer.h>nested.y+nested.h);
  stacked(report,hypotheses);
  let bottom=-Infinity;
  for (const id of hypotheses) {
    assert.deepEqual(sources(report,id),['R1.F1']);
    const branches=id==='R1.H2' ? [id,'R1.H5'] : [id];
    const ys=[...positions].filter(([key])=>branches.some(b=>key===b || key.startsWith(b+'.')))
      .map(([,p])=>p.y);
    assert(Math.min(...ys)>=bottom, `Previous branch intrudes into ${id}`);
    bottom=Math.max(...ys)+H;
  }
  for (const id of ['R1.H1','R1.H3','R1.H4']) stacked(report,[id+'.V1',id+'.V2']);
  assert.deepEqual(sources(report,'R1.H5'),['R1.H2.F3']);
  assert(sources(report,'R1.H2.V2').includes('R1.H2.V1'));
  assert(sources(report,'R1.H2.V3').includes('R1.H2.V2'));
  synthesis(report,'R1.S1',['R1.H1.F1','R1.H2.F2','R1.H3.F1','R1.F1']);
  synthesis(report,'R1.S2',['R1.H2.F4','R1.H3.F2','R1.H3.F3','R1.H4.F1','R1.H5.F1']);
}
for (const mobile of [false,true]) replay(checkout,checkCheckout,mobile);

// New checks widen the gap between hypotheses. Folding their parent frees it.
const growing=openReport(checkout);
const gap=()=>growing.positions.get('R1.H3').y-growing.positions.get('R1.H2').y;
const expanded=gap();
growing.go(checkout.find(e=>e.node?.id==='R1.H4').seq);
assert(gap()<expanded);
growing.go(checkout.length);
growing.folded.add('R1.H2');
growing.draw();
check(growing,checkout,checkout.length);
assert(gap()<expanded);
assert.deepEqual(sources(growing,'R1.H5'),['R1.H2']);
console.log('Flow geometry and dependencies OK');
