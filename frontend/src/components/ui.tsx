import { useEffect, useRef } from 'react'
import type { ReactNode, ButtonHTMLAttributes } from 'react'
import { Check, AlertCircle, Clock3, LoaderCircle, X, CircleHelp, FileSearch } from 'lucide-react'
import { labels, probeName, duration } from '../api'
import type { Observation } from '../types'

export function Button({children,variant='secondary',loading=false,className='',...props}:ButtonHTMLAttributes<HTMLButtonElement>&{variant?:'primary'|'secondary'|'text';loading?:boolean}) {
  return <button type="button" className={`btn btn-${variant} ${className}`} {...props} disabled={props.disabled||loading}>{loading&&<LoaderCircle className="spin" size={17}/>} {children}</button>
}
export function Status({value,children}:{value:string;children?:ReactNode}) {
  const good=['complete','completed','success','restored'].includes(value)
  const warning=['failure','partial','faulty','denied','timeout','error','interrupted'].includes(value)
  const Icon=good?Check:warning?AlertCircle:['queued','running'].includes(value)?Clock3:CircleHelp
  return <span className={`status ${good?'positive':warning?'warning':'neutral'}`}><Icon size={14}/>{children||labels[value]||value}</span>
}
export function Empty({title,detail,action}:{title:string;detail:string;action?:ReactNode}) {
  return <div className="empty"><div className="empty-icon"><FileSearch size={28}/></div><h3>{title}</h3><p>{detail}</p>{action}</div>
}
export function Modal({title,children,onClose,wide=false}:{title:string;children:ReactNode;onClose:()=>void;wide?:boolean}) {
  const ref=useRef<HTMLDivElement>(null)
  useEffect(()=>{
    const old=document.activeElement as HTMLElement|null
    ref.current?.focus()
    const overflow=document.body.style.overflow; document.body.style.overflow='hidden'
    function keyboard(event:KeyboardEvent){
      if(event.key==='Escape')onClose()
      if(event.key==='Tab'){
        const elements=ref.current?.querySelectorAll<HTMLElement>('button:not(:disabled), a[href], input, select, textarea, [tabindex="0"]')
        if(!elements?.length)return
        const first=elements[0],last=elements[elements.length-1]
        if(event.shiftKey&&(document.activeElement===first||document.activeElement===ref.current)){event.preventDefault();last.focus()}
        else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first.focus()}
      }
    }
    document.addEventListener('keydown',keyboard)
    return()=>{document.body.style.overflow=overflow;document.removeEventListener('keydown',keyboard);old?.focus()}
  },[onClose])
  return <div className="modal-backdrop" onClick={onClose}><div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-label={title} className={`modal ${wide?'modal-wide':''}`} onClick={event=>event.stopPropagation()}><div className="modal-heading"><h2>{title}</h2><button className="icon-button" onClick={onClose} aria-label="关闭"><X size={20}/></button></div><div className="modal-body">{children}</div></div></div>
}
export function EvidenceDetails({item}:{item:Observation}) {
  return <><div className="evidence-meta"><Status value={item.status}/><span>{item.subject_id}</span><span>{duration(item.duration_ms)}</span></div><dl className="evidence-dl"><dt>证据编号</dt><dd className="mono">{item.evidence_id}</dd><dt>采集时间</dt><dd>{new Date(item.started_at).toLocaleString('zh-CN',{hour12:false})}</dd><dt>请求结果</dt><dd>{labels[item.outcome]||item.outcome}</dd><dt>请求路径</dt><dd>{item.requested_path||'被动状态采集'}</dd><dt>实际出口</dt><dd>{item.observed_path==='unknown'?'尚未独立验证':item.observed_path}</dd></dl>{item.message&&<p className="form-note">{item.message}</p>}<pre className="json-block">{JSON.stringify(item.data,null,2)}</pre></>
}
export function EvidenceList({items}:{items:Observation[]}) {
  return <div className="evidence-list">{items.map(item=><details key={item.evidence_id}><summary><span><FileSearch size={17}/><strong>{probeName(item.probe_id)}</strong><small>{item.subject_id}</small></span><span><Status value={item.outcome==='failure'?'failure':item.status}/><small>{duration(item.duration_ms)}</small></span></summary><div className="evidence-detail"><EvidenceDetails item={item}/></div></details>)}</div>
}
