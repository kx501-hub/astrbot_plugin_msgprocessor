import { useEffect, useRef, useState } from "react"
import {
  Check, ChevronDown, CircleDashed, FlaskConical, Play, RotateCcw, Settings2,
  TriangleAlert, X,
} from "lucide-react"
import { errorMessage, processMessage, standalone } from "../api"
import { actionName, mergeLabel } from "../catalog"
import { chats, components, sources, titleOf } from "../types"
import type { Preview, Rule, RulesDocument, Target } from "../types"
import { Field, IconButton, Select } from "./Controls"

type Scope = "all" | "current"
type Context = Record<string, string>
interface Props {
  doc: RulesDocument
  selected?: Rule
  target: Target
  close: () => void
  select: (id: string) => void
  open: boolean
}

function TextResult({ title, text }: { title: string; text: string }) {
  return <div className="result-text"><strong>{title}</strong><pre>{text || "（空）"}</pre></div>
}

function Results({ result, rules, select }: {
  result: Preview; rules: Rule[]; select: (id: string) => void
}) {
  const request = result.request
  const matched = new Set(result.effects.filter(e => e.kind === "match").map(e => e.rule_id))
  const external = result.effects.some(e => e.kind === "external")
  return <div className="results" aria-live="polite">
    <div className="results-head">
      <h3>运行结果</h3><span className={`state-badge ${result.dropped ? "blocked" : ""}`}>
        {result.dropped ? "已拦截" : result.unchanged ? "无变化" : request ? "已改写" : `${result.segments.length} 段消息`}
      </span>
    </div>
    {external && <div className="notice"><TriangleAlert />已跳过外部调用，后续动作按原文继续。</div>}
    {request ? <>
      <TextResult title="用户消息" text={request.prompt} />
      <TextResult title="系统提示词" text={request.system_prompt} />
      {request.parts.map((part, i) => <TextResult key={i} text={part.text}
        title={`附加内容 ${i + 1}${part.ephemeral ? " · 仅本轮" : ""}`} />)}
    </> : result.dropped ? <p className="hint">当前文本不会发送。</p>
      : result.segments.map(({ text, type, merge }, i) => {
        const label = result.segments.length > 1 ? `第 ${i + 1} 段` : "发送内容"
        const timing = merge?.finish ? "结束合并，立即发送" : `最多等待 ${merge?.seconds} 秒`
        return <TextResult key={i} text={type === "components" ? "保留原消息组件" : text}
          title={merge ? `${label} · ${mergeLabel(merge.mode, merge.blank_lines)} · ${timing}` : label} />
      })}
    <div className="results-head trace-title"><h3>执行过程</h3><small>命中 {matched.size} 条规则</small></div>
    {!result.effects.length && <p className="hint">当前范围内没有可运行的规则。</p>}
    <ol className="trace">
      {result.effects.map((effect, index) => {
        const rule = rules.find(r => r.id === effect.rule_id)
        const stepIndex = rule?.pipeline.findIndex(s => s.label === effect.step) ?? -1
        const step = rule?.pipeline[stepIndex]
        const primary = !effect.step
        const hit = ["apply", "match", "jump"].includes(effect.kind)
        return <li className={`${primary ? "trace-rule" : ""} ${effect.kind}`} key={index}>
          {hit ? <Check size={14} /> : <CircleDashed size={13} />}
          <div>
            {primary && rule && <button type="button" className="trace-link" onClick={() => select(rule.id)}>{titleOf(rule)}</button>}
            <p>{step && <b>{stepIndex + 1}. {actionName(step.id)} · </b>}{effect.detail}</p>
          </div>
        </li>
      })}
    </ol>
  </div>
}

function ExampleContext({ ctx, update, incoming, setIncoming, target, now, setNow, hasText }: {
  ctx: Context; update: (name: string, value: string) => void; incoming: string; setIncoming: (v: string) => void
  target: Target; now: string; setNow: (v: string) => void; hasText: boolean
}) {
  const inputs = {
    user_id: "用户 ID", user_nickname: "用户昵称", group_id: "群 ID", session_id: "会话 ID", platform: "平台",
    platform_id: "平台实例", self_id: "机器人 ID", umo: "会话标识", conversation_id: "对话 ID", timezone: "时区",
  }
  return <details className="context-box">
    <summary><Settings2 size={15} />模拟会话 <ChevronDown size={14} className="chevron" /></summary>
    <div className="form-grid">
      <Field label="会话类型">
        <Select label="会话类型" options={chats} value={ctx.chat} onChange={v => update("chat", v)} />
      </Field>
      {target === "outbound" && <Field label="消息来源">
        <Select label="消息来源" options={sources} value={ctx.source} onChange={v => update("source", v)} />
      </Field>}
      {Object.entries(inputs).map(([id, label]) => {
        if ((id === "group_id" && ctx.chat !== "group") || (id === "conversation_id" && target === "outbound")) return null
        return <Field key={id} label={label}><input value={ctx[id] ?? ""} onChange={e => update(id, e.target.value)}
          placeholder={id === "timezone" ? "跟随 AstrBot" : "可选"} /></Field>
      })}
      <div className="field full">
        <span>{target === "llm_request" ? "收到的" : "待发送的"}消息组件</span>
        <div className="choice-list">
          {Object.entries(components).map(([id, name]) => {
            const list = (ctx.components ?? "").split(",").filter(Boolean)
            return <button type="button" className="chip" key={id} aria-pressed={target === "outbound" && id === "Plain" ? hasText : list.includes(id)}
              disabled={target === "outbound" && id === "Plain"} onClick={() => update("components", (list.includes(id) ? list.filter(item => item !== id) : [...list, id]).join(","))}>
              {name}
            </button>
          })}
        </div>
      </div>
      <Field label="收到的消息" full>
        <textarea rows={2} value={incoming} onChange={e => setIncoming(e.target.value)}
          placeholder={target === "llm_request" ? "默认与用户消息一致" : "触发回复的原消息"} />
      </Field>
      <Field label="模拟日期和时间" full hint="留空使用当前时间。所填时间使用上方时区。">
        <input type="datetime-local" value={now} onChange={e => setNow(e.target.value)} />
      </Field>
    </div>
  </details>
}

export default function TestBench({ doc, selected, target, close, select, open }: Props) {
  const [scope, setScope] = useState<Scope>("current")
  const [contexts, setContexts] = useState<Context>({ source: "llm", chat: "private", components: "Plain" })
  const [messages, setMessages] = useState<Record<Target, string>>({ outbound: "", llm_request: "" })
  const [system, setSystem] = useState("")
  const [incoming, setIncoming] = useState("")
  const [now, setNow] = useState("")
  const [counter, setCounter] = useState<Record<string, string>>({})
  const [result, setResult] = useState<Preview>()
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  const serial = useRef(0)
  const request = target === "llm_request"
  const message = messages[target]
  const current = scope === "current"
  const enabledCount = doc.rules.filter(r => r.target === target && r.enabled).length
  const resultRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    serial.current++
    setResult(undefined)
    setBusy(false)
    setError("")
  }, [doc, scope, selected?.id, target, message, incoming, system, contexts, now])
  const run = async () => {
    if (busy || (current && !selected) || (!current && !enabledCount)) return
    if (!request && !message && !contexts.components?.split(",").some(c => c && c !== "Plain")) {
      setError("请填写待发送文本，或在模拟会话中选择图片等组件。")
      return
    }
    const runId = ++serial.current
    setBusy(true)
    setError("")
    try {
      const context: Context = { ...contexts, group_id: contexts.chat === "group" ? (contexts.group_id ?? "") : "",
        incoming: incoming || (request ? message : ""), source: request ? "request" : contexts.source }
      if (message) {
        context.components = [...new Set(["Plain", ...(contexts.components ?? "").split(",").filter(Boolean)])].join(",")
      }
      if (!request && !message) {
        context.components = (contexts.components ?? "").split(",").filter(c => c !== "Plain").join(",")
      }
      const response = await processMessage({
        message, target, context, rules: doc, rule_ids: current && selected ? [selected.id] : undefined,
        system_prompt: system, daily_dates: counter, now: now || undefined,
      })
      if (serial.current !== runId) return
      setResult(response)
      if (response.request) setCounter(response.request.daily_dates)
      requestAnimationFrame(() => resultRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }))
    } catch (error) {
      if (serial.current === runId) {
        setResult(undefined)
        setError(errorMessage(error))
      }
    } finally {
      if (serial.current === runId) setBusy(false)
    }
  }
  return <aside className={`bench ${open ? "bench-open" : ""}`} aria-label="试运行">
    <div className="bench-head">
      <h2><FlaskConical />试运行</h2>
      <IconButton label="关闭试运行" onClick={close}><X size={17} /></IconButton>
    </div>
    <div className="bench-scroll">
      <div className="segmented scope-tabs">
        <button aria-pressed={current} onClick={() => setScope("current")}>当前规则</button>
        <button aria-pressed={!current} onClick={() => setScope("all")}>全部启用 ({enabledCount})</button>
      </div>
      <small className="scope-note">{current ? selected?.enabled ? "使用未保存的改动" : "临时运行当前规则，不会将它启用"
        : "按优先级运行当前分类的已启用规则"}</small>
      <Field label={request ? "用户消息" : "待发送消息"}>
        <textarea className="test-input" rows={5} value={message} placeholder={request ? "模拟发给模型的消息…" : "粘贴一段输出，查看会如何发送…"}
          onKeyDown={e => {
            if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && !standalone && !busy) void run()
          }}
          onChange={e => setMessages({ ...messages, [target]: e.target.value })} />
      </Field>
      {request && <Field label="系统提示词"><textarea rows={3} placeholder="可选"
        value={system} onChange={e => setSystem(e.target.value)} /></Field>}
      <ExampleContext ctx={contexts} hasText={!!message} update={(id, v) => setContexts({ ...contexts, [id]: v })}
        incoming={incoming} setIncoming={setIncoming} target={target} now={now} setNow={setNow} />
      <button className="btn primary run" disabled={standalone || busy || (current ? !selected : !enabledCount)}
        onClick={run}><Play size={15} />{busy ? "运行中…" : "运行预览"}</button>
      <small className="bench-info">{standalone ? "本地设计模式，请在 AstrBot 内试运行。" : "不会发送消息、调用外部服务或修改实际计次。"}</small>
      {request && Object.keys(counter).length > 0 && <button className="text-btn subtle reset" onClick={() => {
        setCounter({}); setResult(undefined)
      }}><RotateCcw />重置预览计次</button>}
      {error && <div className="notice error" role="alert">{error}</div>}
      <div ref={resultRef} />
      {result && <Results result={result} rules={doc.rules} select={select} />}
    </div>
  </aside>
}
