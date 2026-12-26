import { useCallback, useEffect, useRef, useState } from "react"
import {
  AlertCircle, Check, FilePlus2, FlaskConical, List, LoaderCircle, Plus, Redo2, RefreshCw,
  Save, Undo2, Workflow, X,
} from "lucide-react"
import { errorMessage, fetchRules, saveRules, standalone } from "./api"
import { moveConflicts } from "./catalog"
import { byOrder, copyRule, key, targetNames, titleOf } from "./types"
import type { Rule, RulesDocument, Target } from "./types"
import { Dialog, IconButton } from "./components/Controls"
import { RuleList, CreateRule } from "./components/RuleList"
import RuleEditor from "./components/RuleEditor"
import TestBench from "./components/TestBench"

type Modal = "create" | "delete" | "reload" | "move"
interface Snapshot {
  rules: Rule[]
  target: Target
  selected?: string
}
interface History {
  past: Snapshot[]
  future: Snapshot[]
  previousField?: EventTarget | null
  at: number
}

function Workspace({ initial, reload }: { initial: RulesDocument; reload: () => void }) {
  const [doc, setDoc] = useState(initial)
  const [saved, setSaved] = useState(initial.rules)
  const [target, setTarget] = useState<Target>(initial.rules.some(r => r.target === "outbound")
    ? "outbound" : initial.rules[0]?.target ?? "outbound")
  const [selectedId, setSelected] = useState<string>()
  const otherTarget = target === "outbound" ? "llm_request" : "outbound"
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(initial.warning ?? "")
  const [modal, setModal] = useState<Modal>()
  const [showList, setList] = useState(false)
  const [filterReset, setFilterReset] = useState(0)
  const [showPreview, setPreview] = useState(() => window.matchMedia("(min-width: 1250px)").matches)
  const history = useRef<History>({ past: [], future: [], at: 0 })
  const { rules } = doc
  const current = rules.filter(r => r.target === target).sort(byOrder)
  const selected = current.find(r => r.id === selectedId) ?? current[0]
  const issues = modal === "move" && selected ? moveConflicts(selected, otherTarget) : []
  const dirty = saved !== rules && JSON.stringify(saved) !== JSON.stringify(rules)
  const close = () => setModal(undefined)
  const choose = (id: string) => {
    setSelected(id)
    setList(false)
    if (!window.matchMedia("(min-width: 1250px)").matches) setPreview(false)
  }
  const switchTarget = (value: Target) => {
    setTarget(value)
    setSelected(undefined)
  }
  const snapshot = (): Snapshot => ({ rules, target, selected: selected?.id })
  function edit(next: Rule[]) {
    const field = document.activeElement
    const h = history.current
    const typing = field instanceof HTMLTextAreaElement || (field instanceof HTMLInputElement &&
      ["text", "number", "url"].includes(field.type))
    const at = Date.now()
    if (!typing || h.previousField !== field || at - h.at > 900 || h.future.length) {
      h.past = [...h.past.slice(-59), snapshot()]
    }
    h.previousField = typing ? field : null
    h.at = at
    h.future = []
    setError("")
    setDoc({ ...doc, rules: next })
  }
  function travel(back: boolean) {
    const h = history.current
    const next = (back ? h.past : h.future).pop()
    if (!next) return
    ;(back ? h.future : h.past).push(snapshot())
    h.previousField = null
    setTarget(next.target)
    setSelected(next.selected)
    setDoc({ ...doc, rules: next.rules })
    setError("")
  }
  function modify(id: string, data: Partial<Rule>) {
    edit(rules.map(r => r.id === id ? { ...r, ...data } : r))
  }
  function create(stage: Target, name: string, sample?: Rule) {
    setFilterReset(n => n + 1)
    const rule: Rule = sample ? copyRule(sample, name || titleOf(sample)) : {
      id: `rule_${key()}`, name: name || "未命名规则", target: stage,
      enabled: false, priority: 0, pipeline: [],
    }
    edit([...rules, rule])
    setTarget(stage)
    choose(rule.id)
    close()
  }
  function remove() {
    if (!selected) return
    const index = current.indexOf(selected)
    const neighbor = current[index + 1] ?? current[index - 1]
    edit(rules.filter(r => r.id !== selected.id))
    setSelected(neighbor?.id)
    close()
  }
  const save = useCallback(async () => {
    if (saving || !dirty || standalone) return
    setSaving(true)
    setError("")
    try {
      const { revision } = await saveRules(doc)
      setDoc(now => ({ ...now, revision, warning: undefined }))
      setSaved(doc.rules)
      history.current.previousField = null
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setSaving(false)
    }
  }, [doc, dirty, saving])

  useEffect(() => {
    const confirmLeave = (e: BeforeUnloadEvent) => {
      if (dirty) { e.preventDefault(); e.returnValue = true }
    }
    const keyboard = (e: KeyboardEvent) => {
      if (modal || document.querySelector("dialog[open]")) return
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        e.preventDefault()
        void save()
      }
      if (e.key === "Escape") {
        setList(false)
        if (!window.matchMedia("(min-width: 1250px)").matches) setPreview(false)
      }
    }
    window.addEventListener("beforeunload", confirmLeave)
    window.addEventListener("keydown", keyboard)
    return () => {
      window.removeEventListener("beforeunload", confirmLeave)
      window.removeEventListener("keydown", keyboard)
    }
  }, [dirty, save, modal])

  useEffect(() => {
    setSelected(selected?.id)
    const active = [...document.querySelectorAll<HTMLElement>(".rule-item.selected")][0]
    active?.scrollIntoView({ block: "nearest" })
  }, [selected?.id])

  return <div className={`app ${showPreview ? "with-preview" : ""}`}>
    <header className="app-header">
      <div className="brand">
        <span className="mark"><Workflow size={20} /></span>
        <h1>消息规则</h1><span className="wordmark">MsgProcessor</span>
      </div>
      <div className="toolbar">
        <span className={`save-state ${dirty ? "dirty" : ""}`}>
          {standalone ? "本地设计模式" : dirty ? <><i />未保存</> : <><Check size={14} />已保存</>}
        </span>
        <div className="history">
          <IconButton label="撤销" disabled={!history.current.past.length} onClick={() => travel(true)}><Undo2 size={16} /></IconButton>
          <IconButton label="重做" disabled={!history.current.future.length} onClick={() => travel(false)}><Redo2 size={16} /></IconButton>
          <IconButton label="重新加载" className="refresh" disabled={saving} onClick={() => dirty ? setModal("reload") : reload()}>
            <RefreshCw size={15} />
          </IconButton>
        </div>
        <button className="btn preview-btn" aria-pressed={showPreview} onClick={() => {
          setList(false); setPreview(!showPreview)
        }}><FlaskConical size={16} /><span>试运行</span></button>
        <button className="btn primary save" title="保存全部规则 (Ctrl+S)" disabled={standalone || !dirty || saving}
          onClick={save}>{saving ? <LoaderCircle className="spin" /> : <Save />}<span>{saving ? "保存中" : "保存"}</span></button>
      </div>
    </header>
    {error && <div className="banner notice error" role="alert">
      <AlertCircle size={15} /><span>{error}</span>
      <button className="text-btn" onClick={() => dirty ? setModal("reload") : reload()}>重新加载</button>
      <IconButton label="关闭提示" onClick={() => setError("")}><X size={15} /></IconButton>
    </div>}
    <div className="workspace">
      {(showList || showPreview) && <button type="button" tabIndex={-1} aria-label="收起侧栏"
        className={`scrim ${showList ? "list-scrim" : "preview-scrim"}`}
        onClick={() => showList ? setList(false) : setPreview(false)} />}
      <RuleList key={filterReset} rules={rules} target={target} selected={selected} select={choose} switchTarget={switchTarget}
        setEnabled={(id, enabled) => modify(id, { enabled })} open={showList} close={() => setList(false)} add={() => setModal("create")} />
      {selected
        ? <RuleEditor key={selected.id} rule={selected} update={data => modify(selected.id, data)}
            move={() => setModal("move")}
            copy={() => create(target, titleOf(selected) + " · 副本", selected)} remove={() => setModal("delete")}
            list={() => { setList(true); setPreview(false) }} />
        : <main className="no-rules">
            <button className="open-list" onClick={() => setList(true)}><List size={16} />规则列表</button>
            <FilePlus2 size={32} />
            <h2>{targetNames[target]}还没有规则</h2><p>选择一个常用模板，或者自己组合条件和动作。</p>
            <button className="btn primary" onClick={() => setModal("create")}><Plus />新建规则</button>
          </main>}
      <TestBench doc={doc} selected={selected} target={target} select={choose}
        open={showPreview} close={() => setPreview(false)} />
    </div>
    {modal === "create" && <CreateRule initial={target} create={create} close={close} />}
    {modal === "move" && selected && <Dialog title={"移动到「" + targetNames[otherTarget] + "」"} close={close}>
      {issues.length ? <>
        <p>以下配置无法直接用于新分类。请先调整，或复制规则后再修改。</p>
        <ul className="conflicts">{issues.map(issue => <li key={issue}>{issue}</li>)}</ul>
      </> : <p>将保留条件和动作。移动后会先停用这条规则，便于在新分类中试运行。</p>}
      <div className="dialog-footer">
        <button className="btn" onClick={close}>取消</button>
        {issues.length ? <button className="btn primary" onClick={() => create(target, titleOf(selected) + " · 副本", selected)}>复制到当前分类</button>
          : <button className="btn primary" onClick={() => {
            setFilterReset(n => n + 1)
            modify(selected.id, { target: otherTarget, enabled: false })
            setTarget(otherTarget)
            setSelected(selected.id)
            close()
          }}>移动规则</button>}
      </div>
    </Dialog>}
    {modal === "delete" && selected && <Dialog title="删除这条规则？" close={close}>
      <p>将删除「{titleOf(selected)}」及其全部动作，保存后生效。</p>
      <div className="dialog-footer"><button className="btn" onClick={close}>取消</button>
        <button className="btn danger" onClick={remove}>删除规则</button></div>
    </Dialog>}
    {modal === "reload" && <Dialog title="放弃未保存的改动？" close={close}>
      <p>重新加载会从插件读取最新规则，替换当前草稿。</p>
      <div className="dialog-footer"><button className="btn" onClick={close}>保留草稿</button>
        <button className="btn danger" onClick={reload}>放弃并重新加载</button></div>
    </Dialog>}
  </div>
}

export default function App() {
  const [doc, setDoc] = useState<RulesDocument>()
  const [error, setError] = useState("")
  const [retry, setRetry] = useState(0)
  const reload = () => { setDoc(undefined); setError(""); setRetry(n => n + 1) }
  useEffect(() => {
    let live = true
    fetchRules().then(value => { if (live) setDoc(value) }).catch(e => { if (live) setError(errorMessage(e)) })
    return () => { live = false }
  }, [retry])
  if (!doc) return <main className="load-screen">
    {error ? <><AlertCircle /><strong>未能打开规则</strong><p>{error}</p>
      <button className="btn" onClick={reload}>重新加载</button></> : <><LoaderCircle className="spin" />正在读取规则…</>}
  </main>
  return <Workspace initial={doc} reload={reload} />
}
