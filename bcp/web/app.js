import {lang,t,setLanguage,num} from './locale.js'
import {accountControls} from './account.js'
import {benchmarkControls} from './benchmark.js'
import {icon,levels,category,riskChart,plot} from './graphics.js'

const $=q=>document.querySelector(q)
const modal=$('#modal'), app=$('#app')
// Standalone reports contain only synthetic, precomputed results and never read files.
const embedded = $('#demo-results')
const snapshot = embedded ? JSON.parse(embedded.textContent) : null
const routes = ['overview','patients','models']
if (!snapshot) routes.push('benchmark','validation')
const route=()=>routes.includes(location.hash.slice(1))?location.hash.slice(1):'overview'
const initialFilters=()=>({q:'',group:-1,study:0,sort:'index',direction:1,page:0})
let filters=initialFilters()
let data,source,chart,horizon=0,visible=[true,true],busy=false,toastTimer
const button=(action,text,ico,cls='secondary')=>`<button type="button" class="btn ${cls}" data-action="${action}">${ico?icon(ico):''}${t(text)}</button>`
const info=key=>`<button class="info" data-info="${key}" aria-label="${t('help')}">${icon('info',16)}</button>`
const formatDay=d=>d==null?t('noMedian'):num(d,d<1?2:0)
const options=(items,selected)=>items.map(([value,name])=>`<option value="${value}" ${selected===value?'selected':''}>${name}</option>`).join('')
const select=(id,label,items,value)=>`<div class="select"><select id="${id}" aria-label="${t(label)}">${options(items,value)}</select>${icon('down',15)}</div>`
const cohort=()=>`<span class="badge">${icon(source.demo?'demo':'validation',15)}${t(source.demo?'demo':source.novartis?'novartis':'loaded')}</span>`
const importButton=()=>account.canImport()
  ? button('import','upload','upload','primary')
  : button('registerForm','register','lock','primary')
const actions=()=>snapshot
  ? `<div class="actions">${button('export','export','download','primary')}${button('help','help','help')}</div>`
  : `<div class="actions">${importButton()}
      <div class="export-actions">
        <button class="btn secondary" data-action="export" title="${t('fullExport')}">${icon('download')}${t('export')}</button>
        <button class="btn secondary" data-action="formatExport" aria-label="${t('chooseExport')}" title="${t('chooseExport')}" aria-haspopup="dialog">${icon('down',16)}</button>
      </div>
    </div>`
const maximum=()=>Math.max(...data.curves.map(c=>c.at(-1)[0]))
function eligibilityNotice(stats){
  if(!stats || !(stats.early || stats.missing))return ''
  const counts=['early','events','censored','unknown','missing']
    .map(key=>`${t('test_'+key)} <b>${num(Number(stats[key]))}</b>`).join(' · ')
  return `<div class="warn eligibility" role="note">
    <strong>${icon('info',16)} ${t('testWarning')}</strong>
    <p>${counts}</p>${t('testHint')}</div>`
}
const warning=()=>(maximum()<365?`<div class="warn">${t('caution')}</div>`:'')+eligibilityNotice(data.eligibility)
function novartisSummary(){
  const n=data.novartis
  if(!n)return ''
  const selected=data.scores.find(row=>row.model===data.model)
  const ci=[selected.c2_low,selected.c2_high].every(Number.isFinite)
    ? `<p><b>${t(data.model)} · C₂ · ${t('interval95')} ${num(selected.c2_low,4)}–${num(selected.c2_high,4)}</b> · ${t('heldPredictions')}</p>`
    : ''
  return `<aside class="novartis-summary" role="note">
    <div>${icon('info',18)}<strong>${num(n.files)} CSV · ${t('runFeatures')} ${num(n.features)} · ${t('inactive')} ${num(n.inactive)}</strong>
      <span>${t('test')} · STUDYTYPE 1 — ${num(n.study1)} · STUDYTYPE 2 — ${num(n.study2)}</span></div>
    ${ci}<p>${t('novartisScore')} ${t('novartisTime')}</p>
    <details><summary>${t('novartisShift')}</summary>
      <p>train.csv · 295 &nbsp; / &nbsp; test.csv · 293</p>
      <p>${t('novartisCodes')} <b>${num(n.trial_codes)}</b></p>
      <p>${t('novartisExcluded')}</p>
    </details>
  </aside>`
}
const featureName=key=>{
  const match=key.match(/^(.+)_D(\d+)$/)
  return match?`${t(match[1])} · ${t('day').toLowerCase()} ${Number(match[2])}`:t(key)
}
function notify(message){
  clearTimeout(toastTimer)
  const node=$('#status')
  node.textContent=message
  node.hidden=false
  toastTimer=setTimeout(()=>node.hidden=true,3600)
}

let workflow = new AbortController()
const downloads = new Set()
const account = snapshot ? null : accountControls({button, show, notify, processAction, wipe, refresh})

const benchmark = snapshot ? null : benchmarkControls({
  account, button, fileInput, show, processAction, notify, request, transport,
  saveFile, eligibilityNotice, cohort:()=>({source,data}), onPage:()=>route()==='benchmark'
})

function revoke(url){
  URL.revokeObjectURL(url)
  downloads.delete(url)
}

function wipe(){
  workflow.abort()
  workflow = new AbortController()
  downloads.forEach(revoke)
  benchmark?.reset()
  chart?.disconnect()
  chart = source = data = undefined
  filters = initialFilters()
  modal.close()
  modal.replaceChildren()
  $('#top').replaceChildren()
  app.replaceChildren()
  $('#status').hidden = true
  clearTimeout(toastTimer)
}

async function refresh(){
  wipe()
  if(!account.locked()){
    app.innerHTML='<div class="spinner" role="status" aria-label="Загрузка / Loading"></div>'
    await demo()
  }
  render()
}

// Download only on an explicit action. Verify binary responses without parsing patient IDs.
async function transport(path,options={},binary=false,expected){
  const signal=workflow.signal
  const res=await fetch('/api/'+path,{
    ...options,signal,cache:'no-store',headers:{'X-OncoLens':'1',...options.headers}
  })
  if(res.status===401){
    await account.reset()
    throw Error('unauthorized')
  }
  if(binary && res.ok){
    const hash=res.headers.get('X-Content-SHA256')
    if(!hash || expected && hash!==expected)throw Error('changedExport')
    const blob=await res.blob()
    const digest=await crypto.subtle.digest('SHA-256',await blob.arrayBuffer())
    const actual=Array.from(new Uint8Array(digest),v=>v.toString(16).padStart(2,'0')).join('')
    signal.throwIfAborted()
    if(actual!==hash)throw Error('changedExport')
    return blob
  }
  const payload=await res.json()
  signal.throwIfAborted()
  if(!res.ok){
    if(path.startsWith('novartis-')){
      const messages={file_size:'novartisSize',model:'novartisFit',features:'novartisFeatures',id_mismatch:'novartisMismatch',values:'novartisValues'}
      throw Error(messages[payload.error]||payload.error)
    }
    throw Error(payload.error==='model'?'fitError':payload.error)
  }
  return payload
}

function request(path,first,second,model='ensemble',mode='masked',config){
  if(!first||!second)throw Error('required')
  if([first,second].some(f=>f.size===0 || f.size>5*1024*1024))throw Error('file_size')
  const headers={'X-First-Bytes':String(first.size),'X-Model':model,'X-Export-Mode':mode}
  if(config)headers['X-Benchmark']=JSON.stringify(config)
  const expected=path==='export'?data.manifest[mode==='masked'?'masked':'submission']:null
  return transport(path,{method:'POST',body:new Blob([first,second]),headers},
    path==='export'||path==='report',expected)
}

// Only the expected relative names cross the loopback connection. Ignore unrelated files.
const domains=['VS','ECOG','ECG','QS1','QS2','PriorMED','PriorRAD','PriorSUR']
const novartisNames=['train.csv','test.csv','sample_submission.csv',
  ...['train','test'].flatMap(split=>domains.map(name=>split+'/'+name+'.csv'))]
function novartisFiles(selection){
  const files=new Map()
  let total=0
  for(const file of selection){
    const path=file.webkitRelativePath.split('/').slice(1).join('/')
    if(!novartisNames.includes(path))continue
    if(files.has(path))throw Error('novartisFolderError')
    total+=file.size
    if(!file.size || file.size>5*1024*1024 || total>32*1024*1024)throw Error('novartisSize')
    files.set(path,file)
  }
  if(files.size!==novartisNames.length)throw Error('novartisFolderError')
  return {novartis:novartisNames.map(name=>files.get(name)),test:files.get('test.csv'),demo:false}
}

function analysisRequest(path,files,model,mode='masked'){
  if(!files.novartis)return request(path,files.train,files.test,model,mode)
  if(!account.canImport())throw Error('account_required')
  const sizes=Object.fromEntries(novartisNames.map((name,i)=>[name,files.novartis[i].size]))
  const headers={'X-File-Sizes':JSON.stringify(sizes),'X-Model':model,'X-Export-Mode':mode}
  const expected=path==='export'?data.manifest[mode==='masked'?'masked':'submission']:null
  return transport('novartis-'+path,{method:'POST',body:new Blob(files.novartis),headers},
    path==='export'||path==='report',expected)
}

async function analyze(files,model='ensemble'){
  const {report}=snapshot ? snapshot[model] : await analysisRequest('analyze',files,model)
  // Keep File references for reruns. Obtain full identifiers only on explicit export.
  source=files
  data=report
  data.patients.forEach((p,index)=>p.index=index+1)
  filters=initialFilters()
  visible=[!report.novartis,true]
  horizon=0
}
async function demo(){
  if(snapshot)return analyze({demo:true})
  const [train,test]=await Promise.all(['/train.csv','/test.csv'].map(async url=>(await fetch(url,{signal:workflow.signal})).blob()))
  await analyze({train,test,demo:true})
}
function errorMessage(e){return t(e.message)===e.message?t('fail'):t(e.message)}
async function processAction(fn){
  if(busy)return
  busy=true
  const trigger=document.activeElement
  trigger?.setAttribute('aria-busy','true')
  try{await fn()}
  catch(error){
    if(error.name==='AbortError')return
    const feedback=$('dialog[open] .feedback')||$('#app .feedback')
    if(feedback){
      feedback.className='feedback error'
      feedback.textContent=errorMessage(error)
    }else notify(errorMessage(error))
  }finally{busy=false;trigger?.removeAttribute('aria-busy')}
}
async function download(mode){
  const file=snapshot
    ? new Blob([snapshot[data.model].csv],{type:'text/csv;charset=utf-8'})
    : await analysisRequest('export',source,data.model,mode)
  saveFile(file,mode==='masked'?'masked.csv':'submission.csv')
}

function saveFile(file,name){
  const a=document.createElement('a')
  a.download=name
  const url=URL.createObjectURL(file)
  downloads.add(url)
  a.href=url
  a.click()
  modal.close()
  setTimeout(()=>revoke(url),1000)
}

function exportChoices(){
  show(t('chooseExport'),`
    <button data-action="export" class="export-option">
      ${icon('validation',22)}<span><b>submission.csv</b><small>${t('fullExport')}</small></span>${icon('right')}
    </button>
    <button data-action="maskedExport" class="export-option">
      ${icon('shield',22)}<span><b>masked.csv</b><small>${t('maskedExport')}</small></span>${icon('right')}
    </button>
    <div class="feedback" role="alert"></div>`)
}

function tabLabel(key){
  return key==='validation'
    ? `<span class="wide-label">${t(key)}</span><span class="compact-label">CSV</span>`
    : t(key)
}

function header(){
  $('#top').innerHTML=`<div class="wrap bar"><a class="brand" href="#overview"><img src="/logo.svg" alt="">OncoLens</a>
    <nav ${account?.locked()?'hidden':''}>${routes.map(key=>`<a href="#${key}" ${route()===key?'aria-current="page"':''}>${icon(key,18)}${tabLabel(key)}</a>`).join('')}</nav>
    <div class="tools"><div class="language">${['ru','en'].map(code=>`<button lang="${code}" aria-pressed="${lang===code}" data-lang="${code}">${code.toUpperCase()}</button>`).join('')}</div>
    <button class="help" data-action="help" aria-label="${t('help')}">${icon('help',21)}</button>
    ${account && !account.locked() ? `<button class="user-button" data-action="account" aria-label="${t('account')}" title="${t('account')}" aria-haspopup="dialog">${icon('person',19)}</button>` : ''}
    </div></div>`
  document.title=t(route())+' · OncoLens'
  $('footer').innerHTML=`<div class="wrap"><span>${icon('shield',16)}${t('local')}</span><span>${t('notice')}</span></div>`
}

function stats(){
  const {count,events,median,scores,patients,model}=data
  const selected=scores.find(row=>row.model===model)
  const cards=[
    ['total', 'patients',num(count+patients.length),`${t('train')} ${num(count)} <span>·</span> ${t('test')} ${num(patients.length)}`],
    ['events','events',num(100*events/count,1)+'%',`${num(events)} ${t('of')} ${num(count)} ${t('subjects')}`],
    ['median','median',median===null?'—':formatDay(median)+` <small>${t('days')}</small>`,median===null?t('noMedian'):t('toEvent')],
    data.novartis
      ? ['novartisC','concordance',num(selected.c2,4),`${t('runFolds')} · ${num(data.novartis.folds)}`]
      : ['concordance','concordance',num(selected.score,4),`${t('cv')} <span>·</span> 3-fold`]
  ]
  return `<section class="stats">${cards.map(([key,symbol,value,label])=>`<article class="panel stat"><div class="stat-icon">${icon(symbol,22)}</div>
    <div class="stat-name">${t(key)}</div><strong>${value}</strong><div class="detail">${label}</div></article>`).join('')}</section>`
}

function overview(){
  const periods=[180,365,730].filter(d=>d<maximum()).map(d=>[d,d+' '+t('days')])
  return `<section class="hero"><div class="wrap">
      ${cohort()}<h1>${t('title')}</h1><p>${t('subtitle')}</p>${actions()}</div></section>
    <div class="wrap main">
      ${stats()}${novartisSummary()}${warning()}
      <section class="charts">
        <article class="panel curve">
          <div class="row"><h2>${t('survival')} ${info('kmInfo')}</h2>${select('period','time',[[0,t('allTime')],...periods],horizon)}</div>
          <div class="series">${data.novartis?`<span><i></i>${t('study2')}</span>`:
            [1,2].map(i=>`<button data-series="${i-1}" aria-pressed="${visible[i-1]}"><i></i>${t('study'+i)}</button>`).join('')}</div>
          <div id="plot" aria-label="${t('km')}"></div><div class="axis-label">${t('time')}</div>
        </article>
        <article class="panel risk">
          <h2>${t('distribution')} ${info('riskInfo')}</h2>
          <p class="detail">${t('horizon')}</p>
          ${riskChart(data.patients)}
        </article>
      </section>
      <section class="panel table-panel">
        <div class="row"><h2>${t('predictions')}</h2><a class="link" href="#patients" data-action="all">${t('seeAll')}${icon('arrow',17)}</a></div>
        ${table(data.patients.slice(0,5),false)}
      </section>
    </div>`
}

function table(items,sortable=true){
  const columns=[['index','patient'],['study','study'],['risk','score'],['prob','prob'],['day','timeEst'],['group','risk']]
  const heading=columns.map(([key,title])=>`<th>${sortable?`<button data-sort="${key}">${t(title)}${icon('sort',13)}</button>`:t(title)}</th>`).join('')
  return `<div class="scroll"><table><thead><tr>${heading}<th></th></tr></thead>
    <tbody>${items.map(p=>`<tr data-patient="${p.index}">
      <td><button data-patient="${p.index}"><small>#${p.index}</small> ${p.id}</button></td>
      <td>${t('study'+p.study)}</td><td>${num(p.risk,4)}</td>
      <td><div class="prob"><span>${num(p.prob*100,1)}%</span><svg class="meter" aria-hidden="true"><rect width="${100*p.prob}%" height="100%" rx="3"/></svg></div></td>
      <td>${formatDay(p.day)}</td><td><span class="level ${levels[category(p)]}"><i></i>${t(levels[category(p)])}</span></td>
      <td>${icon('right',17)}</td></tr>`).join('')}</tbody></table></div>`
}
function listPatients(){
  const {sort,direction,study,group,q}=filters
  const filtered=data.patients.filter(p=>(!study||study===p.study)&&(group===-1||category(p)===group)&&
    (!q||p.id.toLowerCase().includes(q)||('#'+p.index).includes(q)))
  const val=p=>sort==='group'?p.prob:p[sort]
  filtered.sort((a,b)=>val(a)==null?1:val(b)==null?-1:direction*(val(a)-val(b)))
  const n=12
  filters.page=Math.min(filters.page,Math.max(0,Math.ceil(filtered.length/n)-1))
  const from=filters.page*n,end=Math.min(filtered.length,from+n)
  $('#list').innerHTML=!filtered.length?`<div class="empty">${t('noResults')} ${button('clear','clear',null,'link')}</div>`:
    table(filtered.slice(from,end))+`<div class="pager"><span>${from+1}–${end} ${t('of')} ${num(filtered.length)}</span>
     <button data-page="-1" aria-label="${t('prev')}" ${from?'':'disabled'}>${icon('left')}</button>
     <button data-page="1" aria-label="${t('next')}" ${end===filtered.length?'disabled':''}>${icon('right')}</button></div>`
  const active=$('[data-sort="'+sort+'"]')
  if(active)active.closest('th').setAttribute('aria-sort',direction===1?'ascending':'descending')
}
function patients(){
  return `${novartisSummary()}${warning()}<section class="panel table-panel">
    <div class="filters"><label class="search">${icon('search')}<input autocomplete="off" type="search" id="search" placeholder="${t('search')}" aria-label="${t('search')}"></label>
    ${select('study','study',[[0,t('allGroups')],[1,t('study1')],[2,t('study2')]],filters.study)}
    ${select('group','risk',[[-1,t('allRisk')],...levels.map((k,i)=>[i,t(k)])],filters.group)}
    ${button('clear','clear',null,'link')}</div>
    <div id="list"></div></section>
    <div class="hint">${t('helpPrediction')}</div>`
}
function contributions(values,signed){
  const ordered=Object.entries(values).sort((a,b)=>Math.abs(b[1])-Math.abs(a[1]))
  const max=Math.abs(ordered[0][1])||1
  return `<div class="contributions">${ordered.map(([name,amount])=>`
    <div><label>${featureName(name)}</label>
      <svg class="meter" aria-hidden="true"><rect class="${amount<0?'negative':'positive'}" width="${100*Math.abs(amount)/max}%" height="100%" rx="4"/></svg>
      <b>${signed?(amount>0?'+':'')+num(amount,3):num(amount*100,1)+'%'}</b></div>`).join('')}</div>`
}
function models(){
  const {scores,model,importance,manifest}=data
  const metric=value=>value==null?'—':num(value,6)
  return `${novartisSummary()}<section class="panel table-panel"><div class="row"><h2>${t('comparison')}</h2></div>
    <div class="scroll"><table><thead><tr><th>${t('model')}</th><th>STUDYTYPE 1</th><th>STUDYTYPE 2</th><th>CV Score</th><th></th></tr></thead>
    <tbody>${scores.map(row=>`<tr class="${model===row.model?'chosen':''}"><td><b>${t(row.model)}</b></td>
     <td>${metric(row.c1)}</td><td>${metric(row.c2)}</td><td><b>${metric(row.score)}</b></td>
     <td>${row.model===model?`<span class="link">${icon('check')}${t('selected')}</span>`:button('use-'+row.model,'use',null,'secondary small')}</td></tr>`).join('')}
    </tbody></table></div><p class="hint">${t(data.novartis?'novartisModels':'modelHint')}</p>
    </section>
    ${snapshot?'':`<section class="panel block research-download">
      <div><h2>${t('researchReport')}</h2><p>${t('researchHint')}</p></div>
      ${button('downloadReport','downloadReport','download','secondary')}</section>`}
    <section class="panel block"><h2>${t('importance')} · ${t(model)}</h2>
      <p>${t('globalHint')}</p>${contributions(importance,false)}</section>
    <details class="panel block"><summary>${t('provenance')} · SHA-256</summary>
      ${Object.entries(manifest).map(([k,v])=>`<p>${k}.csv <code>${v}</code></p>`).join('')}</details>`
}

function fileInput(id,label){
  return `<label class="file">${icon('upload')}<span>${label}</span><small>${t('choose')}</small>
    <input type="file" id="${id}" accept=".csv,text/csv" aria-label="${label}"></label>`
}
function validation(){
  return `<div class="validation"><article class="panel block">
    <h2>${t('submitTitle')}</h2><p>${t('validateHint')}</p>
    ${fileInput('submission','submission.csv')}
    ${account.canImport()?`<label class="alternate"><input type="checkbox" id="alternate">${t('alternative')}</label>
    <div id="alternate-file" hidden>${fileInput('reference','test.csv')}</div>`:`<p>${t('demoValidation')}</p>`}
    <p id="reference-label">${t('current')} · ${num(data.patients.length)} ${t('subjects')}</p>
    <div class="feedback" role="status"></div>
    ${button('validate','check','validation','primary')}</article>
    <article class="panel block"><h2>submission.csv</h2><p>UTF-8 · USUBJID,prediction</p>
    <p>${t('model')} · ${t(data.model)}</p><p>${t('ready')} · ${num(data.patients.length)}</p>
    <code>SHA-256<br>${data.manifest.submission}</code></article></div>`
}

function render(){
  chart?.disconnect()
  benchmark?.unmount()
  header()
  if(account?.locked()){
    app.innerHTML=account.loginPage()
    document.title=t('privateArea')+' · OncoLens'
    return
  }
  if(!data)return
  const page=route()
  if(page==='benchmark'){
    benchmark.mount(app)
  }else if(page==='overview'){
    app.innerHTML=overview()
    chart=plot($('#plot'),data.curves,horizon,visible)
  }else{
    app.innerHTML=`<div class="wrap page"><div class="page-head"><div><h1>${t(page)}</h1>${cohort()}</div>${actions()}</div>
      ${({patients,models,validation})[page]()}</div>`
    if(page==='patients'){
      $('#search').value=filters.q
      listPatients()
    }
  }
}

function show(title,body){
  modal.innerHTML=`<div class="row"><h2 id="dialog-title">${title}</h2>
    <button data-action="close" aria-label="${t('close')}">${icon('close',22)}</button></div>${body}`
  if(!modal.open)modal.showModal()
  modal.scrollTop=0
}
function format(){
  if(account?.locked()) return ''
  if(snapshot)return `<p>${t('snapshot')}</p><code>bcp serve</code>`
  return `<details><summary>${t('format')}</summary><p>${t('schemaHint')}</p><p>${t('baseline')}</p>
    <code>AGE, ECOG, LESIONS, LDH, ALBUMIN, TUMOR_SIZE, CA153, BMI, ER, PR, HER2</code>
    <div class="samples">${['train','test'].map(key=>`<a class="link" download href="/${key}.csv">${icon('download',16)}demo ${key}.csv</a>`).join('')}</div></details>`
}
function importData(novartis){
  if(!account.canImport())return account.actions.registerForm()
  if(modal.open && $('.import-mode') && novartis===Boolean($('#novartis-folder')))return
  const controls=novartis?`
    <p>${t('novartisHint')}</p>
    <details><summary>${t('novartisLayout')}</summary>
      <p>train.csv, test.csv, sample_submission.csv</p>
      <b>train/ · test/</b><br><code>${domains.map(name=>name+'.csv').join(', ')}</code>
    </details>
    <label class="file">${icon('upload')}<span>${t('novartisFolder')}</span><small>${t('chooseFolder')}</small>
      <input type="file" id="novartis-folder" webkitdirectory multiple aria-label="${t('novartisFolder')}"></label>
    <p>${t('novartisScore')}</p>`:
    `<p>${t('importHint')}</p>${format()}${fileInput('train','train.csv')}${fileInput('test','test.csv')}`
  show(t('upload'),`<div class="import-mode" role="group" aria-label="${t('upload')}">
      <button type="button" data-action="standard" aria-pressed="${!novartis}">${t('twoFiles')}</button>
      <button type="button" data-action="novartis" aria-pressed="${novartis}">${t('novartis')}</button>
    </div>
    ${controls}
    <div class="feedback" role="alert"></div>
    <div class="actions">${button('analyze','run','events','primary')}${source.demo?'':button('reset','reset',null,'link')}</div>`)
}
function details(index){
  const p=data.patients[index-1]
  show(t('patient')+' #'+index+' · '+p.id,`
    <p>${t('study'+p.study)} · ${t(data.model)}</p>
    <div class="numbers">
    <span>${t('score')}<b>${num(p.risk,4)}</b></span>
    <span>${t('prob')}<b>${num(p.prob*100,1)}%</b></span>
    <span>${t('timeEst')}<b>${formatDay(p.day)}</b></span></div>
    <h3>${t('effects')}</h3>${contributions(p.effects,true)}<p>${t('interpretation')}</p><p>${t('helpPrediction')}</p>`)
}
function backToOverview(){
  modal.close()
  if(route()!=='overview')location.hash='overview'
  else render()
  scrollTo(0,0)
}
const actionsMap={
  ...account?.actions,
  ...benchmark?.actions,
  downloadReport:()=>processAction(async()=>{
    const file=await analysisRequest('report',source,data.model)
    saveFile(file,'report.html')
  }),
  close:()=>modal.close(),import:()=>importData(false),all:()=>filters=initialFilters(),
  standard:()=>importData(false),novartis:()=>importData(true),
  formatExport:exportChoices,
  export:()=>processAction(()=>download('full')),
  maskedExport:()=>processAction(()=>download('masked')),
  help:()=>show('OncoLens',`<p>${t('research')}</p><h3>${t('consult')}</h3><p>${t('helpPrediction')}</p><p>${t('riskInfo')}</p>${format()}<p>${t('notice')}</p>`),
  analyze:()=>processAction(async()=>{
    const folder=$('#novartis-folder')
    const files=folder?novartisFiles(folder.files):{train:$('#train').files[0],test:$('#test').files[0],demo:false}
    if(folder){
      const feedback=$('dialog .feedback')
      feedback.className='feedback'
      feedback.textContent=t('loading')
    }
    await analyze(files,data.model)
    backToOverview()
  }),
  reset:()=>processAction(async()=>{await demo();backToOverview()}),
  clear:()=>{filters=initialFilters();render()},
  validate:()=>processAction(async()=>{
    const test=$('#alternate')?.checked?$('#reference').files[0]:source.test
    const result=await request('validate',test,$('#submission').files[0])
    const feedback=$('.feedback')
    if(!feedback)return
    feedback.className='feedback valid'
    feedback.textContent=t('success')+' · '+t('ready')+' '+num(result.count)
  })
}
document.addEventListener('click',e=>{
  if(e.target===modal){
    const bounds=modal.getBoundingClientRect()
    if(e.clientX<bounds.left || e.clientX>bounds.right || e.clientY<bounds.top || e.clientY>bounds.bottom)modal.close()
    return
  }
  const element=e.target.closest('button,[data-patient],a')
  if(!element||busy)return
  const {action,lang:code,patient,info,group,page,sort,series}=element.dataset
  if(code){$('#status').hidden=true;setLanguage(code);render()}
  else if(patient)details(Number(patient))
  else if(info)show(t(info==='riskInfo'?'distribution':'survival'),`<p>${t(info==='kmInfo'&&data.novartis?'novartisKM':info)}</p>`)
  else if(group!==undefined){filters={...initialFilters(),group:Number(group)};location.hash='patients'}
  else if(page){filters.page+=Number(page);listPatients()}
  else if(sort){filters.direction=sort===filters.sort?-filters.direction:1;filters.sort=sort;filters.page=0;listPatients()}
  else if(series!==undefined){
    visible[series]=!visible[series]
    if(!visible.some(Boolean))visible[1-series]=true
    render()
  }
  else if(action?.startsWith('use-'))processAction(async()=>{
    await analyze(source,action.slice(4));render();notify(t('applied'))
  })
  else actionsMap[action]?.(element)
})
document.addEventListener('input',e=>{
  if(e.target.id==='search'){filters.q=e.target.value.trim().toLowerCase();filters.page=0;listPatients()}
})
document.addEventListener('change',e=>{
  const el=e.target
  if(el.id==='period'){horizon=Number(el.value);render()}
  if(['group','study'].includes(el.id)){filters[el.id]=Number(el.value);filters.page=0;listPatients()}
  if(el.type==='file'||el.id==='alternate'){
    const feedback=$('dialog[open] .feedback')||$('#app .feedback')
    if(feedback)feedback.textContent=''
    if(el.id==='novartis-folder'){
      const label=el.closest('label').querySelector('small')
      label.textContent=t('chooseFolder')
      if(!el.files.length)return
      try{
        const selection=novartisFiles(el.files)
        label.textContent='✓ '+num(selection.novartis.length)+' CSV'
      }catch(error){
        feedback.className='feedback error'
        feedback.textContent=errorMessage(error)
      }
    }else if(el.type==='file'){
      el.closest('label').querySelector('small').textContent=el.files.length?'✓ '+num(el.files[0].size/1024,1)+' KB':t('choose')
    }else{
      $('#alternate-file').hidden=!el.checked
      $('#reference-label').hidden=el.checked
    }
  }
})
window.addEventListener('hashchange',()=>{modal.close();render();scrollTo(0,0)})
modal.addEventListener('close',()=>{if(!modal.open) modal.replaceChildren()})
header()
if(snapshot) demo().then(render).catch(e=>{app.textContent=errorMessage(e)})
else account.sync()
