import { useState } from "react"
import { DndContext, KeyboardSensor, PointerSensor, closestCenter, useSensor, useSensors } from "@dnd-kit/core"
import { SortableContext, arrayMove, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from "@dnd-kit/sortable"
import { CSS } from "@dnd-kit/utilities"
import {
  ArrowDown, ArrowUp, ChevronDown, Copy, Filter, GripVertical, Layers3, ListOrdered,
  Plus, Search, SlidersHorizontal, Trash2,
} from "lucide-react"
import { actionName, actions, available, summary } from "../catalog"
import { asGroup, cloneStep, countConditions, newStep, scopeIds } from "../types"
import type { Config, Rule, Step, Target } from "../types"
import Conditions from "./Conditions"
import { Dialog, IconButton, Switch } from "./Controls"
import TextFields from "./TextFields"
import FlowFields from "./FlowFields"
import SendFields from "./SendFields"

function Picker({ target, pick, close }: {
  target: Target; pick: (id: string) => void; close: () => void
}) {
  const [query, setQuery] = useState("")
  const results = Object.entries(actions).filter(([id, a]) => available(target, id) && a.group !== "其他"
    && (id + a.name + a.hint).toLowerCase().includes(query.trim().toLowerCase()))
  return <Dialog title="添加动作" close={close} wide>
    <label className="search"><Search size={16} />
      <input autoFocus placeholder="搜索动作或用途" value={query} onChange={e => setQuery(e.target.value)} />
    </label>
    <div className="picker-content">
      {["请求", "文本", "发送", "范围与流程"].map(group => {
        const items = results.filter(([, a]) => a.group === group)
        if (!items.length) return null
        return <section key={group}>
          <h3>{group === "请求" ? "上下文" : group === "发送" ? "消息与平台" : group}</h3>
          <div className="picker-grid">
            {items.map(([id, a]) => <button type="button" className="picker-option" key={id} onClick={() => pick(id)}>
              <span className="module-icon" data-group={a.group}><a.icon /></span>
              <span><strong>{a.name}</strong><small>{a.hint}</small></span>
            </button>)}
          </div>
        </section>
      })}
      {!results.length && <p className="blank-note">没有符合的动作</p>}
    </div>
  </Dialog>
}

interface CardProps {
  step: Step
  rule: Rule
  index: number
  scope?: number
  open: boolean
  toggle: () => void
  change: (data: Partial<Step>) => void
  remove: () => void
  move: (delta: number) => void
  duplicate: () => void
  insert: () => void
}

function StepCard({ step, rule, index, scope, open, toggle, change, remove, move, duplicate, insert }: CardProps) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: step.label })
  const { id, config } = step
  const action = actions[id]
  const Icon = action?.icon ?? SlidersHorizontal
  const patch = (data: Config) => change({ config: { ...config, ...data } })
  const props = { step, patch, target: rule.target, local: scope != null }
  const group = action?.group
  const boundary = scopeIds.includes(id)
  const conditionCount = countConditions(step.conditions)
  const [showCondition, setCondition] = useState(conditionCount > 0)
  const disabled = step.enabled === false
  const invalidJump = id === "guard" && ["when_true", "when_false"].some(side => {
    if (config[side] !== "goto") return false
    for (const dest of rule.pipeline.slice(index + 1)) {
      if (scopeIds.includes(dest.id)) return true
      if (dest.label === config[`${side}_goto`]) return false
    }
    return true
  })
  return <li ref={setNodeRef} style={{ transform: CSS.Transform.toString(transform), transition }}
    className={["step-wrap", isDragging && "dragging", scope != null && "in-scope", boundary && "boundary"].filter(Boolean).join(" ")}>
    <div className={`step-card ${open ? "open" : ""} ${disabled ? "is-disabled" : ""}`} data-step={step.label}>
      <div className="step-header">
        <button type="button" className="grip" {...attributes} {...listeners} aria-label={`移动第 ${index + 1} 个动作`}>
          <GripVertical size={16} />
        </button>
        <button type="button" className="step-toggle" onClick={toggle} aria-expanded={open}>
          <span className="module-icon" data-group={group}><Icon /></span>
          <span className="step-info">
            <span className="step-name"><span className="step-number">{index + 1}.</span> {actionName(id)}
              {conditionCount > 0 && <span className="tag"><Filter size={11} />{conditionCount}</span>}
              {scope && <span className="tag scope-tag">范围 {scope}</span>}
              {rule.target === "llm_request" && !scope && (group === "文本" || id === "locate") &&
                <span className="tag">{config.field === "system_prompt" ? "系统" : "用户"}</span>}
            </span>
            <span className={invalidJump ? "danger-text" : ""}>
              {invalidJump ? "请选择有效的跳转目标" : disabled ? "已停用" : summary(step)}
            </span>
          </span>
          <ChevronDown size={16} className="chevron" />
        </button>
        <Switch label={`启用第 ${index + 1} 个动作`} checked={!disabled} onChange={enabled => change({ enabled })} />
        <IconButton label="复制动作" className="copy-action" onClick={duplicate}><Copy size={15} /></IconButton>
        <IconButton label="删除动作" className="delete-action" onClick={remove}><Trash2 size={15} /></IconButton>
      </div>
      {open && <div className="step-content">
        {disabled && boundary && <p className="hint">范围已停用，后续动作也会跳过，直到遇到下一个范围。</p>}
        <div className="form-grid">
          {group === "文本" || id === "inject" || id === "translate_stub" ? <TextFields {...props} />
            : id === "guard" || id === "locate" ? <FlowFields {...props} pipeline={rule.pipeline} />
            : group === "发送" && id !== "block" ? <SendFields {...props} />
            : <p className="hint full">{action?.hint ?? "请检查规则文件中的动作类型。"}</p>}
          {id === "clear" && <p className="hint full">清空操作范围内的文字，再继续后续动作。</p>}
          {id === "render_image" && scope && <small className="full danger-text">图片只能渲染完整消息段。请在此动作前添加「回到全文」。</small>}
        </div>
        <div className="card-footer">
          <button className="text-btn subtle" type="button" aria-expanded={showCondition}
            onClick={() => setCondition(!showCondition)}>
            <Filter />{conditionCount ? `动作条件 (${conditionCount})` : "动作条件"}<ChevronDown className="chevron" />
          </button>
          <div>
            <IconButton label="向上移动" disabled={!index} onClick={() => move(-1)}><ArrowUp size={15} /></IconButton>
            <IconButton label="向下移动" disabled={index === rule.pipeline.length - 1} onClick={() => move(1)}><ArrowDown size={15} /></IconButton>
            <IconButton label="复制此动作" className="copy-mini" onClick={duplicate}><Copy size={15} /></IconButton>
            <button className="text-btn subtle" type="button" onClick={insert}><Plus />在下方插入</button>
          </div>
        </div>
        {showCondition && <div className="action-conditions">
          <Conditions value={step.conditions ? asGroup(step.conditions) : undefined}
            target={rule.target} compact onChange={conditions => change({ conditions })} />
        </div>}
      </div>}
    </div>
  </li>
}

export default function PipelineEditor({ rule, change }: { rule: Rule; change: (steps: Step[]) => void }) {
  const { pipeline } = rule
  const [open, setOpen] = useState<Set<string>>(() => new Set(pipeline.slice(0, 1).map(s => s.label)))
  const [inserting, setInserting] = useState<number>()
  const [removeScope, setRemoveScope] = useState<number>()
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  )
  const toggle = (label: string) => {
    const next = new Set(open)
    if (next.has(label)) next.delete(label)
    else next.add(label)
    setOpen(next)
  }
  const insert = (step: Step, at: number) => {
    const next = pipeline.slice()
    next.splice(at, 0, step)
    change(next)
    setInserting(undefined)
    setOpen(new Set([...open, step.label]))
    requestAnimationFrame(() => {
      const card = [...document.querySelectorAll<HTMLElement>("[data-step]")].find(el => el.dataset.step === step.label)
      card?.scrollIntoView({ block: "nearest", behavior: "smooth" })
    })
  }
  const remove = (index: number) => change(pipeline.filter((_, i) => i !== index))
  const allOpen = pipeline.every(s => open.has(s.label))
  let scope: number | undefined
  return <section className="editor-section pipeline">
    <div className="section-title">
      <h2><Layers3 />执行动作 <span className="count">{pipeline.length}</span></h2>
      <div className="section-buttons">
        {pipeline.length > 1 && <button type="button" className="text-btn subtle"
          onClick={() => setOpen(new Set(allOpen ? [] : pipeline.map(s => s.label)))}>{allOpen ? "收起全部" : "展开全部"}</button>}
        <button type="button" className="text-btn" onClick={() => setInserting(pipeline.length)}><Plus />添加动作</button>
      </div>
    </div>
    {!pipeline.length && <button type="button" className="empty-action" onClick={() => setInserting(0)}>
      <ListOrdered size={21} /><strong>添加第一个动作</strong>
      <small>{rule.target === "outbound" ? "替换、拆分、合并或拦截消息" : "注入上下文、替换内容或套用模板"}</small>
    </button>}
    <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={({ active, over }) => {
      if (!over || active.id === over.id) return
      const i = pipeline.findIndex(s => s.label === active.id)
      const j = pipeline.findIndex(s => s.label === over.id)
      if (i >= 0 && j >= 0) change(arrayMove(pipeline, i, j))
    }}>
      <SortableContext items={pipeline.map(step => step.label)} strategy={verticalListSortingStrategy}>
        <ol className="steps">
          {pipeline.map((step, index) => {
            if (scopeIds.includes(step.id) || step.id === "inject") scope = step.id === "locate" ? index + 1 : undefined
            return <StepCard key={step.label} step={step} rule={rule} index={index}
              scope={step.id === "locate" ? undefined : scope} open={open.has(step.label)}
              toggle={() => toggle(step.label)}
              change={patch => change(pipeline.map((s, i) => i === index ? { ...s, ...patch } : s))}
              duplicate={() => insert(cloneStep(step), index + 1)} move={delta => change(arrayMove(pipeline, index, index + delta))}
              insert={() => setInserting(index + 1)}
              remove={() => scopeIds.includes(step.id) && pipeline[index + 1] && !scopeIds.includes(pipeline[index + 1].id)
                ? setRemoveScope(index) : remove(index)} />
          })}
        </ol>
      </SortableContext>
    </DndContext>
    {pipeline.length > 0 && <button type="button" className="add-more" onClick={() => setInserting(pipeline.length)}>
      <Plus size={15} />添加动作
    </button>}
    {inserting !== undefined && <Picker target={rule.target} pick={id => insert(newStep(id), inserting)}
      close={() => setInserting(undefined)} />}
    {removeScope !== undefined && <Dialog title="删除范围设置？" close={() => setRemoveScope(undefined)}>
      <p>后面的动作会沿用上一个范围，可能影响更多文字。如果只想暂停这一组，请停用范围。</p>
      <div className="dialog-footer">
        <button className="btn" onClick={() => setRemoveScope(undefined)}>取消</button>
        <button className="btn danger" onClick={() => { remove(removeScope); setRemoveScope(undefined) }}>删除范围</button>
      </div>
    </Dialog>}
  </section>
}
