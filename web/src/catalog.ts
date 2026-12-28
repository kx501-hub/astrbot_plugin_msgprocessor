import {
  AlignLeft, ArrowDownToLine, ArrowRightToLine, Ban, BetweenHorizontalStart,
  Braces, CaseSensitive, CircleStop, Diff, Eraser, FileImage, Highlighter, Languages,
  ListFilter, Maximize, Merge, MessageSquareText, RemoveFormatting, Replace, Scissors, SpellCheck,
} from "lucide-react"
import type { LucideIcon } from "lucide-react"
import type { Condition, Rule, Step, Target } from "./types"
import { countConditions, markerModes, mergeModes, positions, splitModes, trimModes } from "./types"

interface Action {
  name: string
  icon: LucideIcon
  hint: string
  group: "文本" | "范围与流程" | "发送" | "请求" | "其他"
}

export const actions: Record<string, Action> = {
  inject: { name: "注入", icon: BetweenHorizontalStart, group: "请求", hint: "补充系统指令、用户信息或临时上下文" },
  replace: { name: "查找替换", icon: Replace, group: "文本", hint: "替换指定文字或正则匹配的内容" },
  delete: { name: "删除文本", icon: Eraser, group: "文本", hint: "删除所有指定文字" },
  trim: { name: "清理空白", icon: RemoveFormatting, group: "文本", hint: "去掉首尾空白，合并空格或多余空行" },
  template: { name: "套用模板", icon: Braces, group: "文本", hint: "组合当前内容、会话信息和时间" },
  prepend: { name: "添加前缀", icon: AlignLeft, group: "文本", hint: "在文本前添加固定内容" },
  append: { name: "添加后缀", icon: ArrowRightToLine, group: "文本", hint: "在文本后添加固定内容" },
  clear: { name: "清空内容", icon: Diff, group: "文本", hint: "清空当前操作范围内的全部文字" },
  split: { name: "拆分消息", icon: Scissors, group: "发送", hint: "按空行、换行、字数或正则分段" },
  merge: { name: "消息合并", icon: Merge, group: "发送", hint: "延迟发送，换行拼接、首尾直连或合并转发" },
  marker: { name: "标记", icon: Highlighter, group: "发送", hint: "遇到标记时分段、拦截、清空或替换" },
  block: { name: "拦截", icon: Ban, group: "发送", hint: "不发送当前文本段，其他段继续执行" },
  translate_llm: { name: "AI 翻译", icon: Languages, group: "发送", hint: "按提示词调用模型翻译文字" },
  review_llm: { name: "AI 二审", icon: SpellCheck, group: "发送", hint: "发送前调用模型检查或润色文字" },
  render_image: { name: "渲染图片", icon: FileImage, group: "发送", hint: "将整段文本交给 HTTP 服务生成图片" },
  locate: { name: "局部定位", icon: ListFilter, group: "范围与流程", hint: "让后续动作只作用于匹配范围" },
  whole: { name: "回到全文", icon: Maximize, group: "范围与流程", hint: "结束局部操作，对整段文本继续执行" },
  guard: { name: "条件分支", icon: CaseSensitive, group: "范围与流程", hint: "比较字数、数字、日期或正则，再跳转或结束" },
  halt: { name: "结束本条规则", icon: CircleStop, group: "范围与流程", hint: "保留当前结果并继续下一条规则" },
  translate_stub: { name: "翻译占位", icon: ArrowDownToLine, group: "其他", hint: "旧版占位动作，仅添加翻译前缀" },
  noop: { name: "不做修改", icon: MessageSquareText, group: "其他", hint: "保留原文，可作为跳转目标" },
}
export function available(target: Target, id: string) {
  const action = actions[id]
  return action?.group === "文本" || id === "halt" || id === "noop" ||
    (target === "llm_request" ? ["inject", "locate", "whole"].includes(id) : action && id !== "inject")
}

export const actionName = (id: string) => actions[id]?.name ?? id

export const comparison = { gt: "大于", gte: "大于等于", lt: "小于", lte: "小于等于", eq: "等于", ne: "不等于" }
export const guardNames: Record<string, string> = {
  ...Object.fromEntries(["length", "number"].flatMap(kind =>
    Object.entries(comparison).map(([id, label]) => [`${kind}_${id}`, (kind === "length" ? "字数" : "数字") + label]))),
  date_before_at: "日期早于", date_after_at: "日期不早于", date_within_days: "日期在最近几天内",
  date_outside_days: "日期早于最近几天", regex_search: "包含正则匹配", regex_match: "全文匹配正则",
  "": "始终成立",
}
export const matchTypes = { simple: "指定文字", regex: "正则表达式", anchor_slice: "两个标记之间", marker: "标记本身" }

function short(raw: unknown) {
  const text = String(raw ?? "").replaceAll("\n", " ↵ ")
  return text.length > 54 ? text.slice(0, 53) + "…" : text
}

function option(opts: Record<string, string>, id: unknown) {
  return opts[String(id)] ?? ""
}

export function mergeLabel(mode: unknown, blankLines: unknown) {
  const label = option(mergeModes, mode ?? "newline")
  return (mode ?? "newline") === "newline" && Number(blankLines) > 0 ? `${label} · 空 ${blankLines} 行` : label
}

export function summary({ id, config: c }: Step): string {
  switch (id) {
    case "inject": return `${option(positions, c.position)} · ${c.schedule === "daily" ? "每日一次" : "每次请求"}`
    case "trim": return option(trimModes, c.mode ?? "both")
    case "prepend": return short(c.prefix)
    case "append": return short(c.text)
    case "template": return short(c.template)
    case "replace": return c.from ? `${short(c.from)} → ${short(c.to) || "删除"}` : "尚未填写查找内容"
    case "delete": return short(c.from)
    case "locate": {
      const matcher = (c.matcher ?? {}) as Record<string, unknown>
      return option(matchTypes, matcher.type) + " · " + (short(matcher.value ?? matcher.pattern ?? matcher.literal) || "匹配区域")
    }
    case "marker": return `${option(markerModes, c.action ?? "split")} · ${short(c.literal)}`
    case "split": return option(splitModes, c.mode ?? "paragraph") + (c.mode === "length" ? ` · ${c.size} 字` : "")
    case "merge": {
      const count = countConditions(c.end_conditions as Condition | undefined)
      return `${mergeLabel(c.mode, c.blank_lines)} · 最多 ${c.seconds ?? 3} 秒` + (count ? ` · ${count} 个结束条件` : "")
    }
    case "render_image": return short(c.url)
    case "guard": return `${guardNames[String(c.op ?? "")] ?? ""} ${short(c.value ?? c.at ?? c.days ?? c.pattern)}`
    case "review_llm": case "translate_llm": return short(c.prompt ?? c.instruction) || "使用插件默认提示词"
    default: return actions[id]?.hint ?? "无法识别的动作"
  }
}


export function moveConflicts(rule: Rule, target: Target) {
  const issues: string[] = []
  const check = (condition: Condition | undefined, title: string) => {
    if (!condition) return
    if ("items" in condition) {
      for (const item of condition.items) check(item, title)
      return
    }
    if (target === "llm_request" && condition.field === "source") issues.push(title + "用到了消息来源")
    if (target === "outbound" && ["prompt", "system_prompt"].includes(condition.field)) {
      issues.push(title + "用到了请求字段")
    }
  }
  check(rule.conditions, "生效条件")
  rule.pipeline.forEach((step, i) => {
    const label = "动作 " + (i + 1) + "「" + actionName(step.id) + "」"
    if (!available(target, step.id)) issues.push(label + "仅适用于当前分类")
    else if (target === "outbound") {
      if (step.config.field === "system_prompt") issues.push(label + "正在改写系统提示词")
      if (/\{\{\s*(prompt|user_message|system_prompt)\s*\}\}/.test(String(step.config.template ?? ""))) {
        issues.push(label + "含有请求专用变量")
      }
    }
    check(step.conditions, label + "的条件")
  })
  return [...new Set(issues)]
}
