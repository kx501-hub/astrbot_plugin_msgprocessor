import { actionName, guardNames, matchTypes } from "../catalog"
import { scopeIds } from "../types"
import type { Step, Config } from "../types"
import { CheckField, Field, NumberField, Select } from "./Controls"
import type { EditorProps } from "./TextFields"

const flagHint = "I 忽略大小写，M 多行，S 包含换行，多个选项用逗号分隔。"
const flagNames = (text: string) => text.split(",").map(s => s.trim()).filter(Boolean)
const truth = (v: unknown) => ["yes", "true", "1"].includes(String(v).toLowerCase())

function Location({ step, patch, target }: EditorProps) {
  const matcher = (step.config.matcher ?? {}) as Config
  const region = (step.config.region ?? {}) as Config
  const type = String(matcher.type ?? "regex")
  const set = (data: Config) => patch({ matcher: { ...matcher, ...data } })
  const changeType = (type: string) => {
    const defaults: Record<string, Config> = {
      simple: { op: "contains", value: "" }, regex: { pattern: "" }, marker: { literal: "---" },
      anchor_slice: { start: { literal: "【" }, end: { literal: "】" } },
    }
    patch({ matcher: { type, ...defaults[type] }, region: { kind: "match" } })
  }
  return <>
    {target === "llm_request" && <Field label="改写对象" full>
      <Select label="改写对象" options={{ prompt: "用户消息", system_prompt: "系统提示词" }}
        value={String(step.config.field ?? "prompt")} onChange={field => patch({ field })} />
    </Field>}
    <Field label="定位方式" full>
      <Select label="定位方式" value={type} options={matchTypes} onChange={changeType} />
    </Field>
    {type === "simple" && <>
      <Field label="匹配方式">
        <Select label="匹配方式" value={String(matcher.op ?? "contains")} options={{
          contains: "包含", startswith: "开头是", endswith: "结尾是", equals: "全文等于", not_contains: "不包含时选中全文",
        }} onChange={op => set({ op })} />
      </Field>
      <Field label="定位文字"><input value={String(matcher.value ?? "")} onChange={e => set({ value: e.target.value })} /></Field>
      <CheckField checked={!!matcher.ignore_case} onChange={ignore_case => set({ ignore_case })}>忽略大小写</CheckField>
    </>}
    {type === "marker" && <Field label="标记" full hint={"支持 \\n 和 \\t 转义。"}>
      <input value={String(matcher.literal ?? "")} onChange={e => set({ literal: e.target.value })} />
    </Field>}
    {type === "regex" && <>
      <Field label="正则表达式" full><textarea className="code" rows={2} value={String(matcher.pattern ?? "")}
        onChange={e => set({ pattern: e.target.value })} /></Field>
      <Field label="选中范围">
        <Select label="选中范围" value={region.kind === "group" ? region.name != null ? "named" : "index" : "match"}
          options={{ match: "完整匹配", index: "指定分组编号", named: "指定分组名称" }}
          onChange={kind => patch({ region: kind === "match" ? { kind } :
            kind === "named" ? { kind: "group", name: "" } : { kind: "group", index: 1 } })} />
      </Field>
      {region.kind === "group" && (region.name != null ? <Field label="分组名称">
        <input value={String(region.name)} onChange={e => patch({ region: { kind: "group", name: e.target.value } })} />
      </Field> : <Field label="分组编号">
        <NumberField label="分组编号" min={0} value={Number(region.index ?? 1)}
          onChange={index => patch({ region: { kind: "group", index } })} />
      </Field>)}
      <Field label="正则选项" full hint={flagHint}>
        <input value={String(matcher.flags ?? "")}
          onChange={e => set({ flags: e.target.value.split(",") })} onBlur={e => set({ flags: flagNames(e.target.value) })} />
      </Field>
    </>}
    {type === "anchor_slice" && (["start", "end"] as const).map(side => {
      const edge = matcher[side] as Config | undefined
      const skip = `ignore_${side}_anchor_line`
      const ignore = Boolean(matcher[skip] ?? matcher.ignore_anchor_line)
      const title = side === "start" ? "起始标记" : "结束标记"
      const update = (values: Config) => set({ [side]: { ...edge, ...values } })
      return <div className="edge-fields" key={side}>
        <CheckField checked={!!edge} onChange={enabled => set({ [side]: enabled ? { literal: "" } : undefined })}>{title}</CheckField>
        {edge ? <>
          <input value={String(edge.literal ?? "")} placeholder={title} aria-label={title}
            onChange={e => update({ literal: e.target.value })} />
          <label className="inline-num">第 <NumberField label="第几次出现" value={Number(edge.occurrence ?? 0) + 1} min={1}
            onChange={value => update({ occurrence: Math.max(0, value - 1) })} /> 次出现</label>
          <CheckField checked={ignore} onChange={v => set({ [skip]: v })}>跳过标记所在行</CheckField>
          {!ignore && <CheckField checked={!!edge.inclusive} onChange={inclusive => update({ inclusive })}>包含标记</CheckField>}
        </> : <small>{side === "start" ? "从开头开始" : "直到结尾"}</small>}
      </div>
    })}
    <small className="full">后续动作只对匹配区域生效，直到下一个范围{target === "llm_request" && "或注入动作"}。未匹配会跳过整组动作。</small>
  </>
}

export default function FlowFields(props: EditorProps & { pipeline: Step[] }) {
  const { step, patch, pipeline } = props
  const cfg = step.config
  if (step.id === "locate") return <Location {...props} />
  const op = String(cfg.op ?? "")
  const options: Record<string, string> = { "": "选择后续动作" }
  for (let i = pipeline.indexOf(step) + 1; i < pipeline.length; i++) {
    const next = pipeline[i]
    if (scopeIds.includes(next.id)) break
    options[next.label] = `${i + 1} · ${actionName(next.id)}`
  }
  const isDate = op.startsWith("date_")
  return <>
    <Field label="判断方式">
      <Select label="判断方式" value={op} options={guardNames} onChange={op => patch({ op })} />
    </Field>
    {op.endsWith("_days") && <Field label="天数">
      <NumberField label="天数" min={0} value={Number(cfg.days ?? 7)} onChange={days => patch({ days })} />
    </Field>}
    {op.endsWith("_at") && <Field label="比较日期">
      <input placeholder="2026-01-01" value={String(cfg.at ?? cfg.anchor ?? cfg.value ?? "")} onChange={e => patch({ at: e.target.value })} />
    </Field>}
    {(op.startsWith("length") || op.startsWith("number")) && <Field label="比较值">
      <input type="number" value={String(cfg.value ?? 0)} onChange={e => patch({ value: e.target.value })} />
    </Field>}
    {op.startsWith("length") && <CheckField checked={cfg.count === "chars_no_ws"}
      onChange={v => patch({ count: v ? "chars_no_ws" : "chars" })}>忽略空白字符</CheckField>}
    {isDate && <Field label="日期格式">
      <input value={String(cfg.format ?? cfg.date_format ?? "%Y-%m-%d")} onChange={e => patch({ format: e.target.value })} />
    </Field>}
    {op && !op.startsWith("length") && <>
      <Field label={op.startsWith("regex") ? "正则表达式" : "提取正则（可选）"}>
        <input value={String(op.startsWith("regex") ? cfg.pattern ?? cfg.regex ?? "" : cfg.regex ?? cfg.date_regex ?? "")}
          onChange={e => patch({ [op.startsWith("regex") ? "pattern" : "regex"]: e.target.value })} />
      </Field>
      <Field label="正则选项" hint={flagHint}>
        <input value={String(cfg.regex_flags ?? "")} onChange={e => patch({ regex_flags: e.target.value })} />
      </Field>
      {(() => {
        const missing = isDate ? "if_no_date" : op.startsWith("number") ? "if_missing" : "if_no_match"
        return <CheckField checked={truth(cfg[missing])} onChange={v => patch({ [missing]: v })}>未匹配到内容也视为成立</CheckField>
      })()}
    </>}
    <div className="branch-fields full">
      {(["when_true", "when_false"] as const).map(outcome => {
        const name = outcome === "when_true" ? "满足时" : "不满足时"
        const destination = `${outcome}_goto`
        const selected = String(cfg[destination] ?? "")
        return <div key={outcome}>
          <Field label={name}>
            <Select label={name} value={String(cfg[outcome] ?? "pass")}
              options={{ pass: "继续执行", goto: "跳转到…", halt: "结束本条规则", block: "拦截当前段" }}
              onChange={v => patch({ [outcome]: v })} />
          </Field>
          {cfg[outcome] === "goto" && <>
            <Select label="跳转目标" value={selected} options={options} onChange={v => patch({ [destination]: v })} />
            {!options[selected] && <small className="danger-text">原目标已删除或移出范围，请重新选择。</small>}
          </>}
        </div>
      })}
    </div>
  </>
}
