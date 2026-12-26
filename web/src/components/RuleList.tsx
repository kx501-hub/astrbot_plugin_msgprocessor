import { useState } from "react"
import { ArrowDownWideNarrow, ArrowUpRight, Check, FilePlus2, ListFilter, Plus, Search, X } from "lucide-react"
import type { Rule, Target } from "../types"
import { byOrder, describeRule, targetNames, titleOf } from "../types"
import { templates } from "../api"
import { actionName } from "../catalog"
import { Dialog, IconButton, Switch } from "./Controls"

const exampleDescriptions: Record<string, string> = {
  clean_reply: "去掉「回复」前缀和多余空行，跳过代码块",
  block_placeholder: "遇到未替换的占位文字时停止发送",
  split_group: "超过 300 字先按段落拆分，再按字数拆分",
  tag_notice: "在主动消息开头加上通知和时间",
  inject_time: "把当前日期、时间和星期写入系统提示词",
  group_context: "用昵称和 ID 包装用户消息",
  daily_context: "每天首次请求附加一条临时提醒",
  rewrite_request: "去掉 /简短 前缀并要求模型简短回答",
}

interface Props {
  rules: Rule[]
  selected?: Rule
  target: Target
  select: (id: string) => void
  setEnabled: (id: string, enabled: boolean) => void
  switchTarget: (target: Target) => void
  add: () => void
  close: () => void
  open: boolean
}

function Tabs({ target, change, rules }: { target: Target; change: (t: Target) => void; rules?: Rule[] }) {
  return <div className="segmented target-tabs">
    {(["outbound", "llm_request"] as const).map(t => <button key={t}
      aria-pressed={target === t} onClick={() => change(t)}>{targetNames[t]}
      {rules && <span>{rules.filter(r => r.target === t).length}</span>}</button>)}
  </div>
}

export function RuleList({ rules, selected, target, select, setEnabled, switchTarget, add, close, open }: Props) {
  const [query, setQuery] = useState("")
  const [filter, setFilter] = useState("all")
  const current = rules.filter(r => r.target === target).sort(byOrder)
  const shown = current.filter(r =>
    (filter === "all" || r.enabled === (filter === "on")) &&
    [titleOf(r), r.id, ...r.pipeline.map(s => actionName(s.id))].some(v => v.toLowerCase().includes(query.trim().toLowerCase())))
  const reset = () => { setFilter("all"); setQuery("") }
  return <aside className={`sidebar ${open ? "list-open" : ""}`} aria-label="规则列表">
    <div className="sidebar-head">
      <div className="sidebar-title">
        <h2>规则列表</h2>
        <button type="button" className="btn new-btn" onClick={() => { reset(); add() }}><Plus />新建</button>
        <IconButton className="close-list" label="关闭规则列表" onClick={close}><X size={16} /></IconButton>
      </div>
      <Tabs target={target} change={t => { reset(); switchTarget(t) }} rules={rules} />
      <div className="search-line">
        <label className="search">
          <Search size={15} />
          <input value={query} placeholder="搜索规则或动作" onChange={e => setQuery(e.target.value)} />
          {query && <IconButton label="清空搜索" onClick={() => setQuery("")}><X size={13} /></IconButton>}
        </label>
        <label className={`filter-status ${filter !== "all" ? "filtered" : ""}`}
          title={{ all: "全部状态", on: "仅已启用", off: "仅已停用" }[filter]}>
          <ListFilter size={16} /><select value={filter} aria-label="按状态筛选" onChange={e => setFilter(e.target.value)}>
            <option value="all">全部状态</option><option value="on">已启用</option><option value="off">已停用</option>
          </select>
        </label>
      </div>
      <div className="list-label"><span><ArrowDownWideNarrow size={14} />按优先级</span>
        <span>已启用 {current.filter(r => r.enabled).length} / {current.length}</span>
      </div>
    </div>
    <nav className="rule-list" aria-label={targetNames[target]}>
      {shown.map(rule => <div key={rule.id} className={`rule-item ${selected?.id === rule.id ? "selected" : ""}`}>
        <button type="button" className="select-rule" aria-current={selected?.id === rule.id} onClick={() => select(rule.id)}>
          <strong>{titleOf(rule) || "未命名规则"}</strong>
          <small><span className="priority-badge" title="优先级">{rule.priority}</span>{describeRule(rule)}</small>
        </button>
        <Switch label={`启用 ${titleOf(rule)}`} checked={rule.enabled} onChange={enabled => setEnabled(rule.id, enabled)} />
      </div>)}
      {!shown.length && <div className="blank-note">
        {current.length ? <>没有匹配的规则<button className="text-btn" onClick={reset}>清除筛选</button></> :
          <>暂无规则<button className="text-btn" onClick={add}>新建规则</button></>}
      </div>}
    </nav>
  </aside>
}

export function CreateRule({ initial, create, close }: {
  initial: Target; create: (target: Target, name: string, sample?: Rule) => void; close: () => void
}) {
  const [target, setTarget] = useState(initial)
  const [name, setName] = useState("")
  const [selected, setSelected] = useState<Rule>()
  return <Dialog title="新建规则" close={close} wide>
    <Tabs target={target} change={t => { setTarget(t); setSelected(undefined) }} />
    <div className="picker-content">
      <h3>选择起点</h3>
      <div className="picker-grid">
        <button className="picker-option blank-option" aria-pressed={!selected} onClick={() => setSelected(undefined)}>
          <FilePlus2 size={18} /><span><strong>空白规则</strong><small>自己组合条件和动作</small></span>{!selected && <Check size={16} />}
        </button>
        {templates.filter(r => r.target === target).map(rule => <button key={rule.id} className="picker-option"
          aria-pressed={selected?.id === rule.id} onClick={() => setSelected(rule)}>
          <span><strong>{titleOf(rule)}</strong>
            <small>{exampleDescriptions[rule.id] ?? rule.pipeline.map(s => actionName(s.id)).join(" → ")}</small></span>
          {selected?.id === rule.id ? <Check size={16} /> : <ArrowUpRight size={15} />}
        </button>)}
      </div>
    </div>
    <label className="field"><span>规则名称</span>
      <input placeholder={selected ? titleOf(selected) : "例如：去掉多余空行"} value={name}
        onChange={e => setName(e.target.value)} onKeyDown={e => {
          if (e.key === "Enter" && !e.nativeEvent.isComposing) create(target, name.trim(), selected)
        }} />
    </label>
    <div className="dialog-footer">
      <small>新规则默认停用</small>
      <button className="btn" onClick={close}>取消</button>
      <button className="btn primary" onClick={() => create(target, name.trim(), selected)}>创建规则</button>
    </div>
  </Dialog>
}
