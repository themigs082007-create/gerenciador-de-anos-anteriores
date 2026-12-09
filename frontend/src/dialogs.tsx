import {useEffect, useRef, useState, type FormEvent, type ReactNode} from 'react'
import {CloudDownload, FileUp, X} from 'lucide-react'
import {months, request, useData, type Preview, type Scope, type Source, type View} from './api'

export function Dialog({title, close, children}: {title: string; close: () => void; children: ReactNode}) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => { dialog.current?.showModal() }, [])
  return <dialog ref={dialog} aria-label={title} onCancel={event => {event.preventDefault(); close()}}>
    <div className="dialog-heading"><h2>{title}</h2><button className="icon-button" onClick={close} aria-label="Fechar"><X size={19}/></button></div>
    {children}
  </dialog>
}

export function PolicyField({value, change}: {value: string; change: (policy: string) => void}) {
  return <label>Se já houver dados para o período
    <select value={value} onChange={event => change(event.target.value)}>
      <option value="ask">Avisar sobre o conflito</option>
      <option value="replace">Substituir lote ativo</option>
      <option value="keep">Manter versões separadas</option>
    </select>
  </label>
}

export function SyncDialog({source, view, scope, close, start}: {
  source: Exclude<Source, 'erp'>; view: View; scope: Scope; close: () => void; start: (id: string) => void
}) {
  const [selected, setSelected] = useState(months.map((_, index) => index + 1))
  const [policy, setPolicy] = useState('ask')
  const [force, setForce] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const fixedPeriod = source === 'siconfi' && (view === 'dca' || view === 'msce')
  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const result = await request<{id: string}>('/api/sync', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({...scope, fonte: source, visao: view, periodos: selected, politica: policy, forcar: force})
      })
      start(result.id)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return <Dialog title="Sincronizar dados oficiais" close={close}>
    <form className="dialog-body" onSubmit={submit}>
      <p>{scope.nome} · {scope.exercicio} · {source.toUpperCase()}</p>
      {!fixedPeriod && <fieldset><legend>Meses de referência</legend>
        <div className="row gap"><button type="button" className="button small" onClick={() => setSelected(months.map((_, index) => index + 1))}>Ano todo</button>
          <button type="button" className="button small" onClick={() => setSelected([])}>Limpar seleção</button></div>
        <div className="month-checks">{months.map((month, index) => <label className="check" key={month}>
          <input type="checkbox" checked={selected.includes(index + 1)} onChange={event => setSelected(current =>
            event.target.checked ? [...current, index + 1] : current.filter(value => value !== index + 1))}/>{month}
        </label>)}</div>
      </fieldset>}
      <PolicyField value={policy} change={setPolicy}/>
      <label className="check"><input type="checkbox" checked={force} onChange={event => setForce(event.target.checked)}/> Consultar a API mesmo com cache recente</label>
      {error && <p className="alert error" role="alert">{error}</p>}
      <button className="button primary align-end" disabled={busy || !selected.length}><CloudDownload size={17}/>{busy ? 'Iniciando…' : 'Iniciar sincronização'}</button>
    </form>
  </Dialog>
}

const fieldLabels = {mes: 'Data ou mês', bloco: 'Tipo / bloco', valor: 'Valor', fornecedor: 'Beneficiário / credor / fornecedor',
  documento: 'Nº do empenho / documento', codigo: 'Código / classificação', descricao: 'Descrição', evento: 'Evento / sinal',
  orgao: 'Órgão', identificador: 'CPF / CNPJ'}
const erpDatasets = {receitas: 'Receitas', empenhos: 'Empenhos', liquidacoes: 'Liquidações', pagamentos: 'Pagamentos',
  restos: 'Restos a Pagar', geral: 'Geral · blocos mistos'}
type Profile = Record<keyof typeof fieldLabels, string>

export function ImportDialog({source, view, scope, close, done}: {
  source: Source; view: View; scope: Scope; close: () => void; done: (message: string) => void
}) {
  const [file, setFile] = useState<File>()
  const [docs, setDocs] = useState<Preview[]>([])
  const [dataset, setDataset] = useState(source === 'audesp' ? 'receitas' : source === 'erp' ? 'receitas' : view)
  const [month, setMonth] = useState('')
  const [policy, setPolicy] = useState('ask')
  const [profile, setProfile] = useState<Partial<Profile>>({})
  const [name, setName] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const {data: profiles} = useData<Record<string, Profile>>(source === 'erp' ? '/api/perfis?conjunto=' + dataset : '', 0)
  async function inspect(next?: File) {
    setFile(next)
    setDocs([])
    setProfile({})
    setError('')
    if (!next) return
    const payload = new FormData()
    payload.set('fonte', source)
    payload.set('arquivo', next)
    setBusy(true)
    try {
      const result = await request<Preview[]>('/api/importar/preview', {method: 'POST', body: payload})
      setDocs(result)
      if (source === 'erp') {
        const aliases = {mes: ['data', 'data_emissao', 'data_pagamento', 'competencia', 'mes', 'periodo'], bloco: ['bloco', 'tipo', 'tipo_bloco'],
          codigo: ['codigo', 'codigo_classificacao', 'classificacao'], descricao: ['descricao', 'descricao_classificacao', 'historico'],
          valor: ['valor', 'valor_liquido', 'saldo'], fornecedor: ['fornecedor', 'beneficiario', 'credor', 'nome_do_credor'],
          documento: ['nr_empenho', 'numero_empenho', 'documento', 'empenho'], evento: ['evento', 'sinal'],
          orgao: ['orgao', 'unidade'], identificador: ['cpf_cnpj', 'cnpj', 'cpf', 'id_fornecedor']}
        const normalize = (value: string) => value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim().replace(/\W+/g, '_')
        setProfile(Object.fromEntries(Object.entries(aliases).map(([field, options]) =>
          [field, result[0].colunas.find(column => options.includes(normalize(column))) || ''])))
      }
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }
  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!file) return
    const payload = new FormData()
    const fields = {...scope, fonte: source, conjunto: dataset, politica: policy, colunas: JSON.stringify(profile), perfil: name}
    Object.entries(fields).forEach(([key, value]) => payload.set(key, String(value)))
    if (month) payload.set('mes', month)
    payload.set('arquivo', file)
    setBusy(true)
    setError('')
    try {
      const result = await request<{lotes: number[]; avisos: string[]}>('/api/importar', {method: 'POST', body: payload})
      done(`${result.lotes.length} lote(s) importado(s). ${result.avisos.join(' · ')}`)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return <Dialog title={source === 'erp' ? 'Importar base do sistema interno' : `Importar arquivo ${source.toUpperCase()}`} close={close}>
    <form className="dialog-body" onSubmit={submit}>
      <label>Arquivo<input type="file" disabled={busy} accept={source === 'erp' ? '.csv,.xls,.xlsx,.zip' : source === 'audesp' ? '.csv,.zip' : '.csv'}
        onChange={event => void inspect(event.target.files?.[0])} required/></label>
      {source === 'erp' && <label>Conjunto de destino<select value={dataset} onChange={event => {setDataset(event.target.value); setName('')}}>
        {Object.entries(erpDatasets).map(([value, label]) => <option value={value} key={value}>{label}</option>)}
      </select></label>}
      {source === 'audesp' && <label>Conjunto do arquivo<select value={dataset} onChange={event => setDataset(event.target.value)}>
        <option value="receitas">Receita detalhada</option><option value="despesas">Despesa detalhada</option><option value="restos">Restos a Pagar</option>
      </select></label>}
      {source !== 'erp' && dataset !== 'dca' && <label>Período para arquivos sem coluna de referência
        <select value={month} onChange={event => setMonth(event.target.value)}><option value="">Usar a coluna do arquivo</option>
          {(dataset === 'rreo' ? months.slice(0, 6).map((_, n) => `${n + 1}º bimestre`) : months).map((item, index) =>
            <option key={item} value={index + 1}>{item}</option>)}</select>
      </label>}
      {docs.map(doc => <details className="preview" key={doc.arquivo} open={docs.length === 1}>
        <summary>{doc.arquivo} · {doc.registros.toLocaleString('pt-BR')} registros</summary>
        <div className="table-scroll"><table><thead><tr>{doc.colunas.map(col => <th key={col}>{col}</th>)}</tr></thead>
          <tbody>{doc.amostra.map((row, index) => <tr key={index}>{doc.colunas.map(col => <td key={col}>{String(row[col] ?? '—')}</td>)}</tr>)}</tbody>
        </table></div>
      </details>)}
      {source === 'erp' && docs.length > 0 && <fieldset><legend>Mapeamento de colunas</legend>
        {profiles && Object.keys(profiles).length > 0 && <label>Reutilizar perfil<select key={dataset} defaultValue="" onChange={event => setProfile(profiles[event.target.value] || {})}>
          <option value="">Selecione</option>{Object.keys(profiles).map(item => <option key={item}>{item}</option>)}
        </select></label>}
        <div className="field-grid">{(Object.keys(fieldLabels) as (keyof Profile)[]).filter(field => field !== 'bloco' || dataset === 'geral').map(field => <label key={field}>
          {fieldLabels[field]}<select required={['mes', 'valor', 'bloco'].includes(field)} value={profile[field] || ''} onChange={event => setProfile(current => ({...current, [field]: event.target.value}))}>
            <option value="">Selecione</option>{docs[0].colunas.map(col => <option key={col}>{col}</option>)}
          </select></label>)}</div>
        <label>Salvar perfil com o nome<input value={name} onChange={event => setName(event.target.value)} placeholder="Opcional" maxLength={100}/></label>
      </fieldset>}
      <PolicyField value={policy} change={setPolicy}/>
      {error && <p className="alert error" role="alert">{error}</p>}
      <button className="button primary align-end" disabled={busy || !docs.length}><FileUp size={17}/>{busy ? 'Processando…' : 'Confirmar importação'}</button>
    </form>
  </Dialog>
}
