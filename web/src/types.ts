export type Target = "outbound" | "llm_request"
export type Config = Record<string, unknown>

export interface Predicate {
  field: string
  op: string
  value?: string | string[] | number
  negate?: boolean
  ignore_case?: boolean
  regex_flags?: string | string[]
  count?: string
  regex?: string
}

export interface Group {
  mode: "all" | "any"
  negate?: boolean
  items: Condition[]
}

export type Condition = Predicate | Group

export interface Step {
  id: string
  label: string
  enabled?: boolean
  config: Config
  conditions?: Condition
}

export interface Rule {
  id: string
  name?: string
  target: Target
  enabled: boolean
  priority: number
  stop?: boolean
  defer_daily?: boolean
  limits?: { max_matches?: number; max_message_length?: number }
  conditions?: Condition
  pipeline: Step[]
}

export interface RulesDocument {
  schema_version: number
  revision?: string
  warning?: string
  rules: Rule[]
}

export interface Preview {
  unchanged: boolean
  dropped: boolean
  segments: {
    type: string
    text: string
    merge?: { mode: keyof typeof mergeModes; seconds: number; finish: boolean; blank_lines: number }
  }[]
  effects: { kind: string; rule_id: string; detail: string; step?: string }[]
  request?: {
    prompt: string
    system_prompt: string
    parts: { text: string; ephemeral: boolean }[]
    blocks: { rule_id: string; step: string; text?: string }[]
    daily_dates: Record<string, string>
  }
}

export const targetNames = { outbound: "消息发送", llm_request: "LLM 请求" }
export const components = {
  Plain: "文本", Image: "图片", At: "提及", Reply: "引用", Record: "语音", Video: "视频", File: "文件", Face: "表情",
}
export const sources = { llm: "模型回复", reply: "其他回复", proactive: "主动发送" }
export const chats = { private: "私聊", group: "群聊", other: "其他会话" }
export const positions = {
  message_start: "用户消息开头", message_end: "用户消息末尾（附加）",
  message_replace: "替换用户消息", system_start: "系统提示词开头", system_end: "系统提示词末尾",
}
export const trimModes = {
  both: "去掉首尾空白", left: "去掉开头空白", right: "去掉结尾空白",
  lines: "连续空行合并为一行", spaces: "连续空格合并为一个",
}
export const splitModes = { paragraph: "按空行", line: "按换行", length: "按字数", regex: "按正则表达式" }
export const mergeModes = { newline: "换行拼接", concat: "首尾直连", forward: "合并转发" }
export const markerModes = { split: "按标记分段", block: "拦截消息段", delete: "清空当前范围", replace: "替换当前范围" }
export const scopeIds = ["locate", "whole"]

export const key = () => globalThis.crypto?.randomUUID?.() ?? Math.random().toString(36).slice(2)
export const titleOf = (rule: Rule) => rule.name ?? rule.id
export const asGroup = (node?: Condition): Group =>
  node && "items" in node ? node : { mode: "all", items: node ? [node] : [] }
export const byOrder = (a: Rule, b: Rule) =>
  b.priority - a.priority || (a.id > b.id ? 1 : a.id < b.id ? -1 : 0)
export function countConditions(node?: Condition): number {
  if (!node) return 0
  return "items" in node ? node.items.reduce((sum, item) => sum + countConditions(item), 0) : 1
}

export function normalize(doc: RulesDocument): RulesDocument {
  return {
    ...doc, schema_version: 7,
    rules: doc.rules.map(rule => {
      const pipeline = rule.pipeline ?? []
      const labels = new Set(pipeline.map(s => s.label).filter(Boolean))
      return {
        ...rule,
        enabled: rule.enabled ?? true, target: rule.target ?? "outbound", priority: Number(rule.priority) || 0,
        pipeline: pipeline.map((step, i) => {
          const legacy = `s${i + 1}`
          const label = step.label || (labels.has(legacy) ? key() : legacy)
          const config = { ...step.config }
          if (step.id === "inject" && !config.state_id) config.state_id = step.label || legacy
          return { ...step, label, config }
        }),
      }
    }),
  }
}

export function copyRule(rule: Rule, name: string): Rule {
  // Identity is scoped by rule ID, so a copy gets independent daily counters.
  return { ...structuredClone(rule), id: `rule_${key()}`, name, enabled: false }
}

export function newStep(id: string): Step {
  const defaults: Record<string, Config> = {
    inject: { position: "system_end", schedule: "always", template: "" },
    replace: { from: "", to: "" }, delete: { from: "" }, template: { template: "{{text}}" },
    prepend: { prefix: "" }, append: { text: "" }, trim: { mode: "both" },
    merge: { mode: "newline", seconds: 3, blank_lines: 0 },
    marker: { literal: "---", action: "split" }, split: { mode: "paragraph" },
    locate: { matcher: { type: "simple", op: "contains", value: "" }, region: { kind: "match" } },
    guard: { op: "length_gt", value: 200, when_true: "pass", when_false: "halt" },
    render_image: { method: "POST", url: "", body_json: '{\n  "text": "{{text}}"\n}', timeout_s: 15 },
  }
  return { id, label: key(), config: defaults[id] ?? {} }
}

export function cloneStep(step: Step): Step {
  const next = structuredClone(step)
  next.label = key()
  if (step.id === "inject") next.config.state_id = next.label
  return next
}

export function describeRule(rule: Rule) {
  const count = countConditions(rule.conditions)
  const actions = rule.pipeline.filter(s => !scopeIds.includes(s.id)).length
  return `${count ? `${count} 个条件` : "无条件"} · ${actions} 个动作`
}
