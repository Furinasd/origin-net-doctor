import { useCallback, useEffect, useState } from 'react'
import { Activity, ArrowRight, CheckCircle2, FlaskConical, Home, LayoutList, LoaderCircle, Network, Play, Plus, Settings2, X, AlertCircle, Radio, Square } from 'lucide-react'
import { api } from './api'
import type { Bootstrap, Comparison, Config, Detail, Job, Page } from './types'
import Overview from './components/Overview'
import Devices from './components/Devices'
import { History, SessionDetail, CompareView } from './components/Records'
import Lab from './components/Lab'
import Settings from './components/Settings'
import { Button, Modal } from './components/ui'

const nav=[{id:'overview',label:'网络概况',icon:Home},{id:'devices',label:'设备与连接',icon:Network},{id:'history',label:'诊断记录',icon:LayoutList},{id:'lab',label:'故障演练',icon:FlaskConical}] as const
const pages=['overview','devices','history','lab','settings']
const initialPage=()=>pages.includes(location.hash.slice(1))?location.hash.slice(1) as Page:'overview'
export default function App(){
 const [page,setPage]=useState<Page>(initialPage)
 const [data,setData]=useState<Bootstrap|null>(null)
 const [error,setError]=useState<string|null>(null)
 const [toast,setToast]=useState<string|null>(null)
 const [activeJob,setActiveJob]=useState<Job|null>(null)
 const [pending,setPending]=useState(false)
 const [session,setSession]=useState<Detail|null>(null)
 const [detailLoading,setDetailLoading]=useState(false)
 const [comparison,setComparison]=useState<Comparison|null>(null)
 const [selectedLab,setSelectedLab]=useState<string|null>(null)
 const [createOpen,setCreateOpen]=useState(false)
 const [recordOpen,setRecordOpen]=useState(false)
 const [recordDuration,setRecordDuration]=useState(300)
 const [recordInterval,setRecordInterval]=useState(15)
 const busy=Boolean(activeJob)||pending
 const load=useCallback(async()=>{const value=await api<Bootstrap>('/api/bootstrap');setData(value);return value},[])
 useEffect(()=>{load().then(value=>{const running=value.jobs.find(item=>['running','queued'].includes(item.status));if(running)setActiveJob(running)}).catch(error=>setError(error.message))},[load])
 useEffect(()=>{function changed(){setPage(initialPage())}window.addEventListener('hashchange',changed);return()=>window.removeEventListener('hashchange',changed)},[])
 useEffect(()=>{window.scrollTo({top:0})},[page])
 useEffect(()=>{if(!toast)return;const timeout=setTimeout(()=>setToast(null),5000);return()=>clearTimeout(timeout)},[toast])
 useEffect(()=>{
  if(!activeJob)return
  let disposed=false
  let savedRounds=-1
  let timer:ReturnType<typeof setTimeout>
  async function poll(){
   try{
    const job=await api<Job>(`/api/jobs/${activeJob!.id}`)
    if(disposed)return
    if(job.status==='complete'){
     setActiveJob(null)
     if(job.result?.experiment)setSelectedLab(job.result.experiment.id)
     await load()
     setToast(job.result?.recording_id?'连续留证已结束，所有已完成轮次均已保存。':job.result?.session_id?'检测结果已保存，可查看报告。':job.result?.experiment?.verification?.success?'复测通过：模拟请求已恢复。':'演练结果已更新。')
    }else if(job.status==='error'){setActiveJob(null);setError(job.error||'任务未完成，请查看当前记录。');await load()}
    else{setActiveJob(job);if(job.progress&&job.progress.session_ids.length!==savedRounds){savedRounds=job.progress.session_ids.length;await load()}timer=setTimeout(poll,600)}
   }catch(error){if(!disposed){setActiveJob(null);setError((error as Error).message)}}
  }
  timer=setTimeout(poll,300)
  return()=>{disposed=true;clearTimeout(timer)}
 },[activeJob?.id,load])
 function navigate(value:Page){location.hash=value;setPage(value)}
 async function action(path:string,body:unknown={}){
  setPending(true);setError(null)
  try{const job=await api<Job>(path,'POST',body);setActiveJob(job)}catch(error){setError((error as Error).message)}finally{setPending(false)}
 }
 async function openSession(id:string){setDetailLoading(true);try{setSession(await api<Detail>(`/api/sessions/${id}`))}catch(error){setError((error as Error).message)}finally{setDetailLoading(false)}}
 async function baseline(id:string){try{await api('/api/baseline','POST',{session_id:id});await load();setToast('已将这份快照设为比较基线。')}catch(error){setError((error as Error).message)}}
 async function compare(id:string){if(!data?.baseline_id)return;setDetailLoading(true);try{const value=await api<Comparison>(`/api/compare?before=${data.baseline_id}&after=${id}`);setSession(null);setComparison(value)}catch(error){setError((error as Error).message)}finally{setDetailLoading(false)}}
 async function saveConfig(config:Config){setPending(true);try{await api('/api/config','PUT',config);await load();setToast('连接配置已保存，下次诊断将使用新设置。')}finally{setPending(false)}}
 const closeSession=useCallback(()=>setSession(null),[])
 const closeCompare=useCallback(()=>setComparison(null),[])
 const closeCreate=useCallback(()=>setCreateOpen(false),[])
 const closeRecord=useCallback(()=>setRecordOpen(false),[])
 async function stopRecording(){if(!activeJob)return;try{setActiveJob(await api<Job>(`/api/jobs/${activeJob.id}/stop`,'POST',{}))}catch(error){setError((error as Error).message)}}
 const pageName=page==='settings'?'连接设置':nav.find(item=>item.id===page)?.label
 return <div className="app-shell">
  <aside className="sidebar">
   <button className="brand" onClick={()=>{location.hash='home'}} aria-label="返回连接首页" ><span className="brand-mark"><Activity size={21}/></span><span><strong>Origin</strong><small>返回连接首页</small></span></button>
   <nav aria-label="主导航">{nav.map(item=>{const Icon=item.icon;return <button key={item.id} aria-current={page===item.id?'page':undefined} className={page===item.id?'selected':''} onClick={()=>navigate(item.id)}><Icon size={21}/><span>{item.label}</span></button>})}</nav>
   <div className="sidebar-bottom"><button className={page==='settings'?'selected':''} aria-current={page==='settings'?'page':undefined} onClick={()=>navigate('settings')}><Settings2 size={21}/><span>连接设置</span></button><small>运行于本机 · 数据保留在本地</small></div>
  </aside>
  <div className="app-body">
   <header className="topbar"><strong><a className="home-link" href="#home">返回首页</a> {pageName}</strong><div className="top-actions">{page==='lab'?<Button disabled={busy} onClick={()=>setCreateOpen(true)}><Plus size={18}/>新建演练</Button>:page!=='overview'&&<Button variant="primary" loading={busy} disabled={!data} onClick={()=>action('/api/scans')}><Play size={18}/>{busy?'检测中':'检查真实网络'}</Button>}</div></header>
   <main>
    {data&&data.unreadable_sessions>0&&<div className="error-banner" role="status"><AlertCircle size={21}/><span>有 {data.unreadable_sessions} 条诊断记录无法读取，已保留原文件。其余记录可正常查看。</span></div>}
    {error&&<div className="error-banner" role="alert"><AlertCircle size={21}/><span>{error}</span><button className="icon-button" onClick={()=>setError(null)} aria-label="关闭错误提示"><X size={18}/></button></div>}
    {activeJob&&<div className="job-banner" role="status"><LoaderCircle size={21} className="spin"/><span>{activeJob.kind==='record'?'正在连续留证':activeJob.kind==='scan'?'正在检查真实网络':activeJob.kind==='lab.repair'?'正在修复模拟故障并复测':activeJob.kind==='lab.investigate'?'正在对照请求，定位模拟故障':'正在建立基线并模拟故障'}<small>{activeJob.progress?`已保存 ${activeJob.progress.session_ids.length} 轮 · ${activeJob.progress.failed_requests} 次请求未达预期 · 轮次间隔 ${activeJob.progress.interval_seconds} 秒`:'完成后显示实际测量结果。'}</small></span>{activeJob.kind==='record'&&<Button disabled={activeJob.progress?.stop_requested} onClick={stopRecording}><Square size={15}/>{activeJob.progress?.stop_requested?'本轮完成后停止':'停止留证'}</Button>}</div>}
    {!data?<div className="app-loading"><Activity size={36}/><h2>{error?'暂时无法连接本机服务':'正在读取检测记录'}</h2><p>加载本机配置与已有结果。</p>{error&&<Button onClick={()=>{setError(null);load().catch(error=>setError(error.message))}}>重新连接 <ArrowRight size={18}/></Button>}</div>:<>
     {page==='overview'&&<Overview data={data} onNavigate={navigate} onScan={()=>action('/api/scans')} onRecord={()=>setRecordOpen(true)} onOpen={openSession} onOpenLab={id=>{setSelectedLab(id);navigate('lab')}} busy={busy}/>}
     {page==='devices'&&<Devices data={data} onSettings={()=>navigate('settings')}/>}
     {page==='history'&&<History sessions={data.sessions} onOpen={openSession} baseline={data.baseline_id} onBaseline={baseline} onCompare={compare}/>}
     {page==='lab'&&<Lab experiments={data.labs} scenarios={data.scenarios} selectedId={selectedLab} onSelect={setSelectedLab} onAction={action} busy={busy} createOpen={createOpen} onCloseCreate={closeCreate} onOpenCreate={()=>setCreateOpen(true)} onRealCheck={()=>navigate('overview')}/>}
     {page==='settings'&&<Settings config={data.config} onSave={saveConfig} busy={busy}/>}
    </>}
   </main>
   <footer className="app-footer"><span>Origin Net Doctor{data&&` · ${data.capabilities.version}`}</span><span>真实网络只读检测 · 修复仅限模拟环境</span></footer>
  </div>
  {toast&&<div className="toast" role="status"><CheckCircle2 size={20}/><span>{toast}</span><button className="icon-button" onClick={()=>setToast(null)} aria-label="关闭通知"><X size={18}/></button></div>}
  {detailLoading&&<div className="loading-toast" role="status"><LoaderCircle className="spin" size={20}/>正在读取证据…</div>}
  {recordOpen&&<Modal title="连续留证" onClose={closeRecord}>
   <p className="form-note">适合捕捉间歇断流。按当前配置重复检测，每一轮都会保存独立报告；无需云端 Agent 在线。</p>
   <div className="form-grid record-form"><label className="field">留证时长<select className="input" value={recordDuration} onChange={event=>setRecordDuration(Number(event.target.value))}><option value={60}>1 分钟</option><option value={300}>5 分钟</option><option value={900}>15 分钟</option><option value={3600}>1 小时</option></select></label><label className="field">每轮结束后等待<select className="input" value={recordInterval} onChange={event=>setRecordInterval(Number(event.target.value))}><option value={5}>5 秒</option><option value={15}>15 秒</option><option value={30}>30 秒</option><option value={60}>60 秒</option></select></label></div>
   <p className="form-note">最多 120 轮。到时或停止后会完成当前检测再退出。关闭窗口后仍会继续留证，退出 App 会结束留证，已经保存的记录仍然保留。</p>
   <div className="modal-actions"><Button onClick={closeRecord}>取消</Button><Button variant="primary" disabled={busy} onClick={()=>{closeRecord();action('/api/recordings',{duration_seconds:recordDuration,interval_seconds:recordInterval})}}><Radio size={17}/>开始留证</Button></div>
  </Modal>}
  {session&&data&&<Modal title="检测报告" onClose={closeSession} wide><SessionDetail detail={session} baseline={data.baseline_id} onBaseline={baseline} onCompare={compare}/></Modal>}
  {comparison&&<Modal title="基线对比" onClose={closeCompare} wide><CompareView comparison={comparison}/></Modal>}
 </div>
}
