import {lang, num, t} from './locale.js'
import {icon} from './graphics.js'

// The standalone demo excludes this module, including the workspace-only stylesheet.
const style = document.createElement('link')
style.rel = 'stylesheet'
style.href = '/benchmark.css'
document.head.append(style)

const $ = selector=>document.querySelector(selector)
const defaults = ()=>({model:'rsf', folds:3, repeats:1, horizon:365, imputation:'median', masked:true})
const statuses = {queued:'runQueued',running:'runRunning',completed:'runCompleted',cancelled:'runCancelled',failed:'runFailed'}
const active = run=>run.status==='queued'||run.status==='running'
const metrics = [['c1','C · STUDYTYPE 1'],['c2','C · STUDYTYPE 2'],['score','Score']]
const labels = {model:'model',folds:'runFolds',repeats:'runRepeats',horizon:'runHorizon',imputation:'runImputation',masked:'runIdType',inner:'runInner',seed:'runSeed',bootstrap:'runBootstrap'}
const formats = {html:'benchmark.html',json:'benchmark.json',masked:'masked.csv',csv:'submission.csv'}
const text = value=>String(value).replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]))
const modelName = name=>name?text(t('runModel_'+name)):'—'
const estimate = value=>Number.isFinite(value)? num(value,5) : '—'
const shortId = run=>'#'+text(run.id.slice(-8))
const dateLabel = value=>new Date(value).toLocaleString(lang==='ru'?'ru-RU':'en-GB',
  {day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit',second:'2-digit'})
const post = fields=>({method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(fields)})

function setting(name,value){
  if(value==null)return '—'
  if(name==='model')return modelName(value)
  if(name==='imputation')return text(t('impute_'+value))
  if(name==='masked')return t(value?'idsMasked':'idsFull')
  return text(value)
}

function control(name,items,value){
  const options=items.map(([key,label])=>
    `<option value="${text(key)}" ${key===value?'selected':''}>${label}</option>`).join('')
  return `<div class="select"><select name="${name}" id="bm-${name}">${options}</select>${icon('down',15)}</div>`
}

function formFields(config){
  const choose=(name,items)=>`
    <label class="run-field">${t(labels[name])}
      ${control(name,items.map(key=>[key,setting(name,key)]),config[name])}
    </label>`
  return `
    ${choose('model',['rsf','xgb','elastic','all'])}
    <div id="run-all-note" class="detail" ${config.model==='all'?'':'hidden'}>${t('allHint')}</div>
    <div class="run-fields">
      ${choose('folds',[2,3,4,5])}${choose('repeats',[1,2,3,4,5])}
      <label class="run-field">${t('runHorizon')}
        <input id="bm-horizon" type="number" name="horizon" required min="100" max="3650" value="${Number(config.horizon)}">
      </label>
      ${choose('imputation',['median','knn'])}
    </div>
    <label class="alternate"><input type="checkbox" id="bm-full" ${config.masked?'':'checked'}>${t('runFull')}</label>
    <div id="run-export-note" class="detail">${t(config.masked?'runMasked':'runFullHint')}</div>`
}

function statusBadge(run){
  const status=Object.hasOwn(statuses,run.status)?run.status:'failed'
  return `<span class="run-status ${status}"><i></i>${t(statuses[status])}</span>`
}

function progressBar(run){
  const done=Number(run.done),total=Number(run.total)
  return `<div class="run-progress">
    <progress value="${done}" max="${total}" aria-label="${t('runProgress')}"></progress>
    <span>${done}/${total}</span></div>`
}

function runRow(run,selected){
  const id=text(run.id)
  return `<div class="run-row ${selected?'current':''}" data-status="${text(run.status)}">
    <button class="run-select" type="button" data-action="viewRun" data-run="${id}" aria-pressed="${selected}">
      <span><strong>${modelName(run.config.model)}</strong>
        <small>${shortId(run)} · ${text(dateLabel(run.created))} · ${t(run.demo?'demo':'loaded')}</small>
      </span>
      <span class="run-state">${statusBadge(run)}${progressBar(run)}</span>
    </button>
    ${active(run)?`<button type="button" class="run-stop" data-action="cancelRun" data-run="${id}"
      title="${t('runCancel')}" aria-label="${t('runCancel')} ${shortId(run)}">${icon('close',17)}</button>`:''}
  </div>`
}

function metricTable(run){
  const rows=Object.entries(run.metrics).sort(([,x],[,y])=>y.score-x.score)
  if(!rows.length)return ''
  return `<div class="scroll"><table class="benchmark-scores">
    <thead><tr><th>${t('model')}</th>${metrics.map(([,key])=>`<th>${key}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(([name,values])=>`<tr>
      <td><b>${modelName(name)}</b></td>
      ${metrics.map(([key])=>`<td>${estimate(values[key])}</td>`).join('')}
    </tr>`).join('')}</tbody></table></div>
    <p class="run-copy">${t('runScore')}</p>`
}

function configDetails(run){
  const hashes={...run.hashes,...run.outputs}
  return `<details class="run-details">
    <summary>${t('runConfig')} · SHA-256 · ${t('runFeatures')} (${num(run.features.length)})</summary>
    <dl><dt>ID</dt><dd><code>${text(run.id)}</code></dd>
    ${Object.entries(run.config).map(([key,value])=>`<dt>${text(t(labels[key]||key))}</dt><dd>${setting(key,value)}</dd>`).join('')}
    ${Object.entries(hashes).map(([key,value])=>`<dt>${text(key)}</dt><dd><code>${text(value)}</code></dd>`).join('')}
    <dt>${t('runFeatures')}</dt><dd><code>${run.features.map(text).join(', ')}</code></dd>
    </dl>
  </details>`
}

function calibrationPanel(group,points){
  const ticks=[0,50,100]
  const valid=points.filter(p=>[p.observed,p.predicted].every(x=>Number.isFinite(x)&&x>=0&&x<=1))
  const coords=valid.map(p=>[34+190*p.predicted,206-190*p.observed])
  const color=group==='1'?'#6452e9':'#008a80'
  return `<section>
    <b>STUDYTYPE ${group}</b>
    ${!coords.length?`<p>${t('noRunBins')}</p>`:`<svg viewBox="0 0 251 239" role="img" aria-label="${t('calibrationPlot')} · ${group}">
      ${ticks.map(n=>`<path d="M${34+1.9*n} 16v190M34 ${206-1.9*n}h190" fill="none" stroke="#dae0ee"/>
        <text x="${34+1.9*n}" y="226" text-anchor="middle">${n}%</text>
        <text x="29" y="${210-1.9*n}" text-anchor="end">${n}%</text>`).join('')}
      <path d="M34 206L224 16" stroke="#838fa9" stroke-dasharray="5 4"/>
      <polyline points="${coords.map(p=>p.join(',')).join(' ')}" fill="none" stroke="${color}" stroke-width="2"/>
      ${coords.map(([x,y],i)=>`<circle cx="${x}" cy="${y}" r="4.8" fill="${color}" stroke="white">
        <title>${num(100*valid[i].predicted,1)}% → ${num(100*valid[i].observed,1)}% · n = ${num(valid[i].n)}</title>
      </circle>`).join('')}
    </svg>`}
  </section>`
}

function reportDetail(report,name){
  const row=report.models[name]
  const groups=['1','2']
  const interval=key=>`${estimate(row.means[key])}<small>${row.ci95[key].map(estimate).join(' – ')}</small>`
  const timed=(group,key)=>{
    const item=row.time_metrics[group][key]
    return `${estimate(item.mean)}<small>${num(item.supported)} / ${num(report.design.folds*report.design.repeats)}</small>`
  }
  return `<div class="row"><div><b>Score</b> · ${interval('score')}</div><span>${t('runHorizon')} · ${num(report.horizon)}</span></div>
    <div class="scroll"><table><thead><tr><th>${t('measure')}</th><th>STUDYTYPE 1</th><th>STUDYTYPE 2</th></tr></thead><tbody>
      <tr><td>Harrell C ↑</td>${groups.map(g=>`<td>${interval('c'+g)}</td>`).join('')}</tr>
      ${[['brier','Brier ↓'],['auc','AUC ↑'],['uno','Uno C ↑']].map(([key,label])=>`<tr><td>${label}</td>
        ${groups.map(g=>`<td>${timed(g,key)}</td>`).join('')}</tr>`).join('')}
    </tbody></table></div>
    <p>${t('runIntervals')}</p>
    <h3>${t('calibrationPlot')}</h3>
    <div class="run-plots">${groups.map(g=>calibrationPanel(g,row.calibration[g])).join('')}</div>
    <p>${t('runAxes')}</p>
    <p>${t('runLimitations')}</p>`
}

function runFiles(run){
  const download=(kind,label,primary=false)=>`<button type="button" data-action="runDownload" data-kind="${kind}"
    data-run="${text(run.id)}" class="btn ${primary?'primary':'secondary'} small">${icon('download',15)}${t(label)}</button>`
  if(run.status!=='completed'){
    return run.done>0?`<div class="actions">${download('json','runCheckpoint')}</div>`:''
  }
  return `<div class="actions">
    <button type="button" data-action="reviewRun" data-run="${text(run.id)}" class="btn primary small">${icon('models',15)}${t('reviewRun')}</button>
    ${download('html','runReport')}${download('json','runData')}
    ${download('masked','runMaskedCSV')}
    ${run.config.masked===false?download('csv','runFullCSV'):''}
  </div><div class="detail">${t('runModelExport')} · ${modelName(run.export_model)} · ${t('runExportHint')}
    ${run.config.masked===false?t('runFullHint'):''}</div>`
}

function resultCard(run,eligibilityNotice){
  const pending=run.done===run.total?'runFinalizing':'runPending'
  return `<section class="panel run-result" id="run-result">
    <div class="row">
      <h2>${t('runResult')} <span>${shortId(run)}</span></h2>
      ${statusBadge(run)}
    </div>
    ${eligibilityNotice(run.eligibility)}
    ${run.status==='failed'?`<div class="warn">${t('runFailedHint')}</div>`:''}
    ${active(run)?`<p class="run-copy">${t(pending)}</p>`:''}
    ${run.status!=='completed'&&run.done>0?`<p class="run-copy">${t('incomplete')}</p>`:''}
    ${metricTable(run)}
    ${runFiles(run)}
    ${configDetails(run)}
  </section>`
}

function compareRows(a,b){
  const rows=[]
  function row(label,left,right,difference){
    const equal=left===right
    rows.push(`<tr class="${equal?'':'different'}"><td>${label}</td><td>${left}</td><td>${right}</td>
      <td>${difference??t(equal?'noChange':'runChanged')}</td></tr>`)
  }
  function keys(x,y){
    return [...new Set([...Object.keys(x),...Object.keys(y)])]
  }

  function scores(label,left,right){
    for(const [key,metric] of metrics){
      const x=left?.[key],y=right?.[key]
      const delta=Number.isFinite(x)&&Number.isFinite(y)?(y>x?'+':'')+estimate(y-x):'—'
      row(`${label} · ${metric}`,estimate(x),estimate(y),delta)
    }
  }
  row(t('model'),modelName(a.config.model),modelName(b.config.model))
  if(a.config.model==='all'||b.config.model==='all'){
    row(t('runModelExport'),modelName(a.export_model),modelName(b.export_model))
  }
  if(a.export_model!==b.export_model){
    scores(t('runModelExport'),a.metrics[a.export_model],b.metrics[b.export_model])
  }
  for(const name of keys(a.metrics,b.metrics)){
    if(a.metrics[name]&&b.metrics[name]||a.config.model==='all'||b.config.model==='all'){
      scores(modelName(name),a.metrics[name],b.metrics[name])
    }
  }
  const removed=a.features.filter(x=>!b.features.includes(x))
  const added=b.features.filter(x=>!a.features.includes(x))
  const features=run=>`<code>${run.features.map(text).join(', ')}</code>`
  const changes=[removed,added].map((names,i)=>names.length?
    `<strong>${t(i?'runAddedFeatures':'runRemovedFeatures')}</strong> <code>${names.map(text).join(', ')}</code>`:'').filter(Boolean)
  row(t('runFeatures'),features(a),features(b),changes.join('<br>')||t('noChange'))
  for(const key of keys(a.config,b.config)){
    if(key!=='model')row(text(t(labels[key]||key)),setting(key,a.config[key]),setting(key,b.config[key]))
  }
  const digest=value=>value?`<code>${text(value)}</code>`:'—'
  for(const name of ['hashes','outputs']){
    const x=a[name]||{},y=b[name]||{}
    for(const key of keys(x,y)){
      row(`SHA-256 · ${text(key)}`,digest(x[key]),digest(y[key]))
    }
  }
  return rows.join('')
}

function comparison(runs,base,current){
  const title=`<h2>${icon('compare',19)}${t('runDifferences')}</h2>`
  if(runs.length<2)return `<div class="block">${title}<p class="detail">${t('comparePrompt')}</p></div>`
  const choices=runs.map(r=>[r.id,`${shortId(r)} · ${modelName(r.config.model)} · ${text(dateLabel(r.created))}`])
  return `<div class="block">
    ${title}
    <div class="run-pair">
      <label class="run-field">${t('runBase')}${control('base',choices,base.id)}</label>
      <label class="run-field">${t('runVs')}${control('current',choices,current.id)}</label>
    </div>
    <p class="detail">${t('compareHint')} ${[base,current].some(r=>r.status!=='completed')?t('incomplete'):''}</p>
    </div>
    <div class="scroll"><table class="run-diff">
      <thead><tr><th>${t('comparedField')}</th><th>${shortId(base)}</th><th>${shortId(current)}</th><th>${t('runChange')}</th></tr></thead>
      <tbody>${compareRows(base,current)}</tbody></table></div>`
}

export function benchmarkControls(ui){
  const {account,button,fileInput,show,processAction,notify,request,transport,
    saveFile,eligibilityNotice,cohort,onPage}=ui
  let config=defaults(), files, runs=[], selected, baseId, currentId
  let sequence=0, timer, signature

  function unmount(){
    sequence++
    clearTimeout(timer)
    signature=null
  }

  function reset(){
    unmount()
    runs=[]
    selected=baseId=currentId=files=undefined
    config=defaults()
  }

  function renderSource(){
    const {data,source}=cohort()
    const choosePair=Boolean(source.novartis && !files)
    $('#run-start').disabled=choosePair
    if(choosePair){
      $('#run-source').innerHTML=`
        <div class="row"><b>${icon('info',17)}${t('novartis')}</b>
          ${button('runImport','chooseData',null,'link')}</div>
        <span class="detail">${t('novartisBenchmark')}</span>`
      return
    }
    const name=files?'selectedFiles':source.demo?'demo':'loaded'
    $('#run-source').innerHTML=`
      <div class="row"><b>${icon(files||!source.demo?'validation':'demo',17)}${t(name)}</b>
        ${files?button('restoreRunSource',source.novartis?'clear':'useCurrent',null,'link'):account.canImport()
          ?button('runImport','chooseData',null,'link'):button('registerForm','register',null,'link')}
      </div>
      <span class="detail">${files?`train.csv · ${num(files.train.size/1024,1)} KB · test.csv · ${num(files.test.size/1024,1)} KB`:
        `${t('train')} ${num(data.count)} · ${t('test')} ${num(data.patients.length)}`}</span>
      ${!account.canImport()?`<div class="detail">${t('runGuest')}</div>`:''}
      ${files?'':eligibilityNotice(data.eligibility)}`
  }

  function renderComparison(){
    const root=$('#run-compare')
    if(!root)return
    root.hidden=!runs.length
    const current=runs.find(r=>r.id===currentId)||runs[0]
    const base=runs.find(r=>r.id===baseId&&r!==current)||runs.find(r=>r!==current)
    root.innerHTML=comparison(runs,base,current)
    if(base&&current){
      baseId=base.id
      currentId=current.id
      $('#bm-base').onchange=e=>{
        if(e.target.value===currentId)currentId=baseId
        baseId=e.target.value
        renderComparison()
      }
      $('#bm-current').onchange=e=>{
        if(e.target.value===baseId)baseId=currentId
        currentId=e.target.value
        renderComparison()
      }
    }
  }

  function renderRuns(){
    const root=$('#run-list')
    if(!root)return
    const current=runs.find(run=>run.id===selected)||runs[0]
    const expanded=$('.run-details')?.open && selected===current?.id
    const position=root.scrollTop
    selected=current?.id
    root.innerHTML=runs.length?runs.map(run=>runRow(run,run===current)).join(''):`
      <div class="run-empty">${icon('queue',29)}
      <b>${t('runsEmpty')}</b><span>${t('runsPrompt')}</span></div>`
    root.scrollTop=position
    $('#run-count').textContent=num(runs.length)
    $('#run-view').innerHTML=current?resultCard(current,eligibilityNotice):''
    if(expanded&&current)$('.run-details').open=true
    renderComparison()
  }

  async function refreshRuns(){
    if(!onPage()||!$('#run-list'))return
    clearTimeout(timer)
    const ticket=++sequence
    try{
      const state=await transport('runs')
      if(sequence!==ticket)return
      $('#run-errors').hidden=true
      const next=JSON.stringify(state)
      if(next!==signature){
        runs=state.runs
        $('#run-storage').innerHTML=icon(state.encrypted?'lock':'info',16)+t(state.encrypted?'runEncrypted':'runUnencrypted')
        renderRuns()
        signature=next
      }
    }catch(error){
      if(sequence!==ticket||error.name==='AbortError')return
      $('#run-errors').hidden=false
    }
    timer=setTimeout(refreshRuns,runs.some(active)?1200:12000)
  }

  function readForm(){
    const field=name=>$('#bm-'+name).value
    config={
      model:field('model'),folds:Number(field('folds')),repeats:Number(field('repeats')),
      horizon:Number(field('horizon')),imputation:field('imputation'),masked:!$('#bm-full').checked
    }
    $('#run-all-note').hidden=config.model!=='all'
    $('#run-export-note').textContent=t(config.masked?'runMasked':'runFullHint')
  }

  function mount(root){
    root.innerHTML=`<div class="wrap page benchmark">
      <div class="page-head"><div><h1>${t('benchmark')}</h1><span class="badge">${icon('benchmark',15)}${t('cv')}</span></div>
      <div id="run-storage"></div></div>
      <div class="run-layout">
        <section class="panel block run-start">
          <h2>${icon('settings',19)}${t('newRun')}</h2>
          <div id="run-source"></div>
          <form id="run-form">
            ${formFields(config)}
            <div class="feedback" role="alert"></div>
            <button type="submit" class="btn primary" id="run-start">${icon('play')}${t('runStart')}</button>
          </form>
          <div class="detail">${t('runPrivacy')}</div>
        </section>
        <div class="run-workspace">
          <section class="panel run-history">
            <div class="row">
              <h2>${icon('queue',19)}${t('runQueue')} <span id="run-count"></span></h2>
              <button type="button" data-action="refreshRuns" class="link" aria-label="${t('refreshRuns')}" title="${t('refreshRuns')}">${icon('refresh')}</button>
            </div>
            <div id="run-errors" class="warn" hidden>${t('runsUnavailable')}</div>
            <div id="run-list"><div class="spinner" role="status"></div></div>
          </section>
          <div id="run-view"></div>
        </div>
      </div>
      <section id="run-compare" class="panel table-panel" hidden></section>
    </div>`
    renderSource()
    $('#run-form').onchange=readForm
    $('#run-form').onsubmit=e=>{
      e.preventDefault()
      readForm()
      processAction(async()=>{
        if(!files && cohort().source.novartis)throw Error('novartisBenchmark')
        const {train,test}=files||cohort().source
        const response=await request('benchmark',train,test,undefined,undefined,config)
        files=baseId=currentId=undefined
        selected=response.id
        notify(t('runAdded'))
        if(!$('#run-list'))return
        config.masked=true
        $('#bm-full').checked=false
        $('#run-export-note').textContent=t('runMasked')
        renderSource()
        $('#run-list').scrollTop=0
        $('#run-form .feedback').textContent=''
        await refreshRuns()
        if(innerWidth<=820)$('#run-list')?.scrollIntoView({block:'center'})
      })
    }
    refreshRuns()
  }

  return {
    mount,unmount,reset,
    actions:{
      refreshRuns,
      runImport:()=>show(t('chooseData'),`
        <p>${t('runDataHint')}</p><details><summary>${t('format')}</summary><p>${t('schemaHint')}</p></details>
        ${fileInput('run-train','train.csv')}${fileInput('run-test','test.csv')}
        <div class="feedback" role="alert"></div>
        <div class="actions">${button('useRunFiles','useFiles','check','primary')}${button('close','cancel')}</div>`),
      useRunFiles:()=>processAction(()=>{
        const train=$('#run-train').files[0],test=$('#run-test').files[0]
        if(!train||!test)throw Error('required')
        if([train,test].some(file=>!file.size||file.size>5*1024*1024))throw Error('file_size')
        files={train,test}
        $('dialog').close()
        renderSource()
      }),
      restoreRunSource:()=>{files=undefined;renderSource()},
      viewRun:element=>{
        selected=element.dataset.run
        renderRuns()
        $('#run-result').scrollIntoView({block:'nearest'})
      },
      cancelRun:element=>{
        const run=runs.find(r=>r.id===element.dataset.run)
        if(!run||!active(run))return
        show(t('cancelTitle'),`<p><b>${modelName(run.config.model)} · ${shortId(run)}</b></p>
          <p>${t('cancelHint')}</p>
          <div class="feedback" role="alert"></div>
          <div class="actions"><button class="btn danger" type="button" data-action="confirmRunCancel"
            data-run="${text(run.id)}">${t('runCancel')}</button>${button('close','keepRunning')}</div>`)
      },
      confirmRunCancel:element=>processAction(async()=>{
        await transport('cancel',post({id:element.dataset.run}))
        $('dialog').close()
        notify(t('runCancelledNote'))
        await refreshRuns()
      }),
      reviewRun:element=>processAction(async()=>{
        const run=runs.find(item=>item.id===element.dataset.run)
        if(!run||run.status!=='completed')return
        const blob=await transport('run-file',post({id:run.id,kind:'json'}),true,run.outputs['benchmark.json'])
        const report=JSON.parse(await blob.text())
        if(!runs.some(item=>item.id===run.id))return
        const options=Object.keys(report.models).map(name=>[name,modelName(name)])
        show(t('reviewRun')+' · '+shortId(run),`
          <div class="run-review">
            <label class="run-field">${t('model')}${control('detail',options,run.export_model)}</label>
            <div id="run-detail"></div>
          </div>`)
        const select=$('#bm-detail')
        select.onchange=()=>{$('#run-detail').innerHTML=reportDetail(report,select.value)}
        select.onchange()
      }),
      runDownload:element=>processAction(async()=>{
        const {run:id,kind}=element.dataset
        const blob=await transport('run-file',post({id,kind}),true)
        const run=runs.find(r=>r.id===id)
        saveFile(blob,kind==='json'&&run?.status!=='completed'?'checkpoint.json':formats[kind])
      })
    }
  }
}
