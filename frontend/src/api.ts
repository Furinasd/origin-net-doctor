export async function api<T>(path:string, method='GET', body?:unknown):Promise<T> {
  const response=await fetch(path,{method,headers:method==='GET'?{}:{'Content-Type':'application/json','X-OND-Request':'local-ui'},body:body===undefined?undefined:JSON.stringify(body)})
  const data=await response.json()
  if(!response.ok) throw new Error(data.error || `请求失败 (${response.status})`)
  return data as T
}
export const date=(value:string)=>new Intl.DateTimeFormat('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}).format(new Date(value))
export const duration=(value:number)=>value<1000?`${Math.round(value)} ms`:`${(value/1000).toFixed(1)} 秒`
export const labels:Record<string,string>={complete:'采集完成',partial:'部分采集',running:'采集中',queued:'等待执行',completed:'已采集',timeout:'超时',denied:'权限不足',unsupported:'能力未配置',error:'采集失败',cancelled:'已取消',interrupted:'已中断',success:'符合预期',failure:'请求失败',unknown:'未作判定',faulty:'故障已复现',diagnosed:'调查已完成',restored:'已恢复并验证'}
export const platformName=(name:string)=>(({macos:'macOS',Darwin:'macOS',darwin:'macOS',linux:'Linux',Linux:'Linux',windows:'Windows',android:'Android',ios:'iOS',unknown:'未指定平台'} as Record<string,string>)[name]||name)
export const probeName=(name:string)=>(({'macos.proxy':'系统代理','macos.dns':'DNS 解析配置','macos.route_ipv4':'IPv4 默认路由','macos.route_ipv6':'IPv6 默认路由','macos.interfaces':'网络接口','macos.platform':'系统版本','mihomo.version':'Mihomo 版本','mihomo.configs':'代理运行配置','mihomo.controller':'代理控制接口','vps.platform':'服务器平台','vps.xray_version':'Xray 版本','vps.xray_service':'Xray 服务','vps.xui_service':'x-ui 服务','vps.xray_process':'Xray 进程','vps.tcp_listeners':'监听端口','vps.resources':'服务器资源','http.request':'HTTP / TLS 请求','lab.baseline':'正常基线','lab.fault_observed':'故障请求','lab.investigate_proxy':'复测代理路径','lab.investigate_origin':'对照直连路径','lab.proxy_health':'代理健康检查','lab.origin_health':'上游健康检查','lab.proxy_route_config':'转发目标配置','lab.verification':'恢复后复测'} as Record<string,string>)[name]||name)
