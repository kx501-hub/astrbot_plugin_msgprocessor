import { markerModes, mergeModes, splitModes } from "../types"
import type { Condition } from "../types"
import Conditions from "./Conditions"
import { CheckField, Field, NumberField, Select } from "./Controls"
import type { EditorProps } from "./TextFields"

export default function SendFields({ step, patch, local }: EditorProps) {
  const { id, config: cfg } = step
  if (id === "split") return <>
    <Field label="分段方式">
      <Select label="分段方式" options={splitModes} value={String(cfg.mode ?? "paragraph")} onChange={mode => patch({ mode })} />
    </Field>
    {cfg.mode === "length" && <Field label="每段最多字数">
      <NumberField label="每段最多字数" value={Number(cfg.size ?? 500)} min={1} onChange={size => patch({ size })} />
    </Field>}
    {cfg.mode === "regex" && <Field label="分隔符正则">
      <input placeholder="例如 [。！？]+" value={String(cfg.pattern ?? "")} onChange={e => patch({ pattern: e.target.value })} />
    </Field>}
    <small className="full">每段独立执行后续动作。分隔符会被移除，最多拆成 32 段，剩余文字留在最后一段。</small>
  </>
  if (id === "marker") return <>
    <Field label="标记" hint={"支持 \\n、\\t 和 \\\\ 转义。"}>
      <input value={String(cfg.literal ?? "")} onChange={e => patch({ literal: e.target.value })} />
    </Field>
    <Field label="发现标记时">
      <Select label="发现标记时" options={markerModes} value={String(cfg.action ?? "split")} onChange={action => patch({ action })} />
    </Field>
    {(cfg.action ?? "split") === "split" && <div className="checks full">
      {Object.entries({ delete_literal: "移除标记", trim_part_start: "去掉段首换行", trim_part_end: "去掉段尾换行" })
        .map(([key, name]) => <CheckField key={key} checked={cfg[key] !== false}
          onChange={v => patch({ [key]: v })}>{name}</CheckField>)}
    </div>}
    {cfg.action === "replace" && <Field label="替换当前范围为" full>
      <textarea value={String(cfg.replacement ?? "")} onChange={e => patch({ replacement: e.target.value })} />
    </Field>}
  </>
  if (id === "render_image") return <>
    <Field label="渲染地址" full hint={"仅支持 HTTP 或 HTTPS。可在路径或查询参数里插入 {{text}}。"}>
      <input type="url" value={String(cfg.url ?? "")} placeholder="https://example.com/generate"
        onChange={e => patch({ url: e.target.value })} />
    </Field>
    <Field label="请求方式">
      <Select label="请求方式" options={{ GET: "GET", POST: "POST · JSON" }}
        value={cfg.method === "POST_JSON" ? "POST" : String(cfg.method ?? "GET")}
        onChange={method => patch({ method })} />
    </Field>
    <Field label="超时秒数">
      <NumberField label="超时秒数" min={1} value={Number(cfg.timeout_s ?? 15)} onChange={timeout_s => patch({ timeout_s })} />
    </Field>
    {String(cfg.method ?? "GET").startsWith("POST") && <Field label="JSON 请求体" full hint={'在字符串中用 "{{text}}" 传入正文。'}>
      <textarea className="code" rows={5} value={String(cfg.body_json ?? "")} onChange={e => patch({ body_json: e.target.value })} />
    </Field>}
    <small className="full">只渲染完整消息段，请使用可信服务。成功后发送图片并停止改写，失败则继续处理原文。</small>
  </>
  if (id === "merge") return <>
    <Field label="合并方式">
      <Select label="合并方式" options={mergeModes} value={String(cfg.mode ?? "newline")} onChange={mode => patch({ mode })} />
    </Field>
    <Field label="最长等待（秒）">
      <NumberField label="最长等待（秒）" value={Number(cfg.seconds ?? 3)} min={0.1} max={300} step={0.1}
        onChange={seconds => patch({ seconds })} />
    </Field>
    {(cfg.mode ?? "newline") === "newline" && <Field label="间隔空行数" full
      hint="0 表示只换行，1 表示空一行。消息交界处原有的空行不累加，正文内的空行保留。">
      <NumberField label="间隔空行数" value={Number(cfg.blank_lines ?? 0)} min={0} max={100} step={1}
        onChange={blank_lines => patch({ blank_lines })} />
    </Field>}
    <small className="full">
      从第一条命中消息开始计时，后续消息不延长等待。同一会话内最多合并 100 条。
      {cfg.mode === "forward" ? "OneBot 和 Satori 每条消息各占一条转发记录，其他平台改用换行拼接。"
        : cfg.mode === "concat" && "消息之间不添加空格或换行。"}
      {local && "局部命中后合并整条消息段。"}
    </small>
    <div className="full action-conditions merge-end">
      <strong>结束合并条件</strong>
      <Conditions compact target="outbound" value={cfg.end_conditions as Condition | undefined}
        emptyText="默认等到计时结束" onChange={end_conditions => patch({ end_conditions })} />
      <small>例如「当前文本包含 [结束]」。符合条件时，连同这一条立即发出，下一条重新计时。</small>
    </div>
  </>
  if (id === "translate_llm" || id === "review_llm") return <>
    <Field label="提示词" full hint={"用 {{text}} 指定正文位置，留空时沿用插件配置。"}>
      <textarea rows={4} value={String(cfg.prompt ?? cfg.instruction ?? "")}
        placeholder="使用插件默认提示词" onChange={e => patch({ prompt: e.target.value, instruction: undefined })} />
    </Field>
    {id === "translate_llm" && <Field label="翻译失败时的前缀" full>
      <input value={String(cfg.prefix ?? "[译]")} onChange={e => patch({ prefix: e.target.value })} />
    </Field>}
  </>
  return null
}
