import { useEffect, useId, useRef, useState } from "react"
import type { ButtonHTMLAttributes, ReactNode } from "react"
import { Check, ChevronDown, X } from "lucide-react"

export type Options = Record<string, string>
export function OptionsList({ options }: { options: Options }) {
  return Object.entries(options).map(([id, label]) => <option key={id} value={id}>{label}</option>)
}

export function Select({ label, value, options, onChange, disabled, className, children }: {
  label: string
  value: string
  options?: Options
  onChange: (value: string) => void
  disabled?: boolean
  className?: string
  children?: ReactNode
}) {
  return <div className={`select ${className ?? ""}`}>
    <select aria-label={label} value={value} onChange={e => onChange(e.target.value)} disabled={disabled}>
      {options && <OptionsList options={options} />}{children}
    </select>
    <ChevronDown size={14} />
  </div>
}

export function IconButton({ label, className, ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return <button type="button" aria-label={label} title={label} className={`icon-btn ${className ?? ""}`} {...props} />
}

export function Switch({ checked, onChange, label }: {
  checked: boolean; onChange: (checked: boolean) => void; label: string
}) {
  return <button type="button" role="switch" aria-label={label} aria-checked={checked}
    title={checked ? "点击停用" : "点击启用"} className="switch" onClick={() => onChange(!checked)}><span /></button>
}

export function CheckField({ checked, onChange, children }: {
  checked: boolean; onChange: (checked: boolean) => void; children: ReactNode
}) {
  return <label className="check-field">
    <input type="checkbox" checked={checked} onChange={e => onChange(e.target.checked)} />
    <span className="check"><Check size={12} strokeWidth={3} /></span>{children}
  </label>
}

export function Field({ label, hint, children, full }: {
  label: string; hint?: ReactNode; children: ReactNode; full?: boolean
}) {
  return <label className={`field ${full ? "full" : ""}`}>
    <span>{label}</span>{children}{hint && <small>{hint}</small>}
  </label>
}

export function Dialog({ title, children, close, wide = false }: {
  title: string; children: ReactNode; close: () => void; wide?: boolean
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const id = useId()
  useEffect(() => {
    const node = ref.current!
    node.showModal()
    return () => node.close()
  }, [])
  return <dialog ref={ref} className={wide ? "wide-dialog" : ""} aria-labelledby={id}
    onCancel={e => { e.preventDefault(); close() }}
    onClick={e => { if (e.target === ref.current) close() }}>
    <div className="dialog-inner">
      <div className="dialog-title"><h2 id={id}>{title}</h2>
        <IconButton label="关闭" onClick={close}><X size={18} /></IconButton>
      </div>
      {children}
    </div>
  </dialog>
}

export function NumberField({ label, value, onChange, min, placeholder, max, step }: {
  label: string; value?: number; onChange: (value: number) => void; min?: number; max?: number; step?: number; placeholder?: string
}) {
  const [empty, setEmpty] = useState(false)
  return <input aria-label={label} type="number" min={min} max={max} step={step} placeholder={placeholder}
    value={empty ? "" : value ?? ""} onBlur={() => setEmpty(false)} onChange={e => {
      setEmpty(!e.target.value)
      onChange(Number(e.target.value))
    }} />
}
