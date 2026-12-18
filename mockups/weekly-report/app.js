const jobs = window.MOCK_JOBS || [];
const $ = id => document.getElementById(id);
const escapeHTML = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
jobs.sort((a,b)=>(a.deadline || '9999').localeCompare(b.deadline || '9999'));

// Count each posting once per keyword, using only the selected section.
const keywordRules = [
  ['Python', /\bpython\b/i], ['LLM', /\bllms?\b|대규모\s*언어\s*모델/i],
  ['SQL', /\bsql\b/i], ['API', /\bapis?\b/i], ['Docker', /\bdocker\b/i],
  ['AWS', /\baws\b/i], ['RAG', /\brag\b|검색\s*증강/i],
  ['PyTorch', /\bpytorch\b/i], ['Git', /\bgit\b|github/i],
  ['Linux', /\blinux\b|\bunix\b/i], ['FastAPI', /\bfastapi\b/i],
  ['LangChain', /\blangchain\b/i], ['머신러닝', /머신\s*러닝|machine\s*learning|\bml\b/i],
  ['모델 학습', /모델[^\n.]{0,15}학습|모델[^\n.]{0,15}훈련|파인\s*튜닝|fine[ -]?tun/i],
  ['데이터 전처리', /데이터[^\n.]{0,12}전처리|data\s*preprocess/i],
  ['파이프라인', /파이프라인|pipeline/i], ['배포', /배포|deploy/i],
  ['모니터링', /모니터링|monitor/i], ['성능 개선', /성능[^\n.]{0,12}(개선|최적화)|최적화/i],
  ['데이터 분석', /데이터[^\n.]{0,8}분석|data\s*analy/i],
  ['문제 해결', /문제\s*해결/i], ['협업', /협업|커뮤니케이션|의사소통/i],
];
function collectKeywords(sectionTitle, source = jobs) {
  return keywordRules.map(([name, pattern]) => {
    const matches = source.flatMap(job => {
      const text = job.sections.filter(s => s.title.replace(/\s/g,'') === sectionTitle).map(s => s.text).join('\n');
      if (!pattern.test(text)) return [];
      const excerpt = text.split('\n').find(line => pattern.test(line)).replace(/^[-•]\s*/, '').trim();
      return [{id:job.id, company:job.company, excerpt}];
    });
    return {name, matches, count:matches.length};
  }).filter(row => row.count >= 2).sort((a,b) => b.count-a.count).slice(0,6);
}
function renderKeywords(target, sectionTitle) {
  $(target).innerHTML = collectKeywords(sectionTitle).map(row => `<details><summary><span class="keyword-name">${escapeHTML(row.name)}</span><span class="keyword-count">${row.count}개</span></summary><div class="keyword-sources">${row.matches.map(match => `<button class="evidence" data-job="${escapeHTML(match.id)}"><strong>${escapeHTML(match.company)}</strong><span>${escapeHTML(match.excerpt)}</span></button>`).join('')}</div></details>`).join('') || '<p class="empty">반복된 키워드가 없습니다.</p>';
}
function renderJobs() {
  const query = $('searchInput').value.trim().toLocaleLowerCase();
  const filter = $('keywordFilter').value;
  const visible = jobs.filter(j => (filter==='all' || j.keyword===filter) && `${j.company} ${j.title} ${j.keyword}`.toLocaleLowerCase().includes(query));
  $('resultCount').textContent = `${visible.length}개`;
  $('jobs').innerHTML = visible.map(job => `<button class="job" data-job="${escapeHTML(job.id)}"><span><span class="job-name">${escapeHTML(job.title)}</span><span class="job-company">${escapeHTML(job.company)}</span></span><span class="job-date">${escapeHTML(job.deadline ? job.deadline.slice(5).replace('-','.') : '채용시')}</span></button>`).join('') || '<p class="empty">검색 결과가 없습니다.</p>';
}
function sectionBody(text) {
  const lines = text.split('\n').map(s => s.trim()).filter(Boolean);
  if (lines.every(line => /^[-•]\s/.test(line))) return `<ul>${lines.map(line => `<li>${escapeHTML(line.replace(/^[-•]\s*/,''))}</li>`).join('')}</ul>`;
  return `<p>${escapeHTML(text).replace(/\n/g,'<br>')}</p>`;
}
function showJob(id) {
  const job = jobs.find(j => j.id === id);
  if (!job) return;
  const sections = job.sections.map(s => `<h3>${escapeHTML(s.title)}</h3>${sectionBody(s.text)}`).join('');
  let source = '';
  try {
    const url = new URL(job.link);
    if (url.protocol === 'https:') source = `<a class="source-link" href="${escapeHTML(url.href)}" target="_blank" rel="noopener noreferrer">원문 보기 ↗</a>`;
  } catch { /* The stored summary remains readable without a source URL. */ }
  $('dialogLabel').textContent = job.company;
  $('dialogBody').innerHTML = `<h2 id="dialogTitle">${escapeHTML(job.title)}</h2><p class="detail-meta">${escapeHTML(job.location)} · ${escapeHTML(job.career)} · ${escapeHTML(job.deadline || '채용시 마감')}</p>${source}${sections}`;
  $('detailDialog').showModal();
}
if (document.body.dataset.page === 'report') {
  renderKeywords('requirementKeywords', '필수요건');
  renderKeywords('responsibilityKeywords', '주요업무');
} else {
  renderJobs();
  $('searchInput').addEventListener('input', renderJobs);
  $('keywordFilter').addEventListener('change', renderJobs);
}
document.addEventListener('click', event => {
  const button = event.target.closest('[data-job]');
  if (button) showJob(button.dataset.job);
});
$('closeDialog').addEventListener('click', () => $('detailDialog').close());
$('detailDialog').addEventListener('click', event => {
  if (event.target !== $('detailDialog')) return;
  const rect = event.target.getBoundingClientRect();
  if (event.clientX<rect.left || event.clientX>rect.right || event.clientY<rect.top || event.clientY>rect.bottom) event.target.close();
});
$('themeToggle').addEventListener('click', () => {
  const dark = document.body.classList.toggle('dark');
  $('themeToggle').setAttribute('aria-pressed', String(dark));
});
