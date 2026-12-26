import samples from "../../sample_rules.json"
import { normalize } from "./types"
import type { Preview, RulesDocument, Target } from "./types"

interface PluginPageBridge {
  ready(): Promise<unknown>
  apiGet<T>(endpoint: string): Promise<T>
  apiPost<T>(endpoint: string, body: unknown): Promise<T>
}

declare global {
  interface Window {
    AstrBotPluginPage?: PluginPageBridge
  }
}

export const templates = normalize(samples as RulesDocument).rules
export const standalone = import.meta.env.DEV && !window.AstrBotPluginPage

async function bridge(): Promise<PluginPageBridge> {
  const page = window.AstrBotPluginPage
  if (!page) throw new Error("请从 AstrBot 插件详情页打开规则配置。")
  await page.ready()
  return page
}

export async function fetchRules() {
  if (standalone) return normalize(structuredClone(samples) as RulesDocument)
  const doc = await (await bridge()).apiGet<RulesDocument>("rules")
  return normalize(doc)
}

export async function saveRules(doc: RulesDocument) {
  return (await bridge()).apiPost<{ revision: string }>("rules/save", doc)
}

export async function processMessage(input: {
  message: string
  rules: RulesDocument
  rule_ids?: string[]
  target: Target
  system_prompt: string
  context: Record<string, string>
  daily_dates: Record<string, string>
  now?: string
}) {
  return (await bridge()).apiPost<Preview>("process", input)
}

export function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : String(error)
}
