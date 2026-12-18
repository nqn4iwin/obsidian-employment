const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function loadPage(page, filename) {
  const html = fs.readFileSync(path.join(__dirname, filename), 'utf8');
  const elements = new Map([...html.matchAll(/id="([^"]+)"/g)].map(match => [match[1], {
    innerHTML: '', textContent: '', value: match[1] === 'keywordFilter' ? 'all' : '', open: false,
    addEventListener() {}, setAttribute() {},
    showModal() { this.open = true; }, close() { this.open = false; },
  }]));
  const context = vm.createContext({
    window: {}, URL,
    document: { getElementById: id => elements.get(id) || null, addEventListener() {}, body: {dataset:{page}, classList:{toggle(){return true;}}} },
  });
  for (const file of ['jobs.js','app.js']) vm.runInContext(fs.readFileSync(path.join(__dirname,file),'utf8'),context);
  return {context, elements};
}
const report = loadPage('report', 'index.html');
assert.equal((report.elements.get('requirementKeywords').innerHTML.match(/<details>/g)||[]).length, 6);
assert.equal((report.elements.get('responsibilityKeywords').innerHTML.match(/<details>/g)||[]).length, 6);
vm.runInContext(`
  const fixture = [
    {id:'1', company:'A', sections:[{title:'필수 요건', text:'Python Python'},{title:'우대 요건',text:'Docker'},{title:'주요 업무',text:'SQL'}]},
    {id:'2', company:'B', sections:[{title:'필수 요건', text:'python'},{title:'팀 소개',text:'Docker'}]},
    {id:'3', company:'C', sections:[{title:'주요 업무', text:'Python Docker'}]},
  ];
  const counts = collectKeywords('필수요건', fixture);
  if (counts.length !== 1 || counts[0].name !== 'Python' || counts[0].count !== 2) throw Error('Count must use selected sections and unique postings');
`, report.context);
const postings = loadPage('postings', 'postings.html');
assert.equal(postings.elements.get('resultCount').textContent, '18개');
postings.elements.get('keywordFilter').value = 'FDE';
vm.runInContext('renderJobs()', postings.context);
assert.equal(postings.elements.get('resultCount').textContent, postings.context.window.MOCK_JOBS.filter(j=>j.keyword==='FDE').length+'개');
postings.elements.get('searchInput').value = 'no-such-company-xyz';
vm.runInContext('renderJobs()',postings.context);
assert.equal(postings.elements.get('resultCount').textContent,'0개');
vm.runInContext('showJob(jobs[0].id)',postings.context);
assert.equal(postings.elements.get('detailDialog').open,true);
assert.match(postings.elements.get('dialogBody').innerHTML,/rel="noopener noreferrer"/);
assert.equal(vm.runInContext("escapeHTML('<script>')",postings.context),'&lt;script&gt;');
for(const {context} of [report,postings]) vm.runInContext('showJob(jobs[0].id)',context);
console.log('PASS: separate pages, section-specific keyword counts, unique posting counts, filters, search, popups, HTML escaping');
console.log('Requirements:',vm.runInContext("collectKeywords('필수요건').map(r=>r.name+': '+r.count).join(', ')",report.context));
console.log('Responsibilities:',vm.runInContext("collectKeywords('주요업무').map(r=>r.name+': '+r.count).join(', ')",report.context));
