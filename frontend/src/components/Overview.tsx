import { ArrowRight, Monitor, Box, Server, Globe2, FileText, Check, Network, Settings2, Search, Wrench, AlertTriangle, CircleHelp, Radio, Clock3 } from 'lucide-react'
import { Button, Empty, Status } from './ui'
import type { Bootstrap, Config, Page, Summary } from '../types'
import { date, platformName } from '../api'
import './overview.css'

export function SessionTable({sessions,onOpen,baseline,onBaseline,onCompare}:{sessions:Summary[];onOpen:(id:string)=>void;baseline?:string|null;onBaseline?:(id:string)=>void;onCompare?:(id:string)=>void}) {
  return <div className="table-scroll"><table><thead><tr><th>调查</th><th>设备</th><th>结果</th><th>时间</th><th><span className="sr-only">操作</span></th></tr></thead><tbody>{sessions.map(item=><tr key={item.id}><td><button className="row-title" onClick={()=>onOpen(item.id)}><FileText size={18}/><span><strong>{item.objective}</strong><small>{item.evidence_count} 条证据 · {item.case_id}{baseline===item.id&&' · 当前基线'}</small></span></button></td><td><span className="device-cell"><Monitor size={18}/><span>{item.subject_count} 台设备<small>{item.subjects.map(subject=>subject.id).join('、')}</small></span></span></td><td><Status value={item.failed_requests?'failure':item.status}/><small className="cell-sub">{item.request_count?`${item.passed_requests} / ${item.request_count} 请求符合预期`:'尚无请求结果'}</small></td><td className="nowrap muted">{date(item.started_at)}</td><td className="actions-cell">{onBaseline&&<button className="text-button" disabled={baseline===item.id||item.status!=='complete'} onClick={()=>onBaseline(item.id)}>{baseline===item.id?'已设基线':'设为基线'}</button>}{onCompare&&baseline&&baseline!==item.id&&<button className="text-button" onClick={()=>onCompare(item.id)}>对比</button>}<button className="icon-button" onClick={()=>onOpen(item.id)} aria-label="查看调查报告"><ArrowRight size={19}/></button></td></tr>)}</tbody></table></div>
}

function Node({icon:Icon,title,detail,tone='teal'}:{icon:typeof Monitor;title:string;detail:string;tone?:string}) {
  return <div className="path-node"><span className={`node-icon ${tone}`}><Icon size={25}/></span><span><strong>{title}</strong><small>{detail}</small></span></div>
}

export function ConnectionMap({config}:{config:Config}) {
  const local=config.subjects.find(subject=>subject.id===config.collector_host_id)!
  const proxy=config.targets.find(target=>target.kind==='mihomo'&&target.subject_id===local.id)
  const http=config.targets.filter(target=>target.kind==='http')
  const servers=config.targets.filter(target=>target.kind==='vps')
  return <div className="connection-map"><div className="path-label">本机请求路径 <span>配置关系 · 实际出口待验证</span></div><div className="path-line"><Node icon={Monitor} title={local.id} detail={platformName(local.platform)}/><span className="connector"/>{proxy&&<><Node icon={Box} title="Mihomo" detail={proxy.unix_socket?'Unix socket':proxy.controller||'待配置入口'} tone="blue"/><span className="connector uncertain"/></>}<Node icon={Globe2} title="请求目标" detail={http.length?`${http.length} 项 HTTP / TLS 配置`:'尚未配置探针'}/></div>{servers.map((server,index)=><div key={`${server.subject_id}-${index}`}><div className="path-divider"/><div className="path-label">SSH 管理连接 <span>与应用流量路径分开观测</span></div><div className="path-line server-path"><Node icon={Monitor} title={local.id} detail="采集主机"/><span className="connector dashed"/><Node icon={Server} title={server.subject_id} detail="SSH 只读采集" tone="gray"/><div className="management-note"><Network size={19}/><span>服务、进程与监听状态</span></div></div></div>)}</div>
}

function scanSummary(latest:Summary) {
  const pending=latest.request_count-latest.passed_requests-latest.failed_requests
  if(latest.failed_requests>0) return {
    tone:'failure', title:`最近检测：${latest.failed_requests} 次请求未达预期。`,
    label:'请求未达到预期', count:latest.failed_requests,
    detail:`${latest.passed_requests} 次符合预期 · ${latest.failed_requests} 次失败${pending?` · ${pending} 次待确认`:''}`,
    context:'已保留失败现场。查看请求结果与设备状态，继续判断原因。',
  }
  if(latest.request_count===0) return {
    tone:'unknown',title:'已采集状态，尚未验证访问。',label:'还没有请求结果',count:null,
    detail:'本次没有 HTTP 请求结果',context:'当前记录只能说明设备状态。添加或检查 HTTP 探针后，可验证实际请求。',
  }
  if(pending>0) return {
    tone:'unknown',title:'部分请求尚无明确结果。',label:'请求结果待确认',count:pending,
    detail:`${latest.passed_requests} 次符合预期 · ${pending} 次未完成`,
    context:'查看未完成探针的原因；采集失败不能直接证明网络故障。',
  }
  if(latest.status!=='complete') return {
    tone:'partial',title:'已测请求通过，部分状态未采到。',label:'请求响应符合预期',count:latest.passed_requests,
    detail:`${latest.passed_requests} 次符合预期 · 状态采集不完整`,
    context:'所测请求均符合预期，仍有设备状态需要补充。',
  }
  return {
    tone:'success',title:`最近 ${latest.request_count} 次请求均符合预期。`,label:'请求响应符合预期',count:latest.passed_requests,
    detail:`${latest.passed_requests} 次符合预期`,context:'结果仅适用于这次所测请求，不代表所有应用或路径持续可用。',
  }
}

interface Props {
  data:Bootstrap
  onNavigate:(page:Page)=>void
  onScan:()=>void
  onRecord:()=>void
  onOpen:(id:string)=>void
  onOpenLab?:(id:string)=>void
  busy:boolean
}

export default function Overview({data,onNavigate,onScan,onRecord,onOpen,onOpenLab,busy}:Props) {
  const latest=data.sessions[0]
  const result=latest?scanSummary(latest):null
  const verifiedLabs=data.labs.filter(item=>item.phase==='restored'&&item.verification?.success)
  const ResultIcon=result?.tone==='success'?Check:result?.tone==='failure'?AlertTriangle:CircleHelp
  const recordLabels:Record<string,string>={complete:'已完成',stopped:'已停止',interrupted:'意外中断',running:'进行中',error:'执行失败'}
  return <div className="overview-page">
    <header className="work-heading"><div><h1>网络调查</h1><p>检查连接，捕捉断流，用前后证据确认变化。</p></div><div className="inline-actions"><Button disabled={busy} onClick={onRecord}><Radio size={17}/>连续留证</Button><Button variant="primary" loading={busy} onClick={onScan}><Search size={17}/>立即检测</Button></div></header>
    <div className="investigation-layout"><div className="investigation-main">
      <section className="diagnostic-result panel">
        <div className="section-kicker"><span>最近检测</span><span>{latest?date(latest.started_at):'等待首次检测'}</span></div>
        <div className={`result-title ${result?.tone||'unknown'}`}><ResultIcon size={22}/><h2>{result?.title||'还没有网络检测结果'}</h2></div>
        <p className="result-description">{result?.context||'添加要检查的设备和连接，或直接检测当前主机。每次检测都会留下可回看的现场。'}</p>
        {latest?<><dl className="result-facts"><div><dt>诊断对象</dt><dd>{latest.subject_count}<small>台设备</small></dd></div><div><dt>请求符合预期</dt><dd>{latest.passed_requests}<small>/ {latest.request_count}</small></dd></div><div><dt>现场证据</dt><dd>{latest.evidence_count}<small>条</small></dd></div></dl><div className="result-bottom"><span>已检测 · 未执行真实网络修复</span><button className="text-button" onClick={()=>onOpen(latest.id)}>查看报告<ArrowRight size={16}/></button></div></>:<div className="result-bottom"><span>{data.config.targets.length} 项已配置检查 · {data.config.collector_host_id}</span><button className="text-button" onClick={()=>onNavigate('settings')}>调整检测范围<ArrowRight size={16}/></button></div>}
      </section>
      <section className="recording-section"><div className="section-title"><div><h2>连续留证</h2><p>每个色块对应一轮实际检测，点击查看现场。</p></div><Radio size={19}/></div>
       {data.recordings.length?data.recordings.slice(0,5).map(record=><article className="recording-row" key={record.id}><div className="recording-heading"><strong>{record.objective}</strong><span>{recordLabels[record.status]}</span></div><div className="sample-strip">{record.session_ids.map((id,index)=>{const sample=data.sessions.find(item=>item.id===id);return <button key={id} className={sample?.failed_requests?'failed':sample?.request_count&&sample.passed_requests===sample.request_count?'passed':'unknown'} title={`第 ${index+1} 轮 · ${sample?.failed_requests||0} 次请求未达预期`} aria-label={`查看第 ${index+1} 轮检测`} onClick={()=>onOpen(id)}/>})}{!record.session_ids.length&&<span className="muted">尚无已完成轮次</span>}</div><div className="recording-meta"><span>{date(record.started_at)} · {record.session_ids.length} 轮</span><span>{record.failed_requests} / {record.request_count} 次请求未达预期</span></div></article>):<div className="recording-empty"><Clock3 size={22}/><div><h3>问题偶尔才发生？</h3><p>在复现期间连续检测，保留断流前后的变化。</p></div><button className="text-button" disabled={busy} onClick={onRecord}>开始留证<ArrowRight size={16}/></button></div>}
      </section>
      <section><div className="section-title"><h2>最近记录</h2><button className="text-button" onClick={()=>onNavigate('history')}>全部记录<ArrowRight size={16}/></button></div><div className="panel">{data.sessions.length?<SessionTable sessions={data.sessions.slice(0,4)} onOpen={onOpen}/>:<Empty title="检测记录会出现在这里" detail="保留请求结果与设备状态，用作下次调查的比较基线。"/>}</div></section>
    </div><aside className="context-rail">
      <section><div className="rail-heading"><h2>检测范围</h2><button className="icon-button" aria-label="配置检测范围" onClick={()=>onNavigate('settings')}><Settings2 size={17}/></button></div><dl className="scope-facts"><div><dt>运行主机</dt><dd>{data.config.collector_host_id}</dd></div><div><dt>诊断对象</dt><dd>{data.config.subjects.length} 台设备</dd></div><div><dt>已配置检查</dt><dd>{data.config.targets.length} 项</dd></div></dl><button className="text-button" onClick={()=>onNavigate('devices')}><Network size={16}/>查看设备与连接</button></section>
      <section className="lab-invitation"><span className="rail-icon"><Wrench size={20}/></span><h2>把故障走通一次</h2><p>在隔离环境复现请求失败，定位原因，修复后再测原请求。</p><Button onClick={()=>onNavigate('lab')}>进入故障演练<ArrowRight size={16}/></Button><small>仅操作本工具创建的模拟服务</small></section>
      <section><div className="rail-heading"><h2>已验证的修复</h2><span>{verifiedLabs.length}</span></div>{verifiedLabs.length?verifiedLabs.slice(0,3).map(item=><button className="resolved-item" key={item.id} onClick={()=>onOpenLab?.(item.id)}><Check size={16}/><span><strong>{item.title}</strong><small>模拟环境 · 原请求复测通过</small></span></button>):<p className="rail-empty">暂无修复记录。演练完成后，这里会显示实际通过复测的结果。</p>}</section>
    </aside></div>
  </div>
}
