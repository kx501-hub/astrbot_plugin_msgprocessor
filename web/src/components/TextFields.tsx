import { useRef } from "react"
import { Braces } from "lucide-react"
import type { Config, Step, Target } from "../types"
import { positions, trimModes } from "../types"
import { CheckField, Field, NumberField, Select } from "./Controls"

export interface EditorProps {
  step: Step
  target: Target
  patch: (data: Config) => void
  local?: boolean
}

function Template({ step, target, patch }: EditorProps) {
  const area = useRef<HTMLTextAreaElement>(null)
  const text = String(step.config.template ?? "")
  const dynamic = target === "llm_request"
    ? ["prompt", "system_prompt", "content", "user", "id", "user_message", ...(step.id === "inject" ? [] : ["match", "group1", "group2"])]
    : ["match", "group1", "group2"]
  const variables = ["text", "original", ...dynamic, "date", "time", "datetime", "weekday", "user_nickname", "user_id",
    "group_id", "session_id", "platform", "platform_id", "self_id", "incoming", "umo", "chat", "source"]
  const insert = (name: string) => {
    const start = area.current?.selectionStart ?? text.length
    const end = area.current?.selectionEnd ?? start
    const token = `{{${name}}}`
    patch({ template: text.slice(0, start) + token + text.slice(end) })
    requestAnimationFrame(() => {
      area.current?.focus()
      area.current?.setSelectionRange(start + token.length, start + token.length)
    })
  }
  return <div className="template-field full">
    <Field label={step.id === "inject" ? "注入内容" : "文本模板"}>
      <textarea rows={4} ref={area} placeholder="输入内容，或点击下方变量插入" value={text}
        onChange={e => patch({ template: e.target.value })} />
    </Field>
    <details className="variable-picker">
      <summary><Braces size={14} />插入变量</summary>
      <div className="variable-list">
        {variables.map(name => <button type="button" className="chip" onClick={() => insert(name)} key={name}>
          {`{{${name}}}`}
        </button>)}
      </div>
      <small>{target === "llm_request"
        ? "text 是当前操作的文本，prompt 是用户消息。user、id、content 已做 XML 转义，其他变量保留原文。"
        : "text 是当前文本，original 是原始文本。局部定位可用 match 读取匹配内容，group1、group2 等读取正则分组。"} 未知变量会替换为空。</small>
    </details>
  </div>
}

export default function TextFields(props: EditorProps) {
  const { step, patch, target } = props
  const { id, config: c } = step
  if (id === "inject") return <>
    <Field label="注入位置">
      <Select label="注入位置" options={positions} value={String(c.position ?? "system_end")}
        onChange={position => patch({ position, ephemeral: false })} />
    </Field>
    <Field label="执行频率">
      <Select label="执行频率" options={{ always: "每次请求", daily: "每个对话每日一次" }}
        value={String(c.schedule ?? "always")} onChange={schedule => patch({ schedule })} />
    </Field>
    <Template {...props} />
    {c.position === "message_end" &&
      <CheckField checked={!!c.ephemeral} onChange={ephemeral => patch({ ephemeral })}>仅本轮有效，不保留到历史</CheckField>}
    {c.position === "message_replace" && <small className="full">遇到空消息或已有 &lt;msg&gt; 包装时会跳过。需要直接覆盖可用「套用模板」。</small>}
    {c.schedule === "daily" && <small className="full">每个动作独立计次。系统提示词只在注入的这次请求中生效。</small>}
  </>
  return <>
    {target === "llm_request" && !props.local && <Field label="改写对象" full>
      <Select label="改写对象" value={String(c.field ?? "prompt")} options={{ prompt: "用户消息", system_prompt: "系统提示词" }}
        onChange={field => patch({ field })} />
    </Field>}
    {id === "template" && <Template {...props} />}
    {id === "trim" && <Field label="清理方式" full>
      <Select label="清理方式" options={trimModes} value={String(c.mode ?? "both")} onChange={mode => patch({ mode })} />
    </Field>}
    {(id === "delete" || id === "replace") && <Field label={c.regex ? "正则表达式" : "查找内容"} full={id === "delete"}>
      <textarea className={c.regex ? "code" : ""} rows={2} value={String(c.from ?? "")}
        placeholder={c.regex ? "例：^回复[：:]\\s*" : "要查找的文字"} onChange={e => patch({ from: e.target.value })} />
    </Field>}
    {id === "replace" && <>
      <Field label="替换为">
        <textarea rows={2} value={String(c.to ?? "")} placeholder="留空即删除" onChange={e => patch({ to: e.target.value })} />
      </Field>
      <div className="checks full">
        <CheckField checked={!!c.regex} onChange={regex => patch({ regex })}>使用正则</CheckField>
        {!c.regex && <CheckField checked={!!c.ignore_case}
          onChange={ignore_case => patch({ ignore_case })}>忽略大小写</CheckField>}
        <label className="inline-num">最多替换
          <NumberField label="最多替换次数" min={0} value={Number(c.count ?? 0)} onChange={count => patch({ count })} /> 次
          <small>0 为全部</small>
        </label>
      </div>
      {!!c.regex && <Field label="正则选项" full hint={"用逗号分隔，例如 I,M,S。替换可用 \\1 或 \\g<名称> 引用分组。"}>
        <input value={String(c.regex_flags ?? "")} placeholder="I 忽略大小写，M 多行，S 含换行"
          onChange={e => patch({ regex_flags: e.target.value })} />
      </Field>}
    </>}
    {["append", "prepend", "translate_stub"].includes(id) && <Field label={id === "append" ? "后缀" : "前缀"}
      full hint={"支持 \\n 换行和 \\t 制表符。需要插入变量时可用「套用模板」。"}>
      <textarea rows={2} value={String(c[id === "append" ? "text" : "prefix"] ?? "")}
        onChange={e => patch({ [id === "append" ? "text" : "prefix"]: e.target.value })} />
    </Field>}
  </>
}
