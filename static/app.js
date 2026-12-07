let state={clubs:[],matches:[],criteria:[],tournaments:{}};
const $=id=>document.getElementById(id); const fmt=n=>Number(n||0).toFixed(2); const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function api(url,opts={}){const r=await fetch(url,opts);let d={};try{d=await r.json()}catch{}if(r.status===401){location.replace('/login');throw new Error('Требуется вход')}if(!r.ok)throw new Error(d.detail||'Ошибка запроса');return d}
function toast(s){const t=$('toast');t.textContent=s;t.classList.add('show');setTimeout(()=>t.classList.remove('show'),2400)}
async function load(){state=await api('/api/bootstrap');renderAll()}
function renderAll(){renderTable();renderMatches();renderAdjustments();fillForm();fillAdjustmentForm();renderCriteria();renderTournaments();$('clubCount').textContent=state.clubs.length;$('matchCount').textContent=state.matches.length;$('totalAdded').textContent=fmt(state.clubs.reduce((s,c)=>s+c.added,0))}

// AFI v0.2.3 — сортировка рейтинга: по умолчанию меньше баллов = выше
function scoreView(c,rank,all){const lo=Math.min(...all.map(x=>Number(x.score))),hi=Math.max(...all.map(x=>Number(x.score)));const ratio=hi>lo?(Number(c.score)-lo)/(hi-lo):0;const tone=all.length>1&&hi>lo?(ratio<=.25?'best':ratio>=.75?'worst':''):'';return `<span class="score-value ${tone}">${fmt(c.score)}</span><span class="score-track ${tone}" aria-hidden="true"><i style="width:${Math.max(4,Math.min(100,ratio*100))}%"></i></span>`}
function renderTable(){
  const q=($('clubSearch')?.value||'').toLowerCase();
  const total=c=>Number(c.score);
  const ranked=state.clubs.slice().sort((a,b)=>total(a)-total(b)||String(a.name).localeCompare(String(b.name),'ru')||a.id-b.id);
  const ranks=new Map(ranked.map((c,i)=>[c.id,i+1]));
  const rows=ranked.filter(c=>c.name.toLowerCase().includes(q));
  $('clubRows').innerHTML=rows.map((c,i)=>`<tr><td class="rank">${ranks.get(c.id)}</td><td class="club-name">${esc(c.name)}</td><td>${fmt(c.initial_score)}</td><td class="${c.added<0?'negative':c.added>0?'positive':'muted'}">${c.added===0?'—':(c.added>0?'+':'')+fmt(c.added)}</td><td class="score">${scoreView(c,ranks.get(c.id),ranked)}</td><td><button class="delete" title="Удалить клуб" onclick="removeClub(${c.id})">×</button></td></tr>`).join('')||'<tr><td colspan="6" class="muted">Ничего не найдено</td></tr>'
}

function fillAdjustmentForm(){const el=$('adjustClub');if(el)el.innerHTML=state.clubs.map(c=>`<option value="${c.id}">${esc(c.name)}</option>`).join('')}
function renderAdjustments(){const body=$('adjustmentRows');if(!body)return;const items=state.adjustments||[];body.innerHTML=items.map(a=>`<tr><td>${esc(a.created_at)}</td><td class="club-name">${esc(a.club)}</td><td class="${a.amount>=0?'positive':'negative'}">${a.amount>0?'+':''}${fmt(a.amount)}</td><td>${esc(a.reason)}</td><td>${a.is_void?'<span class="pill">Отменена</span>':'<span class="pill">Активна</span>'}</td><td>${a.is_void?'—':`<button class="delete" title="Отменить операцию" onclick="voidAdjustment(${a.id})">↶</button>`}</td></tr>`).join('');$('emptyAdjustments').style.display=items.length?'none':'block'}
$('adjustmentForm')?.addEventListener('submit',async e=>{e.preventDefault();const payload={club_id:Number($('adjustClub').value),operation:$('adjustOperation').value,amount:Number($('adjustAmount').value),reason:$('adjustReason').value.trim()};try{const d=await api('/api/adjustments',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});toast(`Корректировка сохранена: ${d.amount>0?'+':''}${fmt(d.amount)} AFI`);$('adjustAmount').value='1.5';$('adjustReason').value='Ручная корректировка';await load()}catch(err){toast(err.message)}});
async function voidAdjustment(id){if(!confirm('Отменить эту ручную корректировку? Запись останется в журнале, а баллы будут исключены из рейтинга.'))return;try{await api('/api/adjustments/'+id,{method:'DELETE'});await load();toast('Корректировка отменена')}catch(e){toast(e.message)}}
function renderMatches(){ $('matchRows').innerHTML=state.matches.map(m=>{const x=m.stats||{};const stat=x.xg_for!=null?`<span class="muted small">xG ${x.xg_for} : ${x.xg_against}</span>`:x.shots!=null?`<span class="muted small">Удары ${x.shots??'—'} · В створ ${x.target??'—'}</span>`:'';return `<tr><td>${esc(m.date||'—')}</td><td class="club-name">${esc(m.club)}</td><td>${esc(m.opponent)}</td><td><span class="pill">${m.goals_for}:${m.goals_against} · ${{W:'П',D:'Н',L:'Пор'}[m.result]}</span></td><td>${esc(m.tournament)}<br><span class="muted small">${esc(m.source||'manual')}</span></td><td>${stat}<br><span class="positive">+${fmt(m.total_points)}</span> <span class="muted small">(${fmt(m.base_points)} × ${m.multiplier})</span></td><td><button type="button" class="btn secondary" onclick="editMatchNotes(${m.id})" title="Редактировать комментарий">✎</button> <button class="delete" onclick="removeMatch(${m.id})" title="Удалить матч">×</button></td></tr>`}).join('');$('emptyMatches').style.display=state.matches.length?'none':'block'}
function fillForm(){ $('club_id').innerHTML=state.clubs.map(c=>`<option value="${c.id}">${esc(c.name)}</option>`).join('');$('tournament').innerHTML=Object.keys(state.tournaments).map(t=>`<option>${esc(t)}</option>`).join('');$('eventChecks').innerHTML=state.criteria.filter(c=>!['loss_equal','loss_stronger','loss_weaker','loss_underdog','draw_underdog','home_loss','heavy_loss','big_chances_missed'].includes(c.key)).map(c=>`<label class="check-item"><input type="checkbox" value="${esc(c.key)}" class="event-check"> ${esc(c.name)} <span class="muted">+${fmt(c.points)}</span></label>`).join('');['result','opponent_level','goals_for','goals_against','is_home','big_chances_missed','tournament'].forEach(id=>$(id).addEventListener('change',preview));$('eventChecks').addEventListener('change',preview);preview()}
function calculatePreview(){const val=id=>$(id).value;const criteria=Object.fromEntries(state.criteria.filter(c=>c.enabled).map(c=>[c.key,Number(c.points)]));let p=0;const res=val('result'),lvl=val('opponent_level');if(res==='L'){p+=criteria[{stronger:'loss_stronger',equal:'loss_equal',weaker:'loss_weaker',underdog:'loss_underdog'}[lvl]]||0;if($('is_home').checked)p+=criteria.home_loss||0;if(Number(val('goals_against'))-Number(val('goals_for'))>=3)p+=criteria.heavy_loss||0;if(Number(val('goals_for'))-Number(val('goals_against'))>=2)p+=criteria.blown_lead||0}else if(res==='D'&&lvl==='underdog')p+=criteria.draw_underdog||0;document.querySelectorAll('.event-check:checked').forEach(x=>p+=criteria[x.value]||0);p+=Number(val('big_chances_missed'))*(criteria.big_chances_missed||0);const mult=Number(state.tournaments[val('tournament')]??1);return {p,mult,total:p*mult}}
function preview(){if(!state.criteria.length)return;const x=calculatePreview();$('previewScore').textContent='+'+fmt(x.total);}
$('matchForm').addEventListener('submit',async e=>{e.preventDefault();const events=[...document.querySelectorAll('.event-check:checked')].map(x=>x.value);const payload={date:$('date').value,club_id:Number($('club_id').value),opponent:$('opponent').value,result:$('result').value,goals_for:Number($('goals_for').value),goals_against:Number($('goals_against').value),opponent_level:$('opponent_level').value,tournament:$('tournament').value,is_home:$('is_home').checked,events,big_chances_missed:Number($('big_chances_missed').value),notes:$('notes').value};try{const out=await api('/api/matches',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});$('formMessage').textContent=`Начислено +${fmt(out.total_points)} балла`;toast(`Матч сохранён: +${fmt(out.total_points)} AFI`);$('matchForm').reset();$('goals_against').value=1;$('goals_for').value=0;$('big_chances_missed').value=0;await load()}catch(err){toast(err.message)}});
function renderCriteria(){$('criteriaList').innerHTML=state.criteria.map((c,i)=>`<div class="criteria-row"><div><label><input type="checkbox" data-i="${i}" class="criterion-enabled" ${c.enabled?'checked':''}> <span>${esc(c.name)}</span></label><div class="category">${esc(c.category||'Общее')}</div></div><input type="number" min="0" step="0.05" value="${c.points}" data-i="${i}" class="criterion-points"><span class="muted small">баллов</span></div>`).join('')}
async function saveCriteria(){const arr=state.criteria.map((c,i)=>({...c,points:Number(document.querySelector(`.criterion-points[data-i="${i}"]`).value),enabled:document.querySelector(`.criterion-enabled[data-i="${i}"]`).checked}));try{await api('/api/criteria',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({criteria:arr})});toast('Критерии сохранены');await load()}catch(e){toast(e.message)}}
function renderTournaments(){$('tournamentList').innerHTML=Object.entries(state.tournaments).map(([name,value],i)=>`<label class="tournament-row"><span>${esc(name)}</span><input type="number" min="0" step="0.05" data-name="${esc(name)}" value="${value}"></label>`).join('')}
async function saveTournaments(){const obj={};document.querySelectorAll('.tournament-row input').forEach(x=>obj[x.dataset.name]=Number(x.value));try{await api('/api/tournaments',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({tournaments:obj})});toast('Множители сохранены');await load()}catch(e){toast(e.message)}}
async function removeMatch(id){if(!confirm('Удалить эту запись матча?'))return;try{await api('/api/matches/'+id,{method:'DELETE'});await load();toast('Матч удалён')}catch(e){toast(e.message)}}
async function removeClub(id){const c=state.clubs.find(x=>x.id===id);if(!confirm(`Удалить клуб «${c.name}»? Клуб с историей матчей удалить нельзя.`))return;try{await api('/api/clubs/'+id,{method:'DELETE'});await load();toast('Клуб удалён')}catch(e){toast(e.message)}}
function downloadCSV(){location.href='/api/export.csv'}
async function addClub(){const name=prompt('Название нового клуба:');if(!name||!name.trim())return;const score=Number(prompt('Стартовые anomaly-баллы (можно 0):','0'));if(!Number.isFinite(score)||score<0){toast('Укажи корректное неотрицательное число');return}try{await api('/api/clubs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:name.trim(),initial_score:score})});await load();toast('Клуб добавлен')}catch(e){toast(e.message)}}
async function importCSV(input){if(!input.files[0])return;const fd=new FormData();fd.append('file',input.files[0]);try{const r=await fetch('/api/import.csv',{method:'POST',body:fd});const d=await r.json();if(!r.ok)throw new Error(d.detail||'Ошибка импорта');await load();toast(`Импортировано матчей: ${d.imported}`)}catch(e){toast(e.message)}input.value=''}
document.querySelectorAll('.nav').forEach(b=>b.addEventListener('click',()=>{document.querySelectorAll('.nav,.tab').forEach(x=>x.classList.remove('active'));b.classList.add('active');$(b.dataset.tab).classList.add('active')}));
load().catch(e=>{document.body.innerHTML=`<div style="padding:40px;color:white">Не удалось загрузить AFI: ${esc(e.message)}. Перезапустите сервер.</div>`});

// AFI v0.2 — free-source collectors
let collectorCatalog=null, statsBombCatalog=null;
async function initCollector(){
 try{
  collectorCatalog=await api('/api/collector/catalog');
  $('collectorLeague').innerHTML=collectorCatalog.leagues.map(x=>`<option value="${esc(x.code)}">${esc(x.name)}</option>`).join('');
  $('collectorSeason').innerHTML=collectorCatalog.seasons.map(x=>`<option value="${x}">${x.slice(0,2)}/${x.slice(2)}</option>`).join('');
  await renderCollectorStatus();
  loadStatsBombCatalog();
 }catch(e){$('collectorPreview').textContent='Не удалось загрузить каталог: '+e.message}
}
async function previewCollector(){
 const box=$('collectorPreview');box.textContent='Проверяю источник…';
 try{const d=await api('/api/collector/preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({league:$('collectorLeague').value,season:$('collectorSeason').value})});
 box.innerHTML=`В источнике найдено строк: <b>${d.rows}</b>. Совпадений с клубами AFI: <b>${d.matched_rows}</b> строк. <br>Клубы: ${d.tracked_clubs.map(esc).join(', ')||'совпадений нет'}<br><a href="${esc(d.url)}" target="_blank" rel="noopener">Открыть исходный CSV ↗</a>`;
 }catch(e){box.textContent='Проверка не удалась: '+e.message}
}
async function syncCollector(){
 if(!confirm('Импортировать и обновить все матчи выбранной лиги для клубов, уже находящихся в рейтинге? Ручные матчи не изменяются.'))return;
 const box=$('collectorPreview');box.textContent='Загружаю и обрабатываю результаты…';
 try{const d=await api('/api/collector/sync',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({league:$('collectorLeague').value,season:$('collectorSeason').value})});
 box.innerHTML=`<b>Импорт завершён.</b> Новых записей: ${d.inserted}; обновлено: ${d.updated}; пропущено: ${d.skipped}.<br>Клубы: ${d.clubs.map(esc).join(', ')||'нет совпадений'}<br><span class="muted small">${esc(d.note)}</span>`;
 await load();await renderCollectorStatus();toast(`Импортировано: ${d.inserted}, обновлено: ${d.updated}`)
 }catch(e){box.textContent='Ошибка импорта: '+e.message}
}
async function loadStatsBombCatalog(){
 const box=$('statsbombMessage');box.textContent='Получаю список доступных соревнований StatsBomb…';
 try{statsBombCatalog=await api('/api/collector/statsbomb/catalog');const groups=new Map();for(const x of statsBombCatalog.competitions){const key=x.competition_id+'|'+x.competition; if(!groups.has(key))groups.set(key,{id:x.competition_id,name:x.competition,seasons:[]});groups.get(key).seasons.push({id:x.season_id,name:x.season})}
 $('sbCompetition').innerHTML=[...groups.values()].map(x=>`<option value="${x.id}">${esc(x.name)}</option>`).join('');
 const update=()=>{const group=[...groups.values()].find(x=>String(x.id)===$('sbCompetition').value);$('sbSeason').innerHTML=(group?.seasons||[]).map(x=>`<option value="${x.id}">${esc(x.name)}</option>`).join('')};$('sbCompetition').onchange=update;update();box.textContent='';
 }catch(e){box.textContent='Не удалось получить каталог: '+e.message}
}
async function syncStatsBomb(){
 if(!statsBombCatalog)await loadStatsBombCatalog();if(!statsBombCatalog||!$('sbCompetition').value)return;
 const box=$('statsbombMessage');box.textContent='Загружаю матчи и события ударов. Это может занять некоторое время…';
 try{const d=await api('/api/collector/statsbomb/sync',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({competition_id:$('sbCompetition').value,season_id:$('sbSeason').value})});box.innerHTML=`<b>Импорт завершён.</b> Новых записей: ${d.inserted}; обновлено: ${d.updated}; пропущено: ${d.skipped}.`;await load();await renderCollectorStatus();toast('StatsBomb: импорт завершён')}
 catch(e){box.textContent='Ошибка импорта: '+e.message}
}
async function renderCollectorStatus(){try{const d=await api('/api/collector/status');$('collectorStatus').innerHTML=d.sources.length?d.sources.map(x=>`<div class="source-row"><b>${esc(x.source)}</b><span>${x.count} матчей · последняя дата ${esc(x.latest||'—')}</span></div>`).join(''):'<p class="muted">Пока нет автоматических импортов.</p>'}catch(e){$('collectorStatus').textContent=e.message}}
const _load=load;load=async function(){await _load();if(!collectorCatalog)initCollector()};
initCollector();
// Single-fixture import
let singleCatalog=null,singleResult=null,singleBusy=false;
const postJSON=(url,data)=>api(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
function singleError(msg){$('singleError').hidden=!msg;$('singleError').textContent=msg||''}
function singleHideReview(){singleResult=null;$('singleReview').hidden=true}
function singleReset(){singleCatalog=null;$('singlePick').hidden=true;singleHideReview();singleError('')}
async function singleRun(fn){if(singleBusy)return;singleBusy=true;singleError('');for(const id of ['singleFetch','singlePreview','singleRecalc','singleSave'])$(id).disabled=true;try{await fn()}catch(e){singleError(e.message)}finally{singleBusy=false;for(const id of ['singleFetch','singlePreview','singleRecalc'])$(id).disabled=false;singleSaveState()}}
function singleSaveState(){const review=$('singleReview');$('singleSave').disabled=singleBusy||!singleResult||!review.querySelector('.singleCheck:checked:not(:disabled)')}
function singleOptions(){if(!singleCatalog)return;const q=$('singleSearch').value.toLowerCase();const rows=singleCatalog.matches.filter(m=>`${m.date} ${m.home} ${m.away}`.toLowerCase().includes(q));$('singleMatch').innerHTML=rows.map(m=>`<option value="${m.index}">${esc(m.date)} · ${esc(m.home)} ${m.hg}:${m.ag} ${esc(m.away)}</option>`).join('');singleHideReview()}
function showCatalog(d){singleCatalog=d;$('singlePick').hidden=false;$('singleSearch').value='';singleOptions()}
$('singleSource').onchange=()=>{const map={football:'https://www.football-data.co.uk/mmz4281/2526/E0.csv',open:'https://raw.githubusercontent.com/oladeeayo/open-matchday/master/data/ENG_1_premier-league/results_2526.csv',sb:'https://github.com/statsbomb/open-data/blob/master/data/matches/11/90.json',url:''};$('singleUrl').value=map[$('singleSource').value]};$('singleSource').onchange();
$('singleFetch').onclick=()=>singleRun(async()=>{singleReset();showCatalog(await postJSON('/api/single/source',{url:$('singleUrl').value.trim()}))});
async function openSingleCSV(input){const file=input.files[0];if(!file)return;document.querySelector('[data-tab="single"]').click();await singleRun(async()=>{singleReset();const fd=new FormData();fd.append('file',file);showCatalog(await api('/api/single/file',{method:'POST',body:fd}))});input.value=''}
$('singleFile').onchange=e=>openSingleCSV(e.target);$('singleSearch').oninput=singleOptions;$('singleMatch').onchange=singleHideReview;
const levelNames={equal:'Равный',stronger:'Сильнее',weaker:'Слабее',underdog:'Аутсайдер'};
function renderSingle(d){singleResult=d;$('singleReview').hidden=false;$('singleEntries').innerHTML=d.entries.map(e=>{const m=e.match,s=e.stats,o=e.opponent_stats;const stats=[['Удары',s.shots,o.shots],['В створ',s.target,o.target],['Красные карточки',s.red,o.red],['xG',s.xg_for,s.xg_against]].filter(x=>x[1]!=null||x[2]!=null);return `<div class="single-entry"><label><input class="singleCheck" type="checkbox" value="${m.club_id}" ${e.duplicate?'disabled':'checked'}> <b>${esc(e.club)}</b> · ${m.goals_for}:${m.goals_against} · ${esc(m.opponent)} ${e.duplicate?'— Уже добавлен':''}</label><div class="form-grid"><label>Уровень соперника<select class="singleLevel" data-club="${m.club_id}">${Object.entries(levelNames).map(([k,v])=>`<option value="${k}" ${k===m.opponent_level?'selected':''}>${v}</option>`).join('')}</select></label></div>${stats.map(x=>`<div class="source-row"><span>${x[0]}</span><span>${x[1]??'—'} : ${x[2]??'—'}</span></div>`).join('')}${e.details.map(x=>`<div class="source-row"><span>${esc(x.name)}</span><b>+${fmt(x.points)}</b></div>`).join('')}<div class="source-row"><b>Итого</b><strong>${fmt(e.base)} × ${e.multiplier} = +${fmt(e.total)}</strong></div></div>`}).join('')+`<label>Турнир<select id="singleTournament">${Object.keys(state.tournaments).map(t=>`<option ${t===d.entries[0]?.match.tournament?'selected':''}>${esc(t)}</option>`).join('')}</select></label>`;document.querySelectorAll('.singleCheck').forEach(x=>x.onchange=singleSaveState);document.querySelectorAll('.singleLevel,#singleTournament').forEach(x=>x.onchange=()=>{singleResult=null;singleSaveState()});singleSaveState()}
async function requestSingle(recalc=false){if(!singleCatalog||$('singleMatch').value==='')throw Error('Выберите матч');const p={token:singleCatalog.token,index:Number($('singleMatch').value)};if(recalc){p.levels=Object.fromEntries([...document.querySelectorAll('.singleLevel')].map(x=>[x.dataset.club,x.value]));p.tournament=$('singleTournament').value}renderSingle(await postJSON('/api/single/preview',p))}
$('singlePreview').onclick=()=>singleRun(()=>requestSingle());$('singleRecalc').onclick=()=>singleRun(()=>requestSingle(true));$('singleSave').onclick=()=>singleRun(async()=>{if(!singleResult)return;const clubs=[...document.querySelectorAll('.singleCheck:checked:not(:disabled)')].map(x=>Number(x.value));await postJSON('/api/single/commit',{token:singleResult.token,clubs});singleHideReview();await load();toast('Матч сохранён')});

$('logoutBtn').onclick=async()=>{try{await api('/api/logout',{method:'POST'});location.replace('/')}catch(e){toast(e.message)}};

function editMatchNotes(id){
 const m=state.matches.find(x=>Number(x.id)===Number(id));if(!m)return;
 const dialog=document.getElementById('editMatchNotesDialog');
 const field=document.getElementById('editMatchNotesField');
 field.value=m.notes||'';dialog.dataset.id=String(id);dialog.showModal();
}
$('editMatchNotesCancel').onclick=()=>$('editMatchNotesDialog').close();
$('editMatchNotesForm').addEventListener('submit',async e=>{
 e.preventDefault();const d=$('editMatchNotesDialog'),b=$('editMatchNotesSave');b.disabled=true;
 try{await api(`/api/matches/${Number(d.dataset.id)}/notes`,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({notes:$('editMatchNotesField').value})});d.close();await load();}catch(err){toast(err.message)}finally{b.disabled=false;}
});
