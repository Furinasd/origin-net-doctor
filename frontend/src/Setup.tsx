import { useState } from 'react'
import { Copy } from 'lucide-react'

export default function Setup({connected}:{connected:boolean}){
  const [primary,setPrimary]=useState('')
  const [secondary,setSecondary]=useState('')
  const [copy,setCopy]=useState<'ready'|'done'|'manual'>('ready')
  const nodes=[primary.trim(),secondary.trim()]
  const reserved=['GLOBAL','DIRECT','PASS','COMPATIBLE','REJECT','REJECT-DROP','ORIGIN AUTO']
  const invalid=nodes.some(n=>reserved.includes(n.toUpperCase())||n.includes('://'))
  const error=invalid?'请只填写节点名，不要使用地址、内置策略或组名。'
    :nodes[0]&&nodes[0]===nodes[1]?'请选择两条不同的线路。':''
  const item=JSON.stringify({name:'Origin Auto',type:'fallback',proxies:nodes,url:'https://www.gstatic.com/generate_204','expected-status':204,interval:30,timeout:5000,lazy:false})
  async function copyItem(){
    try{await navigator.clipboard.writeText(item);setCopy('done')}
    catch{setCopy('manual')}
  }
  return <>
    <p>{connected?'这台 Mac 已接入，无需重复设置。':'需要在这台 Mac 的 Clash Verge 中已有两条线路。'}下面只生成策略，不修改现有网络。</p>
    <div className="setup-fields">
      <label>首选线路<input autoComplete="off" spellCheck={false} maxLength={160} value={primary} placeholder="客户端中的节点名" onChange={e=>{setPrimary(e.target.value);setCopy('ready')}}/></label>
      <label>备用线路<input autoComplete="off" spellCheck={false} maxLength={160} value={secondary} placeholder="另一个节点名" onChange={e=>{setSecondary(e.target.value);setCopy('ready')}}/></label>
    </div>
    <p role="status">{error||'只填写名称。输入留在当前窗口，关闭此面板即清空。'}</p>
    <button className="origin-test" onClick={copyItem} disabled={!!error||!nodes.every(Boolean)}><Copy size={16}/>{copy==='done'?'已复制策略':'复制双线路策略'}</button>
    {copy==='manual'&&<label>剪贴板不可用，请手动复制<textarea readOnly value={item} onFocus={event=>event.target.select()}/></label>}
    <ol><li>在客户端保留原配置，创建一个本地副本。</li><li>把复制的对象追加到副本的 <b>proxy-groups</b> 列表。让目标流量使用 <b>Origin Auto</b> 组。</li><li>校验并启用副本，回到这里等待更新。要撤销，切回原配置。</li></ol>
    <p>两条线路若共用同一台服务器，服务器停机时可能一起失效。</p>
  </>
}
