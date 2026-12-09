import {useEffect, useState} from 'react'

export const blocks = ['Receitas', 'Empenhos', 'Liquidações', 'Pagamentos', 'Restos a Pagar'] as const
export type Block = typeof blocks[number]
export type Source = 'audesp' | 'siconfi' | 'erp'
export type View = 'msc' | 'msce' | 'rreo' | 'dca'
export type Scope = {municipio: string; slug: string; exercicio: number; nome: string}
export type Lot = {id: number; fonte: Source; conjunto: string; mes: number; origem: string; rotulo: string; criado: string; ativo: number}
export type Job = {status: string; total: number; concluidos: number; falhas: number; conflito: boolean; logs: string[]}
export type Row = Record<string, string | number | null | string[] | Record<string, unknown>>
export type Report = {linhas: Row[]; quantidade: number; totais?: Record<string, number>; opcoes?: Record<string, string[]>; grafico?: Record<string, number>}
export type Preview = {arquivo: string; colunas: string[]; amostra: Record<string, unknown>[]; registros: number}

export const months = ['Jan', 'Fev', 'Mar', 'Abr', 'Mai', 'Jun', 'Jul', 'Ago', 'Set', 'Out', 'Nov', 'Dez']
export const viewLabels: Record<View, string> = {msc: 'Mensal · MSC', msce: 'Encerramento · MSCE', rreo: 'Bimestral · RREO', dca: 'Anual · DCA'}

export function periods(view: View) {
  return view === 'rreo' ? ['1º bim.', '2º bim.', '3º bim.', '4º bim.', '5º bim.', '6º bim.'] :
    view === 'dca' ? ['Anual'] : view === 'msce' ? ['Encerramento'] : months
}

const currency = new Intl.NumberFormat('pt-BR', {style: 'currency', currency: 'BRL'})
export function money(cents: unknown) {
  return typeof cents === 'number' ? currency.format(cents / 100) : '—'
}

export function periodTotal(values: Record<string, number>, view: View, block: Block) {
  const entries = Object.entries(values)
  if (!entries.length) return undefined
  if (view === 'rreo' && block === 'Restos a Pagar') return values[Math.max(...Object.keys(values).map(Number))]
  return entries.reduce((sum, [, value]) => sum + value, 0)
}

export function params(scope: Scope, extra: Record<string, string | number | boolean> = {}) {
  return new URLSearchParams(Object.entries({...scope, ...extra}).map(([key, value]) => [key, String(value)])).toString()
}

export async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options)
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}))
    const detail = payload.detail
    throw new Error(typeof detail === 'string' ? detail : Array.isArray(detail) ?
      detail.map(item => item.msg).join(' · ') : 'Falha na comunicação com o serviço local.')
  }
  return response.json()
}

export function useData<T>(url: string, revision: number) {
  const [result, setResult] = useState<{url: string; revision: number; data?: T; error?: string}>()
  useEffect(() => {
    if (!url) return
    const controller = new AbortController()
    request<T>(url, {signal: controller.signal})
      .then(data => setResult({url, revision, data}))
      .catch(error => {
        if (!controller.signal.aborted) setResult({url, revision, error: error.message})
      })
    return () => controller.abort()
  }, [url, revision])
  const current = result?.url === url && result.revision === revision ? result : undefined
  return {data: current?.data, error: current?.error, loading: Boolean(url && !current)}
}
