import { useState } from 'react'
import script from '../../plugin/origin-auto.js?raw'
import { Copy } from 'lucide-react'

export default function Setup({connected}:{connected:boolean}){
  const [primary,setPrimary]=useState('')
  const [secondary,setSecondary]=useState('')
  const [selector,setSelector]=useState('')
  const [copy,setCopy]=useState<'ready'|'done'|'manual'>('ready')
  const nodes=[primary.trim(),secondary.trim()]
  const reserved=['GLOBAL','DIRECT','PASS','COMPATIBLE','REJECT','REJECT-DROP','ORIGIN AUTO','ORIGIN CHECK']
  const invalid=[...nodes,selector.trim()].some(n=>reserved.includes(n.toUpperCase())||n.includes('://'))
  const error=invalid?'请只填写节点名，不要使用地址、内置策略或组名。'
    :nodes[0]&&nodes[0]===nodes[1]?'请选择两条不同的线路。':''
  const options={primary:nodes[0],secondary:nodes[1],selector:selector.trim()}
  const item=script.replace(/const originOptions = [^;]+;/,()=>`const originOptions = ${JSON.stringify(options,null,2)};`)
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
    <label>要接入的选择组<input autoComplete="off" spellCheck={false} maxLength={160} value={selector} placeholder="客户端中可手动选择节点的组名" onChange={e=>{setSelector(e.target.value);setCopy('ready')}}/></label>
    <p role="status">{error||'只填写名称。输入留在当前窗口，关闭此面板即清空。'}</p>
    <button className="origin-test" onClick={copyItem} disabled={!!error||!nodes.every(Boolean)||!selector.trim()}><Copy size={16}/>{copy==='done'?'已复制脚本':'复制扩展脚本'}</button>
    {copy==='manual'&&<label>剪贴板不可用，请手动复制<textarea readOnly value={item} onFocus={event=>event.target.select()}/></label>}
    <ol><li>在客户端保留原配置，创建一个本地副本。</li><li>在副本的「扩展脚本」中粘贴脚本。请勿覆盖已有自定义脚本。</li><li>启用副本，在选择组中选中 <b>Origin Auto</b>。要撤销，切回原配置。</li></ol>
    <p>两条线路若共用同一台服务器，服务器停机时可能一起失效。</p>
  </>
}
