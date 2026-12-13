'use strict';

const byId = id => document.getElementById(id);
const runs = JSON.parse(byId('data').textContent);
const colors = {Python: '#067c66', Swift: '#495bc1'};
const unique = list => [...new Set(list)].sort((a,b) => a.localeCompare(b, 'en', {numeric:true}));
const apps = unique(runs.flatMap(r => r.cases.map(c => c.app)));
const runtimes = unique(runs.map(r => r.runtime));
const seconds = value => value == null ? '—' : value.toFixed(1) + 's';
const percent = value => value == null ? '—' : (value * 100).toFixed(1).replace('.0', '') + '%';
const date = run => run.when.slice(0, 10);
const passed = cases => cases.filter(c => c.outcome === 'passed');
const executed = cases => cases.filter(c => c.outcome !== 'skipped');
const rate = cases => executed(cases).length ? passed(cases).length / executed(cases).length : null;
const label = test => test.split('::').pop().split('/').pop().replace(/^test_?/, '')
  .replaceAll('_', ' ').replace(/([a-z])([A-Z])/g, '$1 $2').replace(/^./, c => c.toUpperCase());
const median = values => {
  if (!values.length) return null;
  const sorted = [...values].sort((a,b) => a-b);
  const mid = Math.floor(sorted.length / 2);
  return (sorted[mid] + sorted[Math.floor((sorted.length - 1) / 2)]) / 2;
};

// Everything from a run manifest is inserted as text. Links are local paths from the generator.
function el(tag, cls, ...children) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  node.append(...children);
  return node;
}
function table(id, titles, rows, empty) {
  byId(id).replaceChildren(rows.length ? el('table', '',
    el('thead', '', el('tr', '', ...titles.map(name => el('th', '', name)))),
    el('tbody', '', ...rows.map(row => el('tr', '', ...row.map(cell => el('td', '', cell)))))
  ) : el('p', '', empty));
}
function key(runner) {
  const node = el('span', 'key', runner);
  node.style.setProperty('--color', colors[runner]);
  return node;
}
function metric(name, value, caption) {
  return el('div','metric', el('span','',name), el('strong','',value), el('p','',caption));
}
function appSummary(cases, versions) {
  const rows = unique(cases.map(c => c.app)).map(name => {
    const group = cases.filter(c => c.app === name);
    return [name, ...versions.map(os => {
      const sample = group.filter(c => c.runtime === os);
      const value = rate(sample);
      const color = value == null ? 'muted' : value >= .95 ? 'good' : value >= .8 ? 'fair' : 'poor';
      const cell = el('span', 'cell ' + color, percent(value));
      cell.title = passed(sample).length + ' passed of ' + executed(sample).length + ' executed';
      return cell;
    })];
  });
  table('matrix', ['App', ...versions.map(v => 'iOS ' + v)], rows, 'No app results in this selection.');
}
function performanceSummary(cases) {
  const sample = passed(cases);
  const runners = Object.keys(colors).map(name => {
    const tests = sample.filter(c => c.runner === name);
    return {name, count:tests.length, duration:median(tests.map(c => c.seconds))};
  });
  const scale = Math.max(...runners.map(r => r.duration || 0), .001);
  byId('runners').replaceChildren();
  for (const r of runners) {
    const fill = el('i');
    fill.style.width = (100 * (r.duration || 0) / scale) + '%';
    fill.style.setProperty('--color', colors[r.name]);
    byId('runners').append(el('div','barhead',key(r.name),
      el('span','',r.count + ' passed · ' + seconds(r.duration))), el('div','bar',fill));
  }
  byId('runners').append(el('p','','Python includes setup and teardown. Swift uses XCTest duration. Test selections can differ.'));
  const py = sample.filter(c => c.runner === 'Python' && c.setup != null);
  const total = py.reduce((sum,c) => sum + c.seconds, 0);
  const setup = py.reduce((sum,c) => sum + c.setup, 0);
  const ops = new Map();
  for (const c of py) {
    for (const [name, value] of Object.entries(c.operations)) {
      if (!name.startsWith('setup · ')) continue;
      if (!ops.has(name)) ops.set(name, []);
      ops.get(name).push(value);
    }
  }
  const details = [...ops].map(([name, values]) => [name.slice(8), median(values), values.length]);
  byId('operations').replaceChildren(el('p','', total ?
    percent(setup/total) + ' of recorded time · ' + seconds(median(py.map(c => c.setup))) + ' median setup' :
    'No Python setup samples in this selection.'));
  if (details.length) {
    for (const [name, value, count] of details.sort((a,b) => b[1]-a[1])) {
      byId('operations').append(el('div','barhead', name, el('span','',seconds(value) + ' · n=' + count)));
    }
  } else if (total) {
    byId('operations').append(el('p','','New runs add per-operation timings.'));
  }
}
function stability(cases) {
  const groups = new Map();
  for (const c of executed(cases)) {
    const id = JSON.stringify([c.test, c.target, c.runtime, c.runner]);
    if (!groups.has(id)) groups.set(id, []);
    groups.get(id).push(c);
  }
  const ranked = [];
  for (const group of groups.values()) {
    const flips = group.filter((c,i) => i && c.outcome !== group[i-1].outcome).length;
    if (flips) ranked.push({group, flips, failures:group.length - passed(group).length});
  }
  ranked.sort((a,b) => b.flips - a.flips || b.failures/b.group.length - a.failures/a.group.length || b.group.length-a.group.length);
  const rows = ranked.map(({group,flips,failures}) => {
    const first = group[0];
    const trail = el('div','series', ...group.slice(-18).map(c => el('i', c.outcome === 'failed' ? 'fail' : '')));
    trail.title = group.slice(-18).map(c => c.outcome[0].toUpperCase()).join('');
    trail.setAttribute('aria-label', trail.title);
    const name = el('div','test', label(first.test), el('small','', first.app + ' · ' + first.runner + ' · iOS ' + first.runtime + ' · ' + first.target));
    name.title = first.test;
    return [name, String(flips), failures + ' / ' + group.length, trail];
  });
  table('flaky', ['Test and target','Flips','Failures','Last 18 outcomes'], rows, 'No test both passed and failed on the same target.');
}
let failures = [];
let visible = 10;
function renderFailures() {
  const query = byId('search').value.trim().toLowerCase();
  const filtered = failures.filter(f => [f.test, f.app, f.runtime, f.runner, f.target, f.issue].join(' ').toLowerCase().includes(query));
  const rows = filtered.slice(0, visible).map(f => {
    const reason = f.issue ? 'Infrastructure' : f.phases.join(' + ');
    const title = f.issue ? f.issue.replaceAll('_', ' ') : label(f.test);
    const description = [f.app, f.runner, 'iOS ' + f.runtime, f.target].filter(Boolean).join(' · ');
    const time = f.when.slice(0,16).replace('T',' ');
    const links = Object.entries(f.links).map(([name,path]) => {
      const a = el('a','',name);
      a.href = path;
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      return a;
    });
    return el('details','',el('summary','',el('small','',time),
      el('div','test',title, el('small','',description)), el('span','badge ' + (f.issue ? 'fair' : 'poor'),reason)),
      el('div','evidence',...links));
  });
  byId('failures').replaceChildren(...(rows.length ? rows : [el('p','','No matching failures.')]));
  byId('more').hidden = visible >= filtered.length;
}

let durationMode = false;
let selected = [];
function plot() {
  byId('rates').setAttribute('aria-pressed', String(!durationMode));
  byId('times').setAttribute('aria-pressed', String(durationMode));
  byId('chartTitle').textContent = durationMode ? 'Median test duration by run' : 'Pass rate by run';
  const box = byId('plot');
  const points = selected.map(r => ({...r, value: durationMode ?
    median(passed(r.cases).map(c => c.seconds)) : rate(r.cases)})).filter(p => p.value != null);
  const runners = unique(points.map(p => p.runner));
  byId('legend').replaceChildren(...runners.map(key), durationMode ?
    'Passing tests only · chronological run order' : 'Skipped tests excluded · chronological run order');
  if (!points.length) {
    box.replaceChildren(el('p','','No matching measurements.'));
    return;
  }
  const width = Math.max(245, box.clientWidth);
  const height = 193;
  const top = durationMode ? Math.max(1, Math.ceil(Math.max(...points.map(p => p.value)))) : 1;
  const format = durationMode ? seconds : percent;
  const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('viewBox', '0 0 ' + width + ' ' + height);
  svg.setAttribute('aria-label', byId('chartTitle').textContent);
  function draw(tag, attrs, text) {
    const n = document.createElementNS(svg.namespaceURI,tag);
    for (const [name,value] of Object.entries(attrs)) n.setAttribute(name,value);
    if (text) n.textContent = text;
    svg.append(n);
    return n;
  }
  const left = durationMode ? 58 : 42;
  const right = width - 12;
  for (let i=0; i<=4; i++) {
    const y = 8 + 38*i;
    draw('line',{x1:left,x2:right,y1:y,y2:y,stroke:'#dbe5e6','stroke-dasharray':'3 4'});
    draw('text',{x:left-8,y:y+4,'text-anchor':'end'},format(top*(1-i/4)));
  }
  const tip = el('div','tip');
  tip.hidden = true;
  const labels = width > 720 ? 6 : width > 410 ? 4 : 2;
  points.forEach((p,i) => {
    p.x = left + (right-left) * (points.length===1 ? .5 : i/(points.length-1));
    p.y = 160 - p.value/top*152;
  });
  const tickIndices = unique(Array.from({length:labels},(_,i) => String(Math.round(i*(points.length-1)/(labels-1)))));
  for (const index of tickIndices) {
    const p = points[index];
    draw('text',{x:p.x,y:185,'text-anchor':p.x===left?'start':p.x===right?'end':'middle'},date(p).slice(5));
  }
  for (const runner of runners) {
    const set = points.filter(p => p.runner === runner);
    draw('polyline',{points:set.map(p => p.x+','+p.y).join(' '),fill:'none',stroke:colors[runner],'stroke-width':1.7,'stroke-linejoin':'round',opacity:.8});
  }
  for (const p of points) {
    const dot = draw('circle',{cx:p.x,cy:p.y,r:points.length>70 ? 2.7 : 4,fill:colors[p.runner],stroke:'white','stroke-width':.8});
    const show = () => {
      tip.textContent = [date(p), p.runner, 'iOS '+p.runtime, format(p.value), executed(p.cases).length+' tested'].join(' · ');
      tip.hidden = false;
      tip.style.left = Math.max(0, Math.min(width - tip.offsetWidth, p.x-50))+'px';
      tip.style.top = (p.y > 92 ? p.y - tip.offsetHeight - 7 : p.y+9)+'px';
    };
    dot.addEventListener('pointerenter', show);
    dot.addEventListener('click', show);
    dot.addEventListener('pointerleave', () => { tip.hidden=true; });
  }
  box.replaceChildren(svg,tip);
}
function render() {
  const {app, runner, runtime} = Object.fromEntries(['app','runner','runtime'].map(id => [id,byId(id).value]));
  selected = [];
  failures = [];
  const cases = [];
  for (const r of runs) {
    if ((runner && r.runner !== runner) || (runtime && r.runtime !== runtime)) continue;
    const matches = r.cases.filter(c => !app || c.app === app);
    if (!matches.length && (!r.issue || app)) continue;
    selected.push({...r, cases:matches});
    if (r.issue) failures.push(r);
    for (const c of matches) {
      cases.push({...c, target:r.target, runner:r.runner,runtime:r.runtime});
      if (c.outcome === 'failed') failures.push({...r,...c,links:{...c.links,...r.links}});
    }
  }
  const count = selected.length;
  byId('range').textContent = count ? count + ' runs · ' + date(selected[0]) + ' to ' + date(selected[count-1]) : 'No matching runs';
  byId('empty').hidden = count > 0;
  byId('empty').textContent = runs.length ? 'No runs match these filters. Reset to see all results.' : 'No completed device runs found. Run a smoke suite and regenerate this report.';
  byId('report').hidden = !count;
  if (!count) return;
  const actual = executed(cases);
  const successful = passed(cases);
  const failed = actual.length - successful.length;
  const issues = selected.filter(r => r.issue).length;
  const versions = unique(cases.map(c => c.runtime));
  byId('metrics').replaceChildren(
    metric('Pass rate',percent(rate(cases)),successful.length + ' of ' + actual.length + ' executed'),
    metric('Test failures',String(failed),issues + ' infrastructure errors'),
    metric('Median duration', seconds(median(successful.map(c => c.seconds))), 'Per passing test'),
    metric('Applications',String(unique(cases.map(c => c.app).filter(a => a !== 'Other')).length),versions.filter(v => v!=='unknown').length + ' iOS versions')
  );
  plot();
  appSummary(cases, versions);
  performanceSummary(cases);
  stability(cases);
  failures.reverse();
  visible = 10;
  renderFailures();
}
for (const [id,values] of [['app',apps],['runtime',runtimes],['runner',unique(runs.map(r => r.runner))]]) {
  const control = byId(id);
  for (const value of values) control.add(new Option((id==='runtime' ? 'iOS ' : '') + value, value));
  control.addEventListener('change',render);
}
byId('filters').addEventListener('reset',() => {
  byId('search').value = '';
  durationMode = false;
  setTimeout(render, 0);
});
byId('rates').onclick = () => { durationMode = false; plot(); };
byId('times').onclick = () => { durationMode = true; plot(); };
byId('search').oninput = () => { visible = 10; renderFailures(); };
byId('more').onclick = () => { visible += 10; renderFailures(); };
window.addEventListener('resize', () => { if (selected.length) plot(); });
render();
