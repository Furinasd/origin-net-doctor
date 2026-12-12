import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Check, Plus, Save, Trash2 } from 'lucide-react'
import type { Config, Target } from '../types'

interface Props {
  config: Config
  onSave: (config: Config) => Promise<void>
  busy: boolean
}

const targetLabels: Record<Target['kind'], string> = {
  macos: 'macOS 系统状态', mihomo: 'Mihomo 控制接口', vps: 'VPS · SSH 管理路径', http: 'HTTP / TLS 请求',
}
const platforms = ['macos', 'linux', 'windows', 'android', 'ios', 'unknown']
const platformLabels: Record<string, string> = {
  macos: 'macOS', linux: 'Linux', windows: 'Windows', android: 'Android', ios: 'iOS', unknown: '其他 / 未指定',
}

export default function Settings({ config, onSave, busy }: Props) {
  const [draft, setDraft] = useState<Config>(() => structuredClone(config))
  const [statusTexts, setStatusTexts] = useState(() => config.targets.map(target => (target.expected_status || [200, 204]).join(', ')))
  const [deviceId, setDeviceId] = useState('')
  const [devicePlatform, setDevicePlatform] = useState('unknown')
  const [targetKind, setTargetKind] = useState<Target['kind']>('http')
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    setDraft(structuredClone(config))
    setStatusTexts(config.targets.map(target => (target.expected_status || [200, 204]).join(', ')))
  }, [config])

  const update = (changes: Partial<Config>) => {
    setDraft(current => ({ ...current, ...changes }))
    setSaved(false)
  }
  const updateTarget = (index: number, changes: Partial<Target>) => {
    setDraft(current => ({ ...current, targets: current.targets.map((target, i) => i === index ? { ...target, ...changes } : target) }))
    setSaved(false)
  }
  const addDevice = () => {
    const id = deviceId.trim()
    if (!id) { setError('请先填写设备标识。'); return }
    if (draft.subjects.some(subject => subject.id === id)) { setError('设备标识已存在，请使用另一个标识。'); return }
    update({ subjects: [...draft.subjects, { id, platform: devicePlatform }] })
    setDeviceId('')
    setError('')
  }
  const removeDevice = (id: string) => {
    if (draft.targets.some(target => target.subject_id === id)) {
      setError('请先移除或重新分配这台设备的采集目标，再移除设备。')
      return
    }
    update({ subjects: draft.subjects.filter(subject => subject.id !== id) })
    setError('')
  }
  const addTarget = () => {
    const base = { kind: targetKind, subject_id: draft.collector_host_id }
    const target: Target = targetKind === 'http' ? { ...base, url: '', proxy: null, address_family: 'auto', expected_status: [200, 204] }
      : targetKind === 'mihomo' ? { ...base, controller: '', unix_socket: null, secret_env: null }
      : targetKind === 'vps' ? { ...base, ssh_host: '' } : base
    update({ targets: [...draft.targets, target] })
    setStatusTexts(current => [...current, '200, 204'])
  }
  const removeTarget = (index: number) => {
    update({ targets: draft.targets.filter((_, i) => i !== index) })
    setStatusTexts(current => current.filter((_, i) => i !== index))
  }
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setError('')
    if (!draft.targets.length) { setError('至少保留一个采集目标。'); return }
    const targets = draft.targets.map((target, index) => target.kind === 'http'
      ? { ...target, expected_status: statusTexts[index].split(',').map(value => Number(value.trim())) }
      : target)
    setSaving(true)
    try {
      await onSave({ ...draft, targets, success_criteria: draft.success_criteria.filter(value => value.trim()) })
      setSaved(true)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '设置未保存。请检查连接配置。')
    } finally {
      setSaving(false)
    }
  }

  return <form onSubmit={submit} className="settings-form">
    <div className="panel-heading">
      <div><h1>连接设置</h1><p className="muted">配置诊断对象与采集入口。设置只保存在本机。</p></div>
      <button className="btn btn-primary" type="submit" disabled={busy || saving}>{saved ? <Check size={17}/> : <Save size={17}/>} {saving ? '正在保存…' : saved ? '已保存' : '保存设置'}</button>
    </div>
    {error && <div className="error-banner" role="alert">{error}</div>}
    <fieldset disabled={busy || saving} style={{ border: 0, margin: 0, padding: 0, minWidth: 0 }}>
      <section className="panel settings-section">
        <div className="section-title"><h2>调查配置</h2><span className="muted">新诊断将使用以下设置</span></div>
        <div className="form-grid">
          <label className="field">案例标识<input className="input" required value={draft.case_id} onChange={event => update({ case_id: event.target.value })}/></label>
          <label className="field">单探针时限（秒）<input className="input" type="number" min="0.1" max="60" step="0.1" required value={draft.timeout_seconds} onChange={event => update({ timeout_seconds: Number(event.target.value) })}/></label>
          <label className="field field-wide">调查目标<input className="input" required value={draft.objective} onChange={event => update({ objective: event.target.value })}/></label>
          <label className="field field-wide">成功标准<textarea className="input" rows={3} value={draft.success_criteria.join('\n')} placeholder="每行填写一项，例如：原始请求恢复并留下复测证据" onChange={event => update({ success_criteria: event.target.value.split('\n') })}/></label>
          <label className="field">单探针输出上限（字节）<input className="input" type="number" min="1024" max="1048576" step="1" required value={draft.max_output_bytes} onChange={event => update({ max_output_bytes: Number(event.target.value) })}/></label>
          <div className="field"><span>采集主机</span><div className="input" aria-label="采集主机">{draft.collector_host_id}</div><span className="form-note">本机 HTTP 与系统采集结果归属此设备。</span></div>
        </div>
      </section>

      <section className="panel settings-section">
        <div className="section-title"><h2>设备</h2><span className="muted">{draft.subjects.length} 台已配置</span></div>
        {draft.subjects.map(subject => <div className="target-row" key={subject.id}>
          <div className="target-head"><strong>{subject.id}</strong>{subject.id === draft.collector_host_id && <span className="muted">采集主机</span>}</div>
          <div className="inline-actions">
            <label className="field">平台<select className="input" value={subject.platform} onChange={event => update({ subjects: draft.subjects.map(item => item.id === subject.id ? { ...item, platform: event.target.value } : item) })}>
              {!platforms.includes(subject.platform) && <option value={subject.platform}>{subject.platform}</option>}
              {platforms.map(platform => <option key={platform} value={platform}>{platformLabels[platform]}</option>)}
            </select></label>
            <button type="button" className="icon-button" aria-label={`移除设备 ${subject.id}`} title={subject.id === draft.collector_host_id ? '采集主机不能移除' : '移除设备'} disabled={subject.id === draft.collector_host_id} onClick={() => removeDevice(subject.id)}><Trash2 size={17}/></button>
          </div>
        </div>)}
        <div className="divider"/>
        <div className="inline-actions">
          <label className="field">新设备标识<input className="input" value={deviceId} onChange={event => setDeviceId(event.target.value)} placeholder="例如 office-phone"/></label>
          <label className="field">平台<select className="input" value={devicePlatform} onChange={event => setDevicePlatform(event.target.value)}>{platforms.map(platform => <option key={platform} value={platform}>{platformLabels[platform]}</option>)}</select></label>
          <button type="button" className="btn btn-secondary" onClick={addDevice}><Plus size={16}/>添加设备</button>
        </div>
        <p className="form-note">添加设备用于组织证据；是否能够自动采集取决于配置的适配器，不代表已支持该系统的原生采集。</p>
      </section>

      <section className="panel settings-section">
        <div className="section-title"><h2>采集目标</h2><span className="muted">{draft.targets.length} 个固定操作</span></div>
        {draft.targets.map((target, index) => <div className="target-row" key={`${index}-${target.kind}`}>
          <div className="target-head"><strong>{targetLabels[target.kind]}</strong><button type="button" className="icon-button" aria-label={`移除采集目标 ${index + 1}`} onClick={() => removeTarget(index)}><Trash2 size={17}/></button></div>
          <div className="form-grid">
            <label className="field">所属设备<select className="input" value={target.subject_id} disabled={target.kind === 'http' || target.kind === 'macos'} onChange={event => updateTarget(index, { subject_id: event.target.value })}>{draft.subjects.map(subject => <option key={subject.id} value={subject.id}>{subject.id}</option>)}</select></label>
            {target.kind === 'macos' && <p className="form-note">读取采集主机上的代理、DNS、路由、接口及系统版本。采集主机需要运行 macOS。</p>}
            {target.kind === 'vps' && <label className="field">现有 SSH alias<input className="input" required value={target.ssh_host || ''} placeholder="例如 private-server" onChange={event => updateTarget(index, { ssh_host: event.target.value })}/></label>}
            {target.kind === 'mihomo' && <>
              <label className="field">接口类型<select className="input" value={target.unix_socket !== null && target.unix_socket !== undefined ? 'unix' : 'http'} onChange={event => updateTarget(index, event.target.value === 'unix' ? { unix_socket: '', controller: null } : { controller: '', unix_socket: null })}><option value="http">HTTP(S) controller</option><option value="unix">Unix socket</option></select></label>
              {target.unix_socket !== null && target.unix_socket !== undefined ? <label className="field field-wide">现有 socket 路径<input className="input" required value={target.unix_socket} placeholder="/existing/controller.sock" onChange={event => updateTarget(index, { unix_socket: event.target.value })}/></label> : <label className="field field-wide">Controller 地址<input className="input" type="url" required value={target.controller || ''} placeholder="http://127.0.0.1:9090" onChange={event => updateTarget(index, { controller: event.target.value })}/></label>}
              <label className="field field-wide">凭据环境变量名（可选）<input className="input" value={target.secret_env || ''} placeholder="OND_MIHOMO_SECRET" autoComplete="off" onChange={event => updateTarget(index, { secret_env: event.target.value || null })}/><span className="form-note">这里只填写变量名，密钥由启动工作台的环境读取，不在界面中填写。</span></label>
            </>}
            {target.kind === 'http' && <>
              <label className="field">地址族<select className="input" value={target.address_family || 'auto'} onChange={event => updateTarget(index, { address_family: event.target.value })}><option value="auto">自动</option><option value="ipv4">IPv4</option><option value="ipv6">IPv6</option></select></label>
              <label className="field field-wide">请求 URL<input className="input" type="url" required value={target.url || ''} placeholder="https://example.com/" onChange={event => updateTarget(index, { url: event.target.value })}/><span className="form-note">使用不含认证信息、查询参数或片段的 HTTP(S) 地址。</span></label>
              <label className="field">显式代理（可选）<input className="input" type="url" value={target.proxy || ''} placeholder="留空表示未使用显式代理" onChange={event => updateTarget(index, { proxy: event.target.value || null })}/></label>
              <label className="field">预期 HTTP 状态码<input className="input" required pattern="[1-5][0-9]{2}(\s*,\s*[1-5][0-9]{2})*" title="输入 100–599 状态码，多个值用英文逗号分隔" value={statusTexts[index]} onChange={event => { setStatusTexts(current => current.map((value, i) => i === index ? event.target.value : value)); setSaved(false) }}/></label>
            </>}
          </div>
        </div>)}
        <div className="divider"/>
        <div className="inline-actions"><label className="field">新增采集类型<select className="input" value={targetKind} onChange={event => setTargetKind(event.target.value as Target['kind'])}>{Object.entries(targetLabels).map(([kind, label]) => <option key={kind} value={kind}>{label}</option>)}</select></label><button type="button" className="btn btn-secondary" onClick={addTarget}><Plus size={16}/>添加采集目标</button></div>
      </section>
    </fieldset>
  </form>
}
