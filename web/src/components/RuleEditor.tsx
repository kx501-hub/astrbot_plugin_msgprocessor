import { useState } from "react"
import {
  ArrowLeftRight, ChevronDown, Copy, Filter, Gauge, List, MoreHorizontal, Pencil, Settings2, Trash2,
} from "lucide-react"
import { targetNames, titleOf } from "../types"
import type { Rule } from "../types"
import { CheckField, Field, IconButton, NumberField, Switch } from "./Controls"
import Conditions from "./Conditions"
import PipelineEditor from "./PipelineEditor"

interface Props {
  rule: Rule
  update: (patch: Partial<Rule>) => void
  move: () => void
  copy: () => void
  remove: () => void
  list: () => void
}

export default function RuleEditor({ rule, update, copy, move, remove, list }: Props) {
  const [showSettings, setSettings] = useState(false)
  const [menu, setMenu] = useState(false)
  const request = rule.target === "llm_request"
  const limits = rule.limits ?? {}
  return <main className="editor" key={rule.id}>
    <div className="editor-inner">
      <section className="rule-heading">
        <div className="breadcrumb">
          <button type="button" className="open-list" onClick={list}><List size={15} />规则列表</button>
          <span>{targetNames[rule.target]}</span>
          <span className="crumb-sep">/</span>
          <span>编辑规则</span>
        </div>
        <div className="heading-row">
          <label className="rule-name">
            <input aria-label="规则名称" placeholder="填写规则名称" value={titleOf(rule)}
              onChange={e => update({ name: e.target.value })} />
            <Pencil size={14} />
          </label>
          <div className="heading-actions">
            <span className="enabled-label">{rule.enabled ? "已启用" : "已停用"}</span>
            <Switch label="启用当前规则" checked={rule.enabled} onChange={enabled => update({ enabled })} />
            <div className="menu-area" onBlur={e => {
              if (!e.currentTarget.contains(e.relatedTarget)) setMenu(false)
            }} onKeyDown={e => { if (e.key === "Escape") setMenu(false) }}>
              <IconButton label="规则操作" aria-expanded={menu} onClick={() => setMenu(!menu)}><MoreHorizontal size={18} /></IconButton>
              {menu && <div className="menu-popup">
                <button onClick={() => { setMenu(false); copy() }}><Copy />复制规则</button>
                <button onClick={() => { setMenu(false); move() }}><ArrowLeftRight />移动到另一分类</button>
                <button className="danger-text" onClick={() => { setMenu(false); remove() }}><Trash2 />删除规则</button>
              </div>}
            </div>
          </div>
        </div>
        <div className="rule-parameters">
          <label className="priority"><Gauge size={15} />优先级
            <NumberField label="优先级" value={rule.priority} onChange={priority => update({ priority })} />
          </label>
          <small>数值大的先执行</small>
          <span className="separator" />
          <CheckField checked={!!rule.stop} onChange={stop => update({ stop })}>命中后停止后续规则</CheckField>
          <button className="text-btn subtle more-settings" aria-expanded={showSettings} onClick={() => setSettings(!showSettings)}>
            <Settings2 />更多设置<ChevronDown className="chevron" />
          </button>
        </div>
        {showSettings && <div className="form-grid advanced">
          <Field label="字数上限" hint="超过上限时跳过此规则，0 为不限。">
            <NumberField label="字数上限" min={0} value={limits.max_message_length ?? 0}
              onChange={max_message_length => update({ limits: { ...limits, max_message_length } })} />
          </Field>
          <Field label="每次定位最多匹配" hint="0 为不限，按文字出现顺序匹配。">
            <NumberField label="每次定位最多匹配" min={0} value={limits.max_matches ?? 0}
              onChange={max_matches => update({ limits: { ...limits, max_matches } })} />
          </Field>
          {request && <CheckField checked={!!rule.defer_daily} onChange={defer_daily => update({ defer_daily })}>
            每日注入统一放到最后（旧版顺序）
          </CheckField>}
          <small className="full rule-id">规则标识 <code>{rule.id}</code> · 同优先级按标识排序，改名不改变执行顺序。</small>
        </div>}
        {request && rule.defer_daily && !showSettings && <small>此规则沿用旧版顺序，每日注入统一在最后执行。</small>}
      </section>
      <section className="editor-section conditions">
        <div className="section-title"><h2><Filter />生效条件</h2></div>
        <Conditions target={rule.target} value={rule.conditions} onChange={conditions => update({ conditions })} />
      </section>
      <PipelineEditor rule={rule} change={pipeline => update({ pipeline })} />
    </div>
  </main>
}
