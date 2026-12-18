import {num,t} from './locale.js'

const paths={
  benchmark:'M3 4v15a1 1 0 0 0 1 1h17M6.5 14.5l4-4 3 2.5 6-7M15 6h4.5v4.5',
  compare:'M12 3v18M8 6H4a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h4m8 0h4a1 1 0 0 0 1-1V7a1 1 0 0 0-1-1h-4',
  queue:'M4 5h16M4 11h8M4 17h4M20.5 16a4.5 4.5 0 1 1-9 0 4.5 4.5 0 1 1 9 0M16 14v2l1 1',
  settings:'M3 7h4m4 0h10M3 17h10m4 0h4M11 7a2 2 0 1 1-4 0 2 2 0 0 1 4 0M17 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
  play:'M6 4a1 1 0 0 1 1.6-.8l13 8a1 1 0 0 1 0 1.6l-13 8A1 1 0 0 1 6 20z',
  external:'M12 5H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-7M11 13 21 3M14.5 3H21v6.5',
  refresh:'M4 9a8 8 0 1 1 0 6M4 4v5h5',
  plus:'M5 12h14M12 5v14',
  person:'M12 12a4.5 4.5 0 1 1 0-9 4.5 4.5 0 1 1 0 9 M4 21a8 6 0 0 1 16 0',
  lock:'M5 10h14a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1v-9a1 1 0 0 1 1-1M7.5 10V7a4.5 4.5 0 1 1 9 0v3M12 14v3',
  trash:'M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10l.3 7M14 10l-.3 7',
  overview:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  patients:'M15.8 21v-2a4.2 4.2 0 0 0-4.2-4.2H6.4A4.2 4.2 0 0 0 2.2 19v2 M13 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M16 3.3a4 4 0 0 1 0 7.5 M18 15a4 4 0 0 1 3.8 4v2',
  models:'m12 2 10 5.5L12 13 2 7.5zM2 12l10 5.5L22 12M2 16.5 12 22l10-5.5',
  validation:'M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6M8 14l3 3 5-5',
  help:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 4.9 2.3c-1.3 1-1.9 1.3-1.9 2.7M12 17h.01',
  info:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 11v5M12 7.5v.1',
  upload:'M12 16V3M7 8l5-5 5 5M4 14v5a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5',
  download:'M12 3v13m-5-5 5 5 5-5M4 14v5a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5',
  demo:'M9 3h6m-5 0v7L4 19a1.4 1.4 0 0 0 1.1 2h13.8a1.4 1.4 0 0 0 1.1-2l-6-9V3M7.5 14h9',
  events:'M2 12h5l3-9 4 18 3-9h5',
  median:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2',
  concordance:'M3 3v17a1 1 0 0 0 1 1h17M8 16v-4m5 4V5m5 11V9',
  right:'m9 6 6 6-6 6',left:'m15 6-6 6 6 6', down:'m6 9 6 6 6-6',arrow:'M4 12h16m-6-6 6 6-6 6',
  close:'M6 6l12 12M6 18 18 6', search:'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0M16 16l5 5',
  check:'m4 12 5 5 11-11', shield:'M12 2c3 2 6 3 9 3v6c0 5-4 9-9 11-5-2-9-6-9-11V5c3 0 6-1 9-3zM8 12l3 3 5-6',
  sort:'M8 4v16m-4-4 4 4 4-4M16 20V4l4 4m-4-4-4 4',
  calendar:'M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2M3 10h18M8 3v4m8-4v4',
}
export function icon(name, size=18) {
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[name]}"/></svg>`
}
export const levels=['low','medium','high']
export const category=p=>p.prob<.33?0:p.prob<.66?1:2

export function riskChart(patients) {
  const counts=[0,0,0]
  patients.forEach(p=>counts[category(p)]++)
  let offset=0
  const arcs=counts.map((count,i)=>{
    const amount=count/patients.length*100
    const gap=amount<100?Math.min(.65,amount/3):0
    const arc=`<circle class="${levels[i]}" cx="100" cy="100" r="84" pathLength="100" stroke-dasharray="${amount-gap} 100" stroke-dashoffset="${-offset}" transform="rotate(-90 100 100)"/>`
    offset+=amount
    return arc
  }).join('')
  return `<div class="distribution">
    <div class="ring"><svg viewBox="0 0 200 200" fill="none" stroke-width="24" aria-hidden="true">${arcs}</svg>
    <div><strong>${num(patients.length)}</strong><small>${t('subjects')}</small></div></div>
    <div class="legend">${counts.map((n,i)=>`<button class="${levels[i]}" data-group="${i}">
      <span><i></i>${t(levels[i])}</span><b>${n}</b><em>${num(100*n/patients.length,1)}%</em></button>`).join('')}</div>
  </div>`
}

// Redraw with pixel-based labels at every panel width, including mobile layouts.
export function plot(node,curves,period,visible) {
  const max = Math.max(...curves.map(c=>c.at(-1)[0]))
  const limit=period||max
  const render=()=>{
    const width=node.clientWidth,height=node.clientHeight
    if(width<80)return
    const left=44,right=width-13,top=12,base=height-28
    const x=day=>left+(right-left)*(day/limit)
    const y=frac=>base-(base-top)*frac
    let content=''
    for(let i=0;i<=4;i++){
      const pos=y(i/4)
      content+=`<path d="M${left} ${pos}H${right}" stroke="#dfe4ee" stroke-dasharray="${i?'4 4':'0'}"/>
      <text x="${left-10}" y="${pos+4}" text-anchor="end">${i*25}%</text>`
    }
    const n=width>530?6:4
    for(let i=0;i<=n;i++){
      const val=i*limit/n
      content+=`<text x="${x(val)}" y="${base+22}" text-anchor="${i===n?'end':'middle'}">${num(val,limit<10?1:0)}</text>`
    }
    curves.forEach((curve,index)=>{
      if(!visible[index])return
      const color=index?'#0eafab':'#6255ed'
      const end=Math.min(limit,curve.at(-1)[0])
      const path=curve.filter(([d])=>d<=end).map(([d,s],i)=>i?`H${x(d).toFixed(2)}V${y(s).toFixed(2)}`:`M${left} ${top}`).join('')+'H'+x(end)
      content+=`<defs><linearGradient id="shade${index}" x2="0" y2="1"><stop stop-color="${color}" stop-opacity=".13"/><stop offset="1" stop-color="${color}" stop-opacity=".01"/></linearGradient></defs>
      <path fill="url(#shade${index})" d="${path}V${base}H${left}Z"/>
      <path fill="none" stroke="${color}" stroke-linejoin="round" stroke-width="2.55" d="${path}"/>`
    })
    node.innerHTML=`<svg width="${width}" height="${height}">${content}<g id="cursor"></g></svg><div class="tip" hidden></div>`
    const tip=node.querySelector('.tip'),cursor=node.querySelector('#cursor')
    node.onpointermove=e=>{
      const pos=Math.min(right,Math.max(left,e.clientX-node.getBoundingClientRect().left))
      const day=(pos-left)/(right-left)*limit
      let lines=`<b>${t('day')} ${num(day)}</b>`
      let dots=`<path stroke="#98a0b6" stroke-dasharray="4 3" d="M${pos} ${top}V${base}"/>`
      curves.forEach((curve,i)=>{
        if(!visible[i]||day>curve.at(-1)[0])return
        const fraction=curve.findLast(([d])=>d<=day)[1]
        lines+=`<div>STUDYTYPE ${i+1} · ${num(fraction*100,1)}%</div>`
        dots+=`<circle cx="${pos}" cy="${y(fraction)}" r="4" fill="${i?'#0eafab':'#6255ed'}" stroke="white" stroke-width="2"/>`
      })
      cursor.innerHTML=dots
      tip.innerHTML=lines
      tip.hidden=false
      tip.style.left=Math.max(0,Math.min(width-tip.offsetWidth,pos>width/2?pos-tip.offsetWidth-10:pos+10))+'px'
    }
    node.onpointerleave=()=>{cursor.innerHTML='';tip.hidden=true}
  }
  const observer=new ResizeObserver(render)
  observer.observe(node)
  return observer
}
