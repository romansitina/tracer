// node tests/test_review.js — exercise issue selection, review controls and replay.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync(__dirname + '/../skills/tracer/assets/report.html', 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];

class Element {
  children = [];
  attrs = {};
  style = {setProperty() {}};
  classList = {add() {}, remove() {}, toggle() {}};
  setAttribute(key, value) { this.attrs[key] = String(value); }
  append(...items) { this.children.push(...items); }
  prepend(...items) { this.children.unshift(...items); }
  replaceChildren(...items) { this.children = items; }
  set textContent(value) { this.replaceChildren(value); }
  get textContent() { return this.children.map(item=>item.textContent ?? item).join(' '); }
  get visibleText() {
    const items = this.tag==='details' && !this.open ? this.children.filter(e=>e.tag==='summary') : this.children;
    return items.map(item=>item.visibleText ?? item).join(' ');
  }
  focus() {}
  addEventListener() {}
}

const root = {id:'R1', type:'research', title:'Revenue', parent:null, author:'A1',
              status:'active', detail:'', evidence:[], relations:[]};
const method = {...root, id:'R1.M1', type:'methodology', parent:'R1', detail:'Compare prices.',
                status:'completed', relations:[{type:'plans', target:'R1'}]};
const question = {...root, id:'R1.Q1', type:'question', parent:'R1', title:'What changed?'};
const events = [root, method, question, {...question, status:'completed'}, {...root, status:'completed'}]
  .map((node,i)=>({node, seq:i+1, at:new Date(i*1000).toISOString(), agent:'A1',
                  action:['create','create','create','update','finish'][i]}));
const gap = {id:'G1', kind:'gap', title:'Seasonality', layer:1, at:4, nodes:[question.id,root.id],
             criterion:'breadth', rating:'weak', reason:'No comparison available.', recommendation:'Add last year’s data.'};
const praise = {...gap, id:'N1', kind:'observation', title:'Appropriate pricing data', rating:'strong',
                nodes:[method.id], reason:'Consistent price list.', recommendation:'Keep this approach.'};
const review = {id:'v2', reviewer:'Reviewer', summary:'New review', created_at:new Date(6000).toISOString(),
  scores:{quality:100, methodology:75, efficiency:33}, annotations:[gap,praise],
  criteria:[{criterion:'breadth', rating:'strong', nodes:['R1']},
            {criterion:'timing', rating:'weak', nodes:[question.id]}],
  methodology:[{commitment:method.detail, percent:75, nodes:[method.id]}],
  agents:[{agent:'A1', rating:'adequate', nodes:['R1']}]};
const older = {...review, id:'v1', summary:'Previous review', created_at:new Date(5000).toISOString(),
               annotations:[{...gap, kind:'observation', id:'N1', title:'Year-over-year trend'}]};
const reviewLabels = {criteria:{breadth:'Breadth of research', timing:'Timing of conclusions'},
                      kinds:{gap:'Gap'}, ratings:{weak:'Weak', strong:'Strong', adequate:'Adequate'}};

function openReport(reviews, hash='') {
  const ui = new Map(), make = tag=>Object.assign(new Element(),{tag});
  const $ = id=>{ if (!ui.has(id)) ui.set(id,make()); return ui.get(id); };
  const document = {body:make(), getElementById:$, createElement:make, createElementNS:make, addEventListener() {}};
  $('trace-data').textContent = JSON.stringify({events, reviews, reviewLabels, live:false});
  $('results').hidden = true;
  Object.assign($('viewport'), {clientWidth:960, clientHeight:480});
  return vm.runInNewContext(script + '\n;({$,cards,positions,reviewIssues})', {
    document, location:{hash}, window:make(), clearInterval, matchMedia:make, ResizeObserver:class { observe() {} }
  });
}

assert(openReport().$('reviewToggle').hidden);
const single = openReport([review],'#review');
assert(!single.$('reviewPanel').hidden && single.$('reviewVersion').hidden);
assert.equal(single.$('reviewToggle').attrs['aria-label'],'Research review · 3 issues');
assert.equal(single.$('reviewHeading').textContent,'3 issues to address');
const legacy = openReport([review],'#review=gaps');
assert(!legacy.$('reviewPanel').hidden);
assert.equal(legacy.$('reviewContent').textContent,single.$('reviewContent').textContent);

// Check membership by identity, independently of display order.
const {reviewIssues} = single;
const proposal = {...gap,rating:'adequate',at:3};
const early = {...proposal,id:'N2',kind:'early_close'};
const extra = {...proposal,id:'N3',kind:'overwork'};
const critical = {...praise,id:'N4',rating:'critical'};
const weak = {...praise,id:'N5',rating:'weak'};
const unknown = {...praise,id:'N6',rating:'unknown'};
const agent = {...review.agents[0],rating:'weak'};
const methods = [0,75,100,null].map(percent=>({commitment:String(percent),percent,nodes:[method.id]}));
const sample = {...review,annotations:[proposal,early,extra,critical,weak,unknown,praise],
                methodology:methods,agents:[agent]};
function expectIssues(seq, expected) {
  const issues = reviewIssues(sample,seq);
  assert.equal(issues.length,expected.length);
  for (const item of expected) assert(issues.includes(item),JSON.stringify(item));
}
const problems = [proposal,early,extra,critical,weak];
expectIssues(4,problems);
expectIssues(5,[...problems,review.criteria[1],methods[0],methods[1],agent]);

// An aggregate rating covering the same problem must not inflate the list.
const same = {...review.criteria[1],criterion:gap.criterion};
const repeated = {...review,criteria:[same],methodology:[]};
assert.deepEqual(Array.from(reviewIssues(repeated,5)),[gap]);
assert(reviewIssues({...repeated,criteria:[{...same,rating:'critical'}]},5)[0].rating==='critical');
const empty = openReport([{...review,annotations:[praise],criteria:[],methodology:[],
  scores:{quality:null,methodology:null,efficiency:null}}],'#review');
assert.match(empty.$('reviewContent').visibleText,/too little information to assess/);
assert(empty.$('reviewContent').visibleText.includes(praise.title));
assert(!empty.$('reviewContent').visibleText.includes(praise.reason));

// A later positive reopening resolves only the matching early closure.
const reopen = {...early,id:'N7',kind:'reopen',at:4};
const withReopen = (changes,seq=4)=>reviewIssues({...review,annotations:[early,proposal,extra,{...reopen,...changes}]},seq);
assert(withReopen({},3).includes(early));
for (const rating of ['adequate','strong']) {
  const issues = withReopen({rating});
  assert(!issues.includes(early) && issues.includes(proposal) && issues.includes(extra));
}
for (const changes of [{at:3},{rating:'weak'},{criterion:'timing'},{nodes:[root.id,question.id]}])
  assert(withReopen(changes).includes(early));

const {$, cards, positions} = openReport([review, older]);
const content = ()=>$('reviewContent').textContent;
const changeVersion = value=>{ $('reviewVersion').value=value; $('reviewVersion').onchange(); };
const layout = ()=>[...positions].map(([id,{x,y}])=>[id,x,y]);
const original = layout();
assert($('reviewPanel').hidden);
assert.equal(cards.get(question.id).attrs['data-gap'],'G1');
assert.equal(cards.get(question.id).attrs['data-review'],'weak');
assert.equal(cards.get(root.id).attrs['data-review'],undefined);
assert.equal(cards.get(root.id).attrs['data-gap'],undefined);
$('reviewToggle').onclick();
assert.deepEqual(layout(),original);
assert(!$('reviewPanel').hidden && !$('reviewVersion').hidden);
assert.equal($('reviewVersion').value,'v2');
for (const text of ['100%','75%','33%',review.summary,praise.title,'Strong','Adequate','A1'])
  assert(content().includes(text),text);
const visible = $('reviewContent').visibleText;
for (const text of [gap.title,gap.recommendation,'Timing of conclusions',method.detail])
  assert(visible.includes(text),text);
const full = $('reviewContent').children.find(e=>e.className==='reviewFull');
assert(full.open && visible.includes(review.summary) && visible.includes(praise.title));
assert(full.children.filter(e=>e.className==='reviewRow').every(row=>!row.open));
assert(!visible.includes(praise.reason) && !visible.includes(gap.reason));
assert(content().includes(gap.reason));
assert(visible.indexOf(gap.title)<visible.indexOf('100%'));
cards.get(question.id).onclick();
assert.match($('inspector').visibleText,/Add last year’s data.*No comparison available/);
$('inspector').children.find(e=>e.className==='reviewBack').onclick();
assert(!$('reviewPanel').hidden);

// The question already exists at step 3. Its review must wait for step 4.
$('prev').onclick();
assert.equal(Number($('scrub').value),4);
assert.match(content(),/Seasonality/);
assert.doesNotMatch(content(),/New review|100%|Timing of conclusions|Compare prices/);
assert.equal(cards.get(method.id).attrs['data-review'],undefined);
assert.equal(cards.get(question.id).attrs['data-gap'],'G1');
$('prev').onclick();
assert.equal(cards.get(question.id).attrs['data-gap'],undefined);
assert.doesNotMatch(content(),/Seasonality|Add last year’s data/);
assert.match(content(),/No issues recorded through this step/);
$('last').onclick();

assert.match(content(),/Timing of conclusions/);
assert.match(content(),/Seasonality/);
changeVersion('v1');
assert.match(content(),/Previous review/);
assert.match(content(),/Year-over-year trend/);
assert.doesNotMatch(content(),/Seasonality/);
assert.equal(cards.get(question.id).attrs['data-gap'],undefined);
changeVersion('v2');
assert.equal(cards.get(question.id).attrs['data-gap'],'G1');
$('reviewClose').onclick();
assert($('reviewPanel').hidden);
assert.equal(cards.get(question.id).attrs['data-review'],undefined);
assert.equal(cards.get(question.id).attrs['data-gap'],undefined);
assert.deepEqual(layout(),original);

// Changing only plan compliance must leave the entire research assessment intact.
const split = {...review,id:'split',schema_version:2,rubric_version:2,research_digest:'research',
  annotations:[gap],methodology_reviewer:'Plan reviewer',methodology_summary:'Prices were not compared.',
  scores:{...review.scores,methodology:25},
  methodology:[0,50,null].map((percent,i)=>({
    commitment:[method.detail,'Check volume.','Check costs.'][i],percent,
    nodes:[[root.id],[question.id],[method.id]][i],reason:'Evidence of completion.',recommendation:'Collect missing data.'
  }))};
const compliant = {...split,id:'compliant',methodology_summary:'Plan followed.',
  scores:{...split.scores,methodology:100},methodology:split.methodology.map(m=>({...m,percent:100}))};
const mixed = openReport([split,compliant,{...older,schema_version:1}],'#review');
const panel = mixed.$('reviewContent');
const part = name=>panel.children.find(e=>e.className===name);
const switchTo = id=>{
  mixed.$('reviewVersion').value=id;
  mixed.$('reviewVersion').onchange();
};
const researchView = ()=>({
  content:panel.children.filter(e=>e.className!=='reviewMethodology').map(e=>e.textContent),
  heading:mixed.$('reviewHeading').textContent,count:mixed.$('reviewCount').textContent,
  markers:[...mixed.cards].map(([id,c])=>[id,c.attrs['data-review'],c.attrs['data-gap'],c.title,c.textContent])
});
const baseline = researchView();
assert.equal(Number(baseline.count),2);
assert.match(baseline.content.join(' '),/Seasonality.*Timing of conclusions/);
assert.equal(mixed.cards.get(root.id).attrs['data-review'],undefined);
assert.equal(mixed.cards.get(method.id).attrs['data-review'],undefined);
assert.equal(mixed.cards.get(question.id).attrs['data-gap'],'G1');
assert.equal(part('reviewScores').textContent,'Quality 100% Efficiency 33%');
assert(part('reviewFull').open && part('reviewFull').visibleText.includes(split.summary));
assert.doesNotMatch(part('reviewFull').textContent,/Methodology|Compare prices|Plan reviewer/);
const plan = part('reviewMethodology');
assert(!plan.open);
assert.match(plan.visibleText,/Methodology adherence.*25%.*1 unmet · 1 partly met · 1 not assessed/);
assert(!plan.visibleText.includes(split.methodology_summary));
plan.open=true;
for (const text of [split.methodology_summary,split.methodology_reviewer,method.detail,'2 of 3 assessed'])
  assert(plan.visibleText.includes(text),text);
assert(!plan.visibleText.includes(split.methodology[0].reason));
const planLink = plan.children.find(e=>e.className==='reviewLinks').children[0];
assert(planLink.textContent.includes(method.id));
planLink.onclick();
assert(mixed.$('inspector').textContent.includes(method.detail));
mixed.$('inspector').children.find(e=>e.className==='reviewBack').onclick();
switchTo(compliant.id);
assert.deepEqual(researchView(),baseline);
assert.match(part('reviewMethodology').visibleText,/100%.*0 unmet · 0 partly met/);
mixed.$('prev').onclick();
assert.doesNotMatch(panel.textContent,/Methodology adherence|Plan reviewer|Plan followed|New review|100%/);
mixed.$('last').onclick();
switchTo(older.id);
assert.match(panel.visibleText,/This older review combines research and methodology.*Previous review/);
assert.equal(mixed.cards.get(method.id).attrs['data-review'],'methodology');
assert.match(single.$('reviewContent').visibleText,/This older review combines research and methodology/);

for (const percent of [null,0]) {
  const onlyPlan = openReport([{...split,annotations:[],criteria:[],
    scores:{quality:null,efficiency:null,methodology:percent},methodology:[{...split.methodology[0],percent}]}],'#review');
  const visible = onlyPlan.$('reviewContent').visibleText;
  assert(onlyPlan.$('reviewCount').hidden);
  assert.match(visible,/too little information to assess/);
  assert.match(visible,percent==null ? /Not assessed.*0 unmet.*1 not assessed/ : /0%.*1 unmet/);
}
const noPlan = openReport([{...split,methodology:[],methodology_summary:null,methodology_reviewer:null,
  scores:{...split.scores,methodology:null}}],'#review');
assert.doesNotMatch(noPlan.$('reviewContent').textContent,/Methodology adherence|null/);
console.log('Review issues, separate methodology, versions and replay OK');
