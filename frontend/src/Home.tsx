import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowDownRight, ArrowUpRight, Check, ChevronDown, ChevronRight, CircleAlert, Clock3, Ellipsis, History, Info, LoaderCircle, RefreshCw, SlidersHorizontal, Waypoints, X } from 'lucide-react'
import { Modal } from './components/ui'
import { api } from './api'
import Setup from './Setup'

type Route = 'primary' | 'secondary'
type Line = { alive:boolean|null; ms:number|null; time:number|null }
type Status = 'healthy'|'degraded'|'manual'|'offline'|'unavailable'|'unknown'|'stale'
type State = {
  status:Status; updated_at:number|null; selected:Route|null; source:'observer'|'mihomo'|'none'
  routes:Partial<Record<Route,Line>>; observer_active:boolean
  changes:{time:number;to:Route}[]
}
type Result = {time:number; checks:{name:string;ms:number;outcome:'success'|'failure'|'unknown'}[]}
const names = {primary:'首选线路',secondary:'备用线路'}
const clock = (stamp:number) => new Date(stamp*1000).toLocaleTimeString('zh-CN',{hour12:false,hour:'2-digit',minute:'2-digit',second:'2-digit'})
const titles = {healthy:'连接正常',degraded:'一条线路可用',manual:'已固定线路',offline:'两条线路均未通过',unavailable:'尚未接入双线路',unknown:'暂时无法确认',stale:'状态已过期'}
function explanation(state:State){
  const line=state.selected && names[state.selected]
  switch(state.status){
    case 'healthy': return state.selected==='primary'?'正在使用首选线路，备用线路已就绪。':'正在使用备用线路，首选线路也已可用。'
    case 'degraded': return `${line}可用，另一条线路还需确认。`
    case 'manual': return line?`当前选择了${line}，未使用自动切换。`:'当前选择不在双线路组内，请查看网络客户端。'
    case 'offline': return '两条线路的最近检查都失败了。可以再测一次网站访问。'
    case 'unavailable': return '可以先检查网站访问，或接入已有的两条线路。'
    case 'unknown': return '没有可靠的线路结果，请确认网络客户端在运行。'
    case 'stale': return '最近两分钟没有新结果，请检查网络客户端。'
  }
}

function Mark(){
  return <svg viewBox="0 0 32 32" width="29" height="29" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="3.6" strokeLinecap="round">
    <path d="M5 21A12 12 0 0 1 24 7L10 25A12 12 0 0 0 27 11"/>
    <path d="M9 18 15 10M17 22 23 14" strokeWidth="2.3"/>
  </svg>
}

// Each bundle joins the same endpoints along a different route.
function Routes({state}:{state?:State}){
  const current=state&&['healthy','degraded','manual'].includes(state.status)?state.selected:null
  return <svg className="origin-art" viewBox="0 0 450 280" fill="none" aria-hidden="true">
    <defs>
      <linearGradient id="ink-flow" x1="0%" y1="90%" x2="100%" y2="10%">
        <stop stopColor="var(--wave-a)"/><stop offset=".53" stopColor="var(--wave-b)"/><stop offset="1" stopColor="var(--wave-c)"/>
      </linearGradient>
    </defs>
    {(['secondary','primary'] as const).map((key)=>{
      const active=current===key&&state?.routes[key]?.alive
      const flip=key==='secondary'
      return <g key={key} transform={flip?'translate(0 280) scale(1 -1)':undefined} stroke={active?'url(#ink-flow)':'var(--wave-off)'} opacity={active?1:.72}>
        {Array.from({length:26},(_,i)=>{
          const t=i/25
          return <path key={i} strokeWidth={active?1.15:.88} opacity={.38+t*.5}
            d={`M32 140 C ${101-55*t} ${-21+155*t}, ${133+45*t} ${-13+136*t}, 225 140 S ${377-27*t} ${285-141*t}, 418 140`}/>
        })}
        {active&&<path className="origin-flow" stroke="var(--wave-a)" strokeWidth="3.6" strokeLinecap="round" d="M32 140 C 80 39, 151 40,225 140 S 366 229,418 140"/>}
      </g>
    })}
    {[32,418].map(x=><g key={x} transform={`translate(${x} 140)`}>
      <circle r="15" fill="var(--top)" stroke="var(--wave-off)"/>
      <circle r="6.5" fill={current&&state?.routes[current]?.alive?'var(--wave-b)':'var(--wave-off)'}/>
    </g>)}
  </svg>
}

function LineRow({route,state}:{route:Route;state:State}){
  const [open,setOpen]=useState(false)
  const line=state.routes[route]
  const using=state.selected===route&&line?.alive
  const label=line?.alive==null?'等待检测':!line.alive?'未通过':using?'使用中':'可用'
  return <li>
    <button className="line-row" onClick={()=>setOpen(!open)} aria-expanded={open}>
      <span className={`route-dot ${line?.alive?'ok':line?.alive===false?'bad':''}`}/>
      <strong>{names[route]}</strong>
      <span className={using?'route-now':''}>{label}</span>
      <span className="route-ms">{line?.ms!=null?`${line.ms} ms`:'—'}</span>
      <ChevronDown size={16} className={open?'opened':''}/>
    </button>
    {open&&<p className="route-detail">{line?.time?`上次检测 ${clock(line.time)}。`:'尚无检测时间。'}{line?.alive?'耗时来自客户端的线路检查，实际应用可能不同。':line?.alive===false?'最近的线路检查未通过，站点本身也可能暂时不可达。':'还没有足够新的检测结果。'}</p>}
  </li>
}

export default function Home(){
  const [state,setState]=useState<State>()
  const [result,setResult]=useState<Result>()
  const [busy,setBusy]=useState(false)
  const [readError,setReadError]=useState(false)
  const [checkError,setCheckError]=useState(false)
  const [menu,setMenu]=useState(false)
  const [panel,setPanel]=useState<'about'|'history'|'setup'|null>(null)
  const menuBox=useRef<HTMLDivElement>(null)
  const close=useCallback(()=>setPanel(null),[])
  const refresh=useCallback(async()=>{
    try{setState(await api<State>('/api/connection'));setReadError(false)}
    catch{setReadError(true);setState(undefined)}
  },[])
  useEffect(()=>{
    refresh()
    const timer=setInterval(refresh,15000)
    const onFocus=()=>{if(!document.hidden)refresh()}
    document.addEventListener('visibilitychange',onFocus)
    return ()=>{clearInterval(timer);document.removeEventListener('visibilitychange',onFocus)}
  },[refresh])
  useEffect(()=>{
    if(!menu)return
    const outside=(e:Event)=>{if(!menuBox.current?.contains(e.target as Node))setMenu(false)}
    const escape=(e:KeyboardEvent)=>{if(e.key==='Escape'){setMenu(false);menuBox.current?.querySelector('button')?.focus()}}
    document.addEventListener('pointerdown',outside)
    document.addEventListener('focusin',outside)
    document.addEventListener('keydown',escape)
    return ()=>{document.removeEventListener('pointerdown',outside);document.removeEventListener('focusin',outside);document.removeEventListener('keydown',escape)}
  },[menu])
  async function check(){
    setBusy(true);setResult(undefined);setCheckError(false)
    try{setResult(await api<Result>('/api/connection/check','POST',{}))}
    catch{setCheckError(true)}
    finally{await refresh();setBusy(false)}
  }
  const switches=state?.changes??[]
  const routeData=state?.routes.primary
  const passed=result?.checks.filter(c=>c.outcome==='success').length
  function open(which:typeof panel){setPanel(which);setMenu(false)}
  return <div className="origin" data-state={state?.status}>
    <div className="origin-sky">
      <header className="origin-head origin-wrap">
        <div className="origin-logo"><Mark/>Origin</div>
        <div className="origin-actions">
          <button onClick={()=>open('history')}><History size={17}/>切换记录</button>
          <div ref={menuBox}>
            <button className="origin-more" aria-label="更多选项" aria-expanded={menu} onClick={()=>setMenu(!menu)}><Ellipsis size={22}/></button>
            {menu&&<nav className="origin-pop">
              <button onClick={()=>open('about')}><Info size={16}/>连接与提醒</button>
              <button onClick={()=>open('setup')}><Waypoints size={16}/>接入双线路</button>
              <a href="#overview"><SlidersHorizontal size={16}/>高级诊断</a>
            </nav>}
          </div>
        </div>
      </header>
      <main className="origin-hero origin-wrap">
        <div className="origin-message">
          <div aria-live="polite">
            <h1>{state?titles[state.status]:readError?'状态读取失败':'正在读取状态'}</h1>
            <p>{state?explanation(state):readError?'无法连接本机服务，请重新打开应用。':'正在查看本机线路。'}</p>
          </div>
          <button className="origin-test" disabled={busy} onClick={check} title="通过本机向 Google 和 Cloudflare 各发一次 HTTPS 请求">
            {busy?<LoaderCircle size={17} className="spin"/>:<RefreshCw size={16}/>} {busy?'检查中…':'检查连接'}
          </button>
        </div>
        <Routes state={state}/>
      </main>
    </div>
    <section className="origin-lower origin-wrap" aria-label="连接详情">
      {(result||checkError)&&<div className="check-result" role="status">
        {passed===2?<Check size={19}/>:<CircleAlert size={19}/>}
        <div><strong>{result?`${clock(result.time)} · ${passed===2?'两个网站均可访问':passed===1?'一个网站通过检查':'两个网站均未通过检查'}`:'检查未完成，请确认本机服务正在运行。'}</strong>
          {result&&<p>{result.checks.map(c=>`${c.name} ${c.outcome==='success'?c.ms+' ms':c.outcome==='failure'?'未通过':'未完成'}`).join('　·　')}</p>}
        </div>
        <button aria-label="关闭检查结果" onClick={()=>{setResult(undefined);setCheckError(false)}}><X size={17}/></button>
      </div>}
      <div className="origin-caption"><h2>我的线路</h2>
        <button onClick={()=>open('about')}>{state?.status==='manual'?'已固定':state?.status==='offline'?'检查未通过':state?.selected&&routeData&&['healthy','degraded'].includes(state.status)?'自动切换':'连接说明'}<Info size={15}/></button>
      </div>
      {routeData&&state?<ul className="origin-lines">
        <LineRow route="primary" state={state}/><LineRow route="secondary" state={state}/>
      </ul>:<div className="origin-setup">
        <p>{readError?'无法获取详情。':state?'在本机网络客户端设置首选和备用线路后，这里会显示各自的状态。':'正在读取线路…'}</p>
        {state&&<button onClick={()=>open('setup')}>查看接入方法<ChevronRight size={17}/></button>}
      </div>}
      <footer className="origin-foot">
        <span><Clock3 size={14}/>{state?.updated_at?`${state.status==='stale'?'上次检测':'更新于'} ${clock(state.updated_at)}`:'暂无更新时间'}</span>
        <button onClick={()=>open('history')}>{switches.length?`${clock(switches[0].time)} 切至${names[switches[0].to]}`:'本次运行尚无切换'}<ChevronRight size={14}/></button>
      </footer>
    </section>
    {panel&&<Modal title={({about:'连接与提醒',history:'切换记录',setup:'接入双线路'})[panel]} onClose={close}>
      <div className="origin-info">
        {panel==='about'&&<>
          <h3>自动切换</h3>
          <p>网络客户端优先尝试首选线路，检查失败时改用可用的备用线路。首选恢复后，新连接会优先回到首选线路。已开始的通话或下载可能需要重连。</p>
          <h3>切换提醒</h3>
          <p>{(state?.observer_active||state?.source==='observer')?'本机已有网络助手管理提醒。Origin 会保持安静，避免重复通知。':'在 Mac 菜单栏点开 Origin 图标，可选择接收切换提醒。关掉窗口后仍会观察，退出 App 后停止。'}</p>
          <h3>检查范围</h3>
          <p>每 15 秒读取本机线路组。状态仅反映组内检测，应用可能使用其他线路。点击「检查连接」时，本机会访问 Google 和 Cloudflare，结果只代表这次访问。节点名称和地址不会显示在这里。</p>
        </>}
        {panel==='setup'&&<Setup connected={!!routeData}/>}
        {panel==='history'&&<>
          {switches.length?<ul>{switches.map(change=><li key={change.time}>
            {change.to==='primary'?<ArrowUpRight size={18}/>:<ArrowDownRight size={18}/>}切至{names[change.to]}<time>{new Date(change.time*1000).toLocaleString('zh-CN',{hour12:false})}</time>
          </li>)}</ul>:<h3>暂时没有切换记录</h3>}
          <p>只记录本次运行期间观察到的自动切换，最多保留最近 30 次。退出后清空。</p>
        </>}
      </div>
    </Modal>}
  </div>
}
