import { useCallback, useRef, useState } from 'react'
import { AlertCircle, ArrowRight, ArrowUpRight, Check, ChevronDown, Download, FileText, FlaskConical, Lightbulb, Search, Server, Wrench } from 'lucide-react'
import type { Experiment, Observation, Scenario } from '../types'
import { date, duration, probeName } from '../api'
import { Button, EvidenceDetails, Modal, Status } from './ui'
import './lab.css'

type Props = {
  experiments: Experiment[]
  scenarios: Scenario[]
  selectedId: string | null
  onSelect: (id: string) => void
  onAction: (path: string, body?: unknown) => Promise<void>
  busy: boolean
  createOpen: boolean
  onCloseCreate: () => void
  onOpenCreate: () => void
  onRealCheck?: () => void
}

const hypothesisLabels: Record<string, string> = {
  candidate: '待验证', supported: '证据支持', ruled_out: '已排除', not_primary: '非主要原因',
}

function requestResult(item?: Observation) {
  if (!item) return '尚未测量'
  if (item.outcome === 'success') return '访问成功'
  if (item.outcome === 'failure') return '访问失败'
  return '尚无明确结果'
}

function requestCode(item?: Observation) {
  if (!item) return '等待实际请求'
  return item.data.http_code ? `HTTP ${item.data.http_code}` : item.outcome === 'failure' ? '未收到有效响应' : '未得到 HTTP 状态码'
}

export default function Lab({ experiments, scenarios, selectedId, onSelect, onAction, busy, createOpen, onCloseCreate, onOpenCreate, onRealCheck }: Props) {
  const experiment = experiments.find(item => item.id === selectedId) || experiments[0]
  const [selectedScenario, setSelectedScenario] = useState('proxy_route')
  const [evidence, setEvidence] = useState<Observation | null>(null)
  const evidenceDisclosure = useRef<HTMLDetailsElement>(null)
  const closeEvidence = useCallback(() => setEvidence(null), [])
  const active = experiments.find(item => item.runnable)

  async function create() {
    onCloseCreate()
    await onAction('/api/labs', { scenario_id: selectedScenario })
  }

  function showEvidence(id: string) {
    const item = experiment.observations.find(value => value.evidence_id === id)
    if (item) setEvidence(item)
  }

  function openEvidence() {
    if (evidenceDisclosure.current) {
      evidenceDisclosure.current.open = true
      evidenceDisclosure.current.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
  }

  const phase = experiment?.phase
  const restored = phase === 'restored'
  const interrupted = phase === 'interrupted'
  const repairFailed = experiment?.verification?.success === false
  const confirmed = experiment?.diagnosis?.confidence === 'confirmed'
  const canRepair = phase === 'diagnosed' && confirmed && Boolean(experiment.diagnosis?.action_id) && !repairFailed
  const fault = experiment?.observations.find(item => item.probe_id === 'lab.fault_observed')
  const direct = experiment?.observations.find(item => item.probe_id === 'lab.investigate_origin')
  const before = experiment?.verification
    ? experiment.observations.find(item => item.evidence_id === experiment.verification!.before_evidence_id)
    : fault
  const after = experiment?.verification
    ? experiment.observations.find(item => item.evidence_id === experiment.verification!.after_evidence_id)
    : undefined

  let title = '模拟请求失败，原因还不确定。'
  let subtitle = '先检查同一服务的不同访问路径，找到应该修复的地方。'
  if (restored) {
    title = '模拟故障已修复。'
    subtitle = `${experiment.diagnosis?.action_label}，原来的代理请求已通过复测。`
  } else if (interrupted) {
    title = '演练已停止，恢复尚未验证。'
    subtitle = '本次服务已结束。已完成的步骤和测量仍可查看，可以重新开始演练。'
  } else if (repairFailed) {
    title = '已尝试修复，恢复尚未确认。'
    subtitle = '复测没有达到预期。先查看实际响应，当前不能宣称故障已经解决。'
  } else if (canRepair) {
    title = `已定位：${experiment.diagnosis!.title}。`
    subtitle = '原因已有证据支持。下一步修复实验服务，再请求原来的地址确认结果。'
  } else if (phase === 'diagnosed') {
    title = '证据不足，暂时无法选择修复。'
    subtitle = '现有测量尚不能确认原因，已保留调查结果。请查看证据或新建演练。'
  }

  const happened = fault
    ? `经代理${requestResult(fault)}，${requestCode(fault)}。${direct ? `直接访问服务返回 ${requestCode(direct)}。` : '直接访问同一服务的结果还未检查。'}`
    : '尚未完成故障请求测量，不能确定故障是否复现。'
  const found = experiment?.diagnosis
    ? experiment.diagnosis.reason
    : '还未定位原因。下一步对照访问路径，区分代理转发问题和上游服务问题。'
  const resolved = restored
    ? `${experiment.diagnosis?.action_label}；原请求从 ${before?.data.http_code} 变为 ${after?.data.http_code}，复测通过。`
    : repairFailed
      ? '已执行修复操作，但原请求复测未通过，尚未证实恢复。'
      : interrupted
        ? `已保留 ${experiment.steps.length} 个步骤；没有完成恢复验证。`
        : '尚未执行修复。只有修复后原请求复测通过，才会显示已解决。'

  return <div className="lab-workspace">
    {experiment ? <>
      <div className="lab-selection">
        <label htmlFor="lab-history">当前演练</label>
        <select id="lab-history" className="input" value={experiment.id} onChange={event => onSelect(event.target.value)}>
          {experiments.map(item => <option key={item.id} value={item.id}>{item.title} · {date(item.created_at)}</option>)}
        </select>
        <span className="lab-selection-scope">本机模拟环境</span>
      </div>

      <div className={`lab-verdict ${restored ? 'is-restored' : interrupted ? 'is-stopped' : 'is-unresolved'}`}>
        <div className="lab-verdict-symbol" aria-hidden="true">{restored ? <Check size={48}/> : interrupted ? <FlaskConical size={40}/> : <AlertCircle size={44}/>}</div>
        <div><h1>{title}</h1><p>{subtitle}</p></div>
      </div>

      <div className="lab-main-actions">
        {restored ? <Button variant="primary" disabled={busy} onClick={onOpenCreate}>换一种故障试试 <ArrowRight size={20}/></Button>
          : interrupted ? <Button variant="primary" disabled={busy} onClick={onOpenCreate}>重新开始演练 <ArrowRight size={20}/></Button>
          : phase === 'faulty' ? <Button variant="primary" loading={busy} disabled={!experiment.runnable} onClick={() => onAction(`/api/labs/${experiment.id}/investigate`)}><Search size={20}/>定位原因</Button>
          : canRepair ? <Button variant="primary" loading={busy} disabled={!experiment.runnable} onClick={() => onAction(`/api/labs/${experiment.id}/repair`)}><Wrench size={20}/>修复这个模拟故障并复测</Button>
          : <Button variant="primary" onClick={openEvidence}><FileText size={20}/>查看{repairFailed ? '复测结果' : '调查证据'}</Button>}
        <a href={`/api/labs/${experiment.id}/report`} download className="btn btn-secondary"><Download size={19}/>下载报告</a>
        {!restored && !interrupted && phase === 'diagnosed' && !canRepair && <Button disabled={busy} onClick={onOpenCreate}>新建演练</Button>}
      </div>

      <div className="lab-result-comparison" aria-label="修复前后请求结果">
        <button className={`lab-result-half ${before?.outcome === 'failure' ? 'is-failed' : ''}`} disabled={!before} onClick={() => before && setEvidence(before)}>
          <span>{experiment.verification ? '修复前' : '已观察到的症状'}</span>
          <strong>{requestResult(before)}</strong>
          <small>{requestCode(before)}</small>
        </button>
        <ArrowRight className="lab-result-arrow" size={30} aria-hidden="true"/>
        <button className={`lab-result-half ${after?.outcome === 'success' ? 'is-passed' : after?.outcome === 'failure' ? 'is-failed' : 'is-pending'}`} disabled={!after} onClick={() => after && setEvidence(after)}>
          <span>{after ? '修复后' : '修复结果'}</span>
          <strong>{after ? requestResult(after) : '尚未验证恢复'}</strong>
          <small>{after ? requestCode(after) : canRepair ? '下一步：修复并复测' : phase === 'faulty' ? '下一步：定位原因' : '查看现有证据'}</small>
        </button>
      </div>
      <p className="lab-verification-note">{restored && after ? `同一个地址，修复后重新请求并验证。复测时间 ${date(after.started_at)}。` : '修复结果来自重新发出的实际请求，不以操作执行完成代替恢复。'}</p>

      <div className="lab-path" aria-label="本次演练的请求链路"><div><strong>请求探针</strong><small>同一个请求，前后复测</small></div><ArrowRight/><div><strong>模拟代理</strong><small>{restored?'转发已恢复':fault?requestCode(fault):'等待观测'}</small></div><ArrowRight/><div><strong>上游服务</strong><small>{direct?`定位时 ${requestCode(direct)}`:'尚未独立检查'}</small></div></div>
      <div className="lab-story">
        <article><h2>观察到的症状</h2><p>{happened}</p></article>
        <article><h2>故障原因</h2><p>{found}</p></article>
        <article><h2>修复与验证</h2><p>{resolved}</p></article>
      </div>
      <div className="lab-boundary"><FlaskConical size={24}/><p>这是隔离演练，未修改你的真实网络。</p></div>


      <details className="lab-disclosure" key={`${experiment.id}-process`}>
        <summary><FileText size={21}/><strong>查看调查过程</strong><span>{experiment.steps.length} 个步骤</span><ChevronDown size={21}/></summary>
        <div className="lab-process-content">
          <ol className="lab-step-list">{experiment.steps.map((step, index) => <li key={`${step.id}-${index}`}>
            <span className="lab-step-number">{String(index + 1).padStart(2, '0')}</span>
            <div><h3>{step.title}</h3><p>{step.detail}</p><div className="lab-evidence-links">{step.evidence_ids.map((id, i) => <button key={id} className="text-button" onClick={() => showEvidence(id)}>证据 {i + 1}<ArrowUpRight size={16}/></button>)}</div></div>
          </li>)}</ol>
          <div className="lab-hypotheses"><h3>检验了哪些可能原因</h3>{experiment.hypotheses.map(item => <div key={item.id}><strong>{item.title}</strong><span>{hypothesisLabels[item.status] || item.status}</span><div className="lab-evidence-links">{item.evidence_ids.map((id, i) => <button className="text-button" key={id} onClick={() => showEvidence(id)}>依据 {i + 1}<ArrowUpRight size={16}/></button>)}</div></div>)}</div>
        </div>
      </details>
      <details className="lab-disclosure" ref={evidenceDisclosure} key={`${experiment.id}-evidence`}>
        <summary><FileText size={21}/><strong>查看原始证据</strong><span>{experiment.observations.length} 条记录</span><ChevronDown size={21}/></summary>
        <div className="table-scroll"><table><thead><tr><th>测量</th><th>请求路径</th><th>结果</th><th>用时</th><th>详情</th></tr></thead><tbody>
          {experiment.observations.map(item => <tr key={item.evidence_id}><td>{probeName(item.probe_id)}</td><td className="lab-request-url">{String(item.data.url || item.requested_path || '状态采集')}</td><td><Status value={item.outcome === 'unknown' ? item.status : item.outcome}>{item.data.http_code ? `HTTP ${item.data.http_code}` : '配置观测'}</Status></td><td className="nowrap">{duration(item.duration_ms)}</td><td><button className="text-button" onClick={() => setEvidence(item)}>查看证据<ArrowUpRight size={16}/></button></td></tr>)}
        </tbody></table></div>
      </details>
    </> : <>
      <div className="lab-empty-heading"><h1>练习解决一次网络故障。</h1><p>先让请求失败，再找出原因、修复服务，最后验证原来的请求是否恢复。</p></div>
      <div className="lab-boundary"><FlaskConical size={24}/><p>这是隔离演练，只影响本工具创建的本机服务。</p></div>
      <div className="lab-scenarios">{scenarios.map(item => <button key={item.id} disabled={busy} onClick={() => { setSelectedScenario(item.id); onOpenCreate() }}>
        <span className="lab-scenario-icon">{item.id === 'proxy_route' ? <Wrench size={30}/> : <Server size={30}/>}</span>
        <div><h2>{item.title}</h2><p>{item.description}</p><span>定位原因 → 修复 → 原请求复测</span></div><ArrowRight size={24}/>
      </button>)}</div>
      <p className="lab-empty-result">你将得到明确的故障原因、修复前后对照，以及可下载的完整证据。</p>
    </>}

    {onRealCheck && <div className="lab-real-network"><Lightbulb size={24}/><div><h2>还可以做什么</h2><p>真实网络：检查请求、采集状态、比较变化。</p></div><button className="text-button" onClick={onRealCheck}>去检查真实网络<ArrowRight size={19}/></button></div>}

    {createOpen && <Modal title="新建故障演练" onClose={onCloseCreate}>
      <p className="lab-modal-intro">两种故障都会让代理请求失败。选一种场景，练习用证据找到不同的原因。</p>
      <div className="lab-scenario-options">{scenarios.map(item => <label key={item.id} className={selectedScenario === item.id ? 'selected' : ''}>
        <input type="radio" name="scenario" value={item.id} checked={selectedScenario === item.id} onChange={() => setSelectedScenario(item.id)}/>
        <span><strong>{item.title}</strong><p>{item.description}</p><small>{item.symptom}</small></span>
      </label>)}</div>
      <p className="lab-modal-scope">只改变本机模拟服务，不改动正在使用的网络。</p>
      {active && <p className="form-note">新演练会停止当前未完成演练的服务；已有证据保留。</p>}
      <div className="modal-actions"><Button onClick={onCloseCreate}>取消</Button><Button variant="primary" loading={busy} onClick={create}>模拟故障<ArrowRight size={18}/></Button></div>
    </Modal>}
    {evidence && <Modal title={probeName(evidence.probe_id)} onClose={closeEvidence}><EvidenceDetails item={evidence}/></Modal>}
  </div>
}
