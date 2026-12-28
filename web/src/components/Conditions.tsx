import { Braces, CaseSensitive, ChevronRight, Plus, X } from "lucide-react"
import { asGroup, chats, components, sources } from "../types"
import type { Condition, Group, Predicate, Target } from "../types"
import { CheckField, IconButton, OptionsList, Select } from "./Controls"
import type { Options } from "./Controls"

const days = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
const enums: Record<string, Options> = {
  chat: chats, source: sources, components, weekday: Object.fromEntries(days.map(day => [day, day])),
}

const textOps = {
  contains: "包含", equals: "等于", startswith: "开头是", endswith: "结尾是", contains_any: "包含任一",
  one_of: "属于列表", regex: "匹配正则", empty: "为空",
}
const numberOps = { gt: "大于", gte: "大于等于", lt: "小于", lte: "小于等于", eq: "等于", ne: "不等于" }

function operators(field: string): Options {
  if (field === "components") return { has: "包含" }
  if (field === "number" || field === "length") return numberOps
  if (field === "time" || field === "date") return { between: "在范围内", equals: "等于" }
  if (enums[field]) return { equals: "是", one_of: "属于任一" }
  return textOps
}

const inverse: Options = {
  has: "不包含", contains: "不包含", equals: "不等于", startswith: "开头不是", endswith: "结尾不是",
  contains_any: "均不包含", one_of: "不属于", regex: "不匹配正则", empty: "不为空",
  gt: "不大于", gte: "小于", lt: "不小于", lte: "大于", eq: "不等于", ne: "等于", between: "不在范围内",
}
function comparisonOptions(field: string, op: string, negate?: boolean) {
  const positive = operators(field)
  const options = { ...positive }
  for (const id of Object.keys(positive)) {
    if (positive === numberOps && !(negate && id === op)) continue
    options["!" + id] = id === "equals" && enums[field] ? "不是" :
      positive === numberOps ? `非（${positive[id]}）` : inverse[id]
  }
  return options
}

function predicate(field = "text", op = Object.keys(operators(field))[0]): Predicate {
  const first = enums[field] && Object.keys(enums[field])[0]
  if (op === "empty") return { field, op }
  if (op === "one_of" || op === "contains_any") return { field, op, value: first ? [first] : [] }
  if (op === "between") return { field, op, value: field === "time" ? ["22:00", "08:00"] : ["", ""] }
  return { field, op, value: first ?? (field === "length" ? 200 : field === "number" ? 0 : "") }
}

function FieldSelect({ target, value, change }: { target: Target; value: string; change: (v: string) => void }) {
  const fields: Options = target === "outbound"
    ? { source: "消息来源", incoming: "收到的消息" }
    : { prompt: "用户消息", system_prompt: "系统提示词", incoming: "收到的消息" }
  return <Select label="条件字段" value={value} onChange={change}>
    <optgroup label="内容">
      <OptionsList options={{
        text: "当前文本", original: "原始文本", length: "当前字数", number: "文本中的数字", components: "消息组件", ...fields,
      }} />
    </optgroup>
    <optgroup label="会话与身份">
      <OptionsList options={{
        chat: "会话类型", user_id: "用户 ID", user_nickname: "用户昵称", group_id: "群 ID",
        session_id: "会话 ID", umo: "会话标识", self_id: "机器人 ID", platform: "平台", platform_id: "平台实例",
      }} />
    </optgroup>
    <optgroup label="日期与时间"><OptionsList options={{ time: "时间", weekday: "星期", date: "日期" }} /></optgroup>
  </Select>
}

function CompareValue({ node, update }: { node: Predicate; update: (patch: Partial<Predicate>) => void }) {
  const { field, op, value } = node
  const choices = enums[field]
  const list = Array.isArray(value) ? value : []
  if (op === "empty") return <span />
  if (op === "between") return <div className="range-input">
    {[0, 1].map(i => <input key={i} type={field} value={list[i] ?? ""} aria-label={i ? "截止" : "起始"}
      onChange={e => update({ value: i ? [list[0], e.target.value] : [e.target.value, list[1]] })} />)}
  </div>
  if (choices && op === "one_of") return <div className="choice-list">
    {Object.entries(choices).map(([id, name]) => <button key={id} className="chip" type="button"
      aria-pressed={list.includes(id)} onClick={() => update({ value: list.includes(id)
        ? list.filter(v => v !== id) : [...list, id] })}>{name}</button>)}
  </div>
  if (choices) return <Select label="条件值" value={String(value)} options={choices} onChange={v => update({ value: v })} />
  if (op === "contains_any" || op === "one_of") {
    return <textarea rows={Math.min(5, Math.max(2, list.length))} aria-label="条件值列表" placeholder="每行填一个值"
      value={list.join("\n")} onChange={e => update({ value: e.target.value.split("\n") })} />
  }
  if (field === "length" || field === "number") {
    return <input aria-label="比较值" type="number" value={value ?? ""} onChange={e => update({ value: e.target.value })} />
  }
  if (field === "time" || field === "date") {
    return <input aria-label="条件值" type={field} value={value ?? ""} onChange={e => update({ value: e.target.value })} />
  }
  return <input aria-label="条件值" placeholder={op === "regex" ? "输入正则表达式" : "输入条件值"}
    value={value ?? ""} onChange={e => update({ value: e.target.value })} />
}

function ConditionRow({ node, change, remove, target }: {
  node: Predicate; change: (node: Predicate) => void; remove: () => void; target: Target
}) {
  const update = (patch: Partial<Predicate>) => change({ ...node, ...patch })
  const { field, op } = node
  const numeric = field === "length" || field === "number"
  const range = op === "between" || (op === "one_of" && enums[field])
  const allowCase = !numeric && !enums[field] && !["time", "date"].includes(field) && op !== "empty"
  return <div className={`condition-row ${range ? "has-range" : ""}`}>
    <FieldSelect value={field} target={target} change={f => change(predicate(f))} />
    <Select label="判断方式" value={(node.negate ? "!" : "") + op}
      className={node.negate ? "negative" : ""} options={comparisonOptions(field, op, node.negate)}
      onChange={v => {
        const next = v.replace(/^!/, "")
        const sameType = typeof node.value === "string" && typeof predicate(field, next).value === "string"
        change({ ...(next === op || sameType ? { ...node, op: next } : predicate(field, next)), negate: v.startsWith("!") })
      }} />
    <div className="comparison">
      <CompareValue node={node} update={update} />
    </div>
    <div className="predicate-tools">
      {allowCase && <IconButton label="忽略大小写" aria-pressed={!!node.ignore_case}
        onClick={() => update({ ignore_case: !node.ignore_case })}><CaseSensitive size={17} /></IconButton>}
      <IconButton label="移除条件" onClick={remove}><X size={15} /></IconButton>
    </div>
    {field === "components" && <small className="condition-extra">按{target === "llm_request" ? "收到的" : "发送前的"}原始消息链判断，组件本身保持不变。</small>}
    {field === "length" && <div className="condition-extra"><CheckField checked={node.count === "chars_no_ws"}
      onChange={on => update({ count: on ? "chars_no_ws" : "chars" })}>忽略空白字符</CheckField></div>}
    {field === "number" && <div className="condition-extra">
      <input aria-label="数字提取正则" value={node.regex ?? ""} placeholder="可选 · 提取数字的正则，默认取第一个数字"
        onChange={e => update({ regex: e.target.value })} />
    </div>}
    {field === "time" && op === "between" && <small className="condition-extra">包含起止分钟，结束时间较早时跨午夜。</small>}
  </div>
}

interface Props {
  value?: Condition
  target: Target
  onChange: (condition?: Group) => void
  depth?: number
  compact?: boolean
  emptyText?: string
}

export default function Conditions({ value, target, onChange, depth = 0, compact = false, emptyText }: Props) {
  const group = asGroup(value)
  const patch = (data: Partial<Group>) => onChange({ ...group, ...data })
  const add = (item: Condition) => patch({ items: [...group.items, item] })
  const setItem = (index: number, item?: Condition) => {
    const items = [...group.items]
    if (item) items[index] = item
    else items.splice(index, 1)
    onChange(items.length ? { ...group, items } : undefined)
  }
  const nested = depth > 0
  const controls = <div className="condition-add">
    <button className="text-btn" type="button" onClick={() => add(predicate())}><Plus />添加条件</button>
    {depth < 5 && <button className="text-btn subtle" type="button"
      onClick={() => add({ mode: group.mode === "all" ? "any" : "all", items: [predicate()] })}>
      <Braces />添加条件组
    </button>}
  </div>
  if (!group.items.length) return <div className="empty-conditions">
    <span>{emptyText ?? (compact ? "跟随规则执行" : "所有消息都生效")}</span>{controls}
  </div>
  return <div className={`condition-group ${nested ? "nested" : ""}`}>
    <div className="group-header">
      <div className="mode-group">
        <Select label="条件关系" options={{ all: "全部满足", any: "任一满足" }} value={group.mode ?? "all"}
          onChange={mode => patch({ mode: mode as Group["mode"] })} />
        <span>以下条件</span>
      </div>
      <CheckField checked={!!group.negate} onChange={negate => patch({ negate })}>整组取反</CheckField>
      {nested && <IconButton label="移除条件组" onClick={() => onChange()}><X size={16} /></IconButton>}
    </div>
    <div className="condition-items">
      {group.items.map((node, i) => <div className="condition-item" key={i}>
        {i > 0 && <span className="condition-join">{group.mode === "any" ? "或" : "且"}</span>}
        {"items" in node
          ? <Conditions value={node} onChange={v => setItem(i, v)} target={target} depth={depth + 1} />
          : <ConditionRow node={node} target={target} change={v => setItem(i, v)} remove={() => setItem(i)} />}
      </div>)}
    </div>
    {controls}
    {!nested && !compact && <details className="help">
      <summary><ChevronRight size={13} />当前文本和原始文本有什么区别？</summary>
      <p>当前文本会随动作改变，局部操作时指匹配到的内容。原始文本始终是本次{target === "outbound" ? "待发送的原文" : "改写前的用户消息"}。收到的消息指最初触发会话的内容。</p>
    </details>}
  </div>
}
