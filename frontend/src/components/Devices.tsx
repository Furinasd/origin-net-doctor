import { Box, Globe2, Monitor, Server, Smartphone, ArrowRight, Settings2 } from 'lucide-react'
import type { Bootstrap, Target } from '../types'
import { platformName } from '../api'
import { Button } from './ui'
import { ConnectionMap } from './Overview'
const kindName=(kind:string)=>(({macos:'系统网络状态',mihomo:'Mihomo 控制接口',vps:'SSH 远端采集',http:'HTTP / TLS 探针'} as Record<string,string>)[kind]||kind)
const targetValue=(target:Target)=>target.kind==='macos'?'接口 · DNS · 代理 · 默认路由':target.kind==='mihomo'?(target.unix_socket?'Unix socket · 已指定本地入口':target.controller||'尚未指定控制入口'):target.kind==='vps'?(target.ssh_host||'尚未指定 SSH 别名'):(target.url||'尚未指定目标')
export default function Devices({data,onSettings}:{data:Bootstrap;onSettings:()=>void}) {
 return <><div className="page-heading heading-with-action"><div><h1>检查哪些设备和连接？</h1><p>每台设备的采集方式与可检查范围。</p></div><Button onClick={onSettings}><Settings2 size={16}/>配置连接</Button></div><section className="panel" style={{marginBottom:24}}><ConnectionMap config={data.config}/></section><section className="panel device-list">{data.config.subjects.map(subject=>{
 const targets=data.config.targets.filter(t=>t.subject_id===subject.id);const local=subject.id===data.config.collector_host_id;const Icon=local?Monitor:['android','ios'].includes(subject.platform)?Smartphone:Server
 return <article key={subject.id} className="device-section"><header><span className="node-icon"><Icon size={25}/></span><div><h2>{subject.id}</h2><p>{platformName(subject.platform)} · {local?'当前采集主机':'独立诊断对象'}</p></div><span className="device-capability">{targets.length} 项已配置能力</span></header><div className="device-targets">{targets.map((target,i)=>{const TargetIcon=target.kind==='mihomo'?Box:target.kind==='http'?Globe2:target.kind==='vps'?Server:Monitor;return <div className="device-target" key={i}><TargetIcon size={19}/><div><strong>{kindName(target.kind)}</strong><small>{targetValue(target)}</small></div><span>{target.kind==='http'?'主动请求':'只读观测'}</span></div>})}{!targets.length&&<p className="form-note">当前设备还没有配置采集能力。平台登记不代表已具备原生采集器。</p>}</div></article>})}</section><div className="plain-callout"><Monitor size={20}/><div><strong>采集发生在哪台设备，结果就属于哪台设备。</strong><p>本机 HTTP 请求不会被归属到远端设备。其他平台可接入受支持的 Mihomo 或 SSH 接口；原生采集能力按实际实现扩展。</p></div><button className="text-button" onClick={onSettings}>管理对象 <ArrowRight size={16}/></button></div></>
}
