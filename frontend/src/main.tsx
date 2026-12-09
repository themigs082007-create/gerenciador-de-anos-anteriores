import {lazy, Suspense, useEffect, useState, type FormEvent} from 'react'
import {createRoot} from 'react-dom/client'
import {ArrowDownToLine, ArrowLeftRight, ArrowUpRight, Building2, CalendarDays, CheckCircle2, CircleDollarSign,
  ChartNoAxesCombined, Clock3, Database, FileUp, Landmark, Layers3, Receipt, RefreshCw, Wallet} from 'lucide-react'
import {blocks, money, params, periodTotal, request, useData, viewLabels, type Block, type Job, type Lot, type Scope, type View} from './api'
import {Dialog, ImportDialog, SyncDialog} from './dialogs'
import {Comparison, Empty, LedgerTable, Matrix, type Totals} from './tables'
import './styles.css'
import type {Row} from './api'

const Analytics = lazy(() => import('./analytics').then(module => ({default: module.Analytics})))
const defaultScope: Scope = {municipio: '3548500', slug: 'santos', nome: 'Santos / SP', exercicio: 2025}
const sourceInfo = {
  audesp: {name: 'AUDESP', short: 'TCE-SP · Estadual', subtitle: 'Receitas, despesas e restos a pagar prestados ao Tribunal de Contas do Estado de São Paulo.', Icon: Landmark},
  siconfi: {name: 'SICONFI', short: 'Tesouro Nacional · Federal', subtitle: 'Execução orçamentária e entregas ao Tesouro Nacional.', Icon: Layers3},
  erp: {name: 'Sistema Contábil', short: 'Base ERP interna', subtitle: 'Importe e consulte os lançamentos do sistema contábil por bloco.', Icon: Database},
  conciliacao: {name: 'Conciliação', short: 'Sistema Contábil × AUDESP × SICONFI', subtitle: 'Compare valores por período, classificação e beneficiário.', Icon: ArrowLeftRight},
  bi: {name: 'Gráficos & BI', short: 'Evolução anual, Top 10 e BI dinâmico', subtitle: 'Analise os exercícios carregados e monte gráficos com os dados locais.', Icon: ChartNoAxesCombined}
}
type Tab = keyof typeof sourceInfo
type Panel = 'matriz' | 'lotes' | 'entregas' | 'pcasp' | Block
const icons = [CircleDollarSign, Receipt, Layers3, Wallet, Clock3]
const dateFormat = new Intl.DateTimeFormat('pt-BR', {dateStyle: 'short', timeStyle: 'short'})

function readScope() {
  try {
    return {...defaultScope, ...JSON.parse(localStorage.getItem('municipio') || '{}')} as Scope
  } catch {
    return defaultScope
  }
}

function App() {
  const [scope, setScope] = useState(readScope)
  const [tab, setTab] = useState<Tab>('audesp')
  const [view, setView] = useState<View>('msc')
  const [panel, setPanel] = useState<Panel>('matriz')
  const [revision, setRevision] = useState(0)
  const [drillMonth, setDrillMonth] = useState<number>()
  const [modal, setModal] = useState<'scope' | 'sync' | 'import' | 'export'>()
  const [notice, setNotice] = useState('')
  const [jobId, setJobId] = useState('')
  const [job, setJob] = useState<Job>()
  const [logOpen, setLogOpen] = useState(false)
  const [csv, setCsv] = useState<Block>('Receitas')
  const comparison = tab === 'conciliacao'
  const bi = tab === 'bi'
  const source = tab === 'audesp' || tab === 'siconfi' ? tab : 'erp'
  const sourceView = tab === 'siconfi' ? view : 'msc'
  const expenses = blocks.slice(1)
  const expensesOpen = expenses.includes(panel as Block)
  const current = sourceInfo[tab]
  const {data: allLots, error: lotsError} = useData<Lot[]>('/api/lotes?' + params(scope), revision)
  const summary = useData<Totals>(comparison || bi ? '' : '/api/resumo?' + params(scope, {fonte: source, visao: sourceView}), revision)
  const deliveryStatus = useData<Record<string, unknown>[]>(tab === 'siconfi' ? '/api/entregas?' + params(scope) : '', revision)
  const lots = (allLots || []).filter(lot => lot.fonte === source &&
    (tab !== 'siconfi' || lot.conjunto === view || lot.conjunto === 'extrato' || lot.conjunto === `inspecao_${view}`))
  const active = lots.filter(lot => lot.ativo && !lot.conjunto.startsWith('inspecao_'))
  const latest = active.reduce<Lot | undefined>((last, lot) => !last || lot.criado > last.criado ? lot : last, undefined)
  const origins = [...new Set(active.map(lot => lot.origem === 'API' ? `API ${current.short}` : 'Arquivo importado'))]

  useEffect(() => {
    if (!jobId) return
    let cancelled = false
    let timer: ReturnType<typeof setTimeout>
    async function poll() {
      try {
        const status = await request<Job>(`/api/sync/${jobId}`)
        if (cancelled) return
        setJob(status)
        if (status.status === 'executando') timer = setTimeout(poll, 800)
        else {
          setRevision(value => value + 1)
          setNotice(status.conflito
            ? 'Há períodos com lote existente. Reabra a sincronização para escolher Substituir lote ativo ou Manter versões separadas.'
            : status.falhas ? 'Sincronização concluída com falhas. Veja o registro de sincronização.' : 'Sincronização concluída.')
        }
      } catch (error) {
        if (!cancelled) {
          setNotice((error as Error).message)
          setJob(undefined)
        }
      }
    }
    void poll()
    return () => {cancelled = true; clearTimeout(timer)}
  }, [jobId])

  function choose(next: Tab) {
    setTab(next)
    setPanel('matriz')
    setDrillMonth(undefined)
  }

  function saveScope(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const values = new FormData(event.currentTarget)
    const next = {municipio: String(values.get('municipio')), slug: String(values.get('slug')),
      nome: String(values.get('nome')), exercicio: Number(values.get('exercicio'))}
    setScope(next)
    localStorage.setItem('municipio', JSON.stringify(next))
    setModal(undefined)
  }

  const fileUrl = (format: 'xlsx' | 'csv') => '/api/exportar?' + params(scope,
    {fonte: tab, visao: sourceView, formato: format, ...(comparison ? {detalhado: true} : {}), ...(format === 'csv' ? {bloco: csv} : {})})
  const selectView = <select aria-label="Periodicidade do SICONFI" value={view} onChange={event => {
    setView(event.target.value as View); setPanel('matriz'); setDrillMonth(undefined)
  }}>{Object.entries(viewLabels).filter(([id]) => tab !== 'conciliacao' || id !== 'msce').map(([id, label]) =>
    <option key={id} value={id}>{label}</option>)}</select>

  return <div className="app">
    <aside className="sidebar">
      <div className="brand"><span className="brand-icon"><Landmark size={22}/></span><div><strong>Conciliação Contábil</strong><small>Gestão municipal</small></div></div>
      <nav aria-label="Áreas de trabalho">{(Object.keys(sourceInfo) as Tab[]).map(id => {
        const {Icon, name, short} = sourceInfo[id]
        return <button aria-current={id === tab ? 'page' : undefined} key={id} className={id === tab ? 'active' : ''} onClick={() => choose(id)}>
          <Icon size={19}/><span>{id === 'conciliacao' ? 'Conciliação' : name}<small>{short}</small></span>
        </button>
      })}</nav>
      <div className="sidebar-foot"><span><Database size={16}/> Base local</span><a href="/docs" target="_blank" rel="noreferrer">Documentação da API <ArrowUpRight size={14}/></a></div>
    </aside>
    <div className="workspace">
      <header className="topbar">
        <div className="crumb"><span>Contabilidade pública</span><span className="slash">/</span><b>{comparison ? 'Conciliação' : current.name}</b></div>
        <div className="scope-controls">
          <button className="button scope-button" onClick={() => setModal('scope')}><Building2 size={16}/><span>{scope.nome} <small>· {scope.municipio}</small></span></button>
          <label className="year"><CalendarDays size={16}/><select aria-label="Exercício" value={scope.exercicio}
            onChange={event => {const next = {...scope, exercicio: Number(event.target.value)}; setScope(next); localStorage.setItem('municipio', JSON.stringify(next))}}>
            {[...new Set([scope.exercicio, ...Array.from({length: 15}, (_, index) => new Date().getFullYear() + 1 - index)])]
              .sort((a, b) => b - a).map(year => <option key={year}>{year}</option>)}
          </select></label>
        </div>
      </header>
      <main>
        <div className="headline">
          <div><div className="eyebrow"><current.Icon size={16}/>{current.short}</div><h1>{current.name}</h1><p>{current.subtitle}</p></div>
          {!bi && <div className="source-status"><span className={`dot ${latest ? 'ready' : ''}`}/>
            <div><strong>{latest ? origins.join(' + ') : 'Aguardando primeira carga'}</strong>
              <small>{latest ? dateFormat.format(new Date(latest.criado)) : `Exercício ${scope.exercicio}`}</small></div>
          </div>}
        </div>
        {!comparison && !bi && <div className="cards">{blocks.map((block, index) => {
          const Icon = icons[index]
          const values = summary.data?.[block] || {}
          const count = Object.keys(values).length
          const total = periodTotal(values, sourceView, block)
          return <article className="metric" key={block}><div className={`metric-icon metric-${index}`}><Icon size={19}/></div>
            <span>{block === 'Receitas' ? 'Receita arrecadada' : block}</span>
            <strong title={money(total)}>{money(total)}</strong>
            <small>{count ? sourceView === 'rreo' && block === 'Restos a Pagar' ? 'Último saldo informado' :
              `${count} período(s) com lançamentos` : summary.loading ? 'Consultando cache local…' : 'Sem valores carregados'}</small>
          </article>
        })}</div>}
        {!bi && <div className="actions">
          {tab === 'siconfi' && selectView}
          {source !== 'erp' && <button className="button primary" onClick={() => setModal('sync')} disabled={job?.status === 'executando'}><RefreshCw size={16}/> Sincronizar via API</button>}
          {!comparison && <button className={`button ${source === 'erp' ? 'primary' : ''}`} onClick={() => setModal('import')}><FileUp size={16}/>
            {source === 'erp' ? 'Importar planilha' : tab === 'audesp' ? 'Importar CSV / ZIP' : 'Importar CSV'}
          </button>}
          {comparison ? <a className="button" href={fileUrl('xlsx')}><ArrowDownToLine size={17}/> Exportar divergências</a> :
            <button className="button" onClick={() => setModal('export')}><ArrowDownToLine size={17}/> Exportar {current.name}</button>}
          {tab === 'siconfi' && deliveryStatus.data && <button className="button" onClick={() => setPanel('entregas')}>
            <CheckCircle2 size={16}/> {deliveryStatus.data.length} entregas registradas</button>}
          {job && <button className="button log-button" onClick={() => setLogOpen(!logOpen)}><Clock3 size={16}/> Registro de sincronização</button>}
        </div>}
        {notice && <div className="alert" role="status"><CheckCircle2 size={17}/><span>{notice}</span><button className="text-button" onClick={() => setNotice('')}>Fechar</button></div>}
        {(lotsError || summary.error) && <p className="alert error" role="alert">{lotsError || summary.error}</p>}
        {job && (job.status === 'executando' || logOpen) && <section className="sync-log">
          <div className="row between"><strong>Sincronização · {job.concluidos}/{job.total} etapas</strong><span>{job.falhas} falha(s)</span></div>
          <progress max={job.total || 1} value={job.concluidos}/>
          <ol>{job.logs.slice(-150).map((log, index) => <li key={index}>{log}</li>)}</ol>
        </section>}
        {bi ? <Suspense fallback={<p className="loading">Carregando Gráficos & BI…</p>}>
          <Analytics key={scope.municipio} scope={scope} revision={revision}/>
        </Suspense> : <section className="surface">
          <nav className="tabs" aria-label="Visões da origem">
            {(['matriz', 'Empenhos', 'Receitas', ...(tab === 'siconfi' ? ['entregas', 'pcasp'] : []),
              ...(!comparison ? ['lotes'] : [])] as Panel[]).map(value => {
              const selected = value === 'Empenhos' ? expensesOpen : panel === value
              return <button key={value} className={selected ? 'active' : ''} aria-current={selected ? 'page' : undefined}
                onClick={() => {setPanel(value); setDrillMonth(undefined)}}>
                {{matriz: comparison ? 'Resumo 3 Vias' : sourceView === 'msc' ? 'Visão Mensal' : 'Visão Periódica',
                  Empenhos: 'Despesas', lotes: 'Lotes', entregas: 'Entregas', pcasp: 'Mapeamento PCASP'}[value as 'matriz' | 'Empenhos' | 'lotes' | 'entregas' | 'pcasp'] || value}
              </button>
            })}
          </nav>
          {expensesOpen && <nav className="tabs sub-tabs" aria-label="Tipos de despesas">{expenses.map(block => <button key={block}
            className={panel === block ? 'active' : ''} aria-current={panel === block ? 'page' : undefined}
            onClick={() => {setPanel(block); setDrillMonth(undefined)}}>{block}</button>)}</nav>}
          {comparison ? <Comparison key={`${scope.municipio}-${scope.exercicio}-${panel}`} scope={scope} revision={revision}
            block={panel === 'matriz' ? undefined : panel as Block}/> : <>
          {panel === 'matriz' && <><div className="section-heading"><div><h2>{sourceView === 'msc' ? 'Execução mês a mês' : 'Execução por período'}</h2>
            <p>Valores líquidos por classificação contábil</p></div><span className="section-meta">{scope.exercicio} · Valores em R$</span></div>
            <Matrix data={summary.data} view={sourceView} choose={(block, month) => {setPanel(block); setDrillMonth(month)}}/></>}
          {panel === 'lotes' && <LotTable lots={lots} refresh={() => setRevision(value => value + 1)}/>}
          {panel === 'entregas' && <Deliveries scope={scope} revision={revision}/>}
          {panel === 'pcasp' && <MappingPanel scope={scope} view={view} revision={revision}/>}
          {blocks.includes(panel as Block) && <><div className="section-heading"><h2>{panel}</h2></div>
            <LedgerTable key={`${source}-${scope.municipio}-${scope.exercicio}-${sourceView}-${panel}-${drillMonth}`} scope={scope}
              source={source} view={sourceView} block={panel as Block} initialMonth={drillMonth} revision={revision}/></>}
          </>}
        </section>}
        <footer><span>{scope.nome} · IBGE {scope.municipio}</span><span>Armazenamento local</span></footer>
      </main>
    </div>
    {modal === 'scope' && <Dialog title="Município e exercício" close={() => setModal(undefined)}>
      <form className="dialog-body" onSubmit={saveScope}>
        <label>Município e UF<input name="nome" defaultValue={scope.nome} required maxLength={100}/></label>
        <div className="field-grid"><label>Identificador IBGE<input name="municipio" defaultValue={scope.municipio} inputMode="numeric" pattern="[0-9]{7}" required/></label>
          <label>Slug no TCE-SP<input name="slug" defaultValue={scope.slug} pattern="[a-z0-9\-]+" required/></label>
          <label>Exercício<input name="exercicio" type="number" defaultValue={scope.exercicio} min={1900} max={2200} required/></label></div>
        <button className="button primary align-end">Aplicar</button>
      </form>
    </Dialog>}
    {modal === 'sync' && source !== 'erp' && <SyncDialog source={source} view={sourceView} scope={scope} close={() => setModal(undefined)}
      start={id => {setJob(undefined); setJobId(id); setLogOpen(true); setNotice(''); setModal(undefined)}}/>}
    {modal === 'import' && <ImportDialog source={source} view={sourceView} scope={scope} close={() => setModal(undefined)}
      done={message => {setNotice(message); setModal(undefined); setRevision(value => value + 1)}}/>}
    {modal === 'export' && <Dialog title={`Exportar ${current.name}`} close={() => setModal(undefined)}>
      <div className="dialog-body">
        <a className="button primary" href={fileUrl('xlsx')}><ArrowDownToLine size={16}/> Excel com resumo e abas por bloco</a>
        <label>Bloco para CSV<select value={csv} onChange={event => setCsv(event.target.value as Block)}>
          {blocks.map(block => <option key={block}>{block}</option>)}</select></label>
        <a className="button" href={fileUrl('csv')}><ArrowDownToLine size={16}/> Baixar CSV do bloco</a>
      </div>
    </Dialog>}
  </div>
}

function LotTable({lots, refresh}: {lots: Lot[]; refresh: () => void}) {
  const [error, setError] = useState('')
  const [base, setBase] = useState(0)
  const [other, setOther] = useState(0)
  const reference = lots.find(lot => lot.id === base)
  const available = lots.filter(lot => !lot.conjunto.startsWith('inspecao_') && lot.conjunto !== 'extrato')
  const candidates = available.filter(lot => reference && lot.mes === reference.mes && lot.conjunto === reference.conjunto &&
    lot.fonte === reference.fonte && lot.id !== reference.id)
  const selected = candidates.some(lot => lot.id === other) ? other : 0
  const versions = useData<Row[]>(reference && selected ? `/api/comparar-lotes?a=${base}&b=${selected}` : '', 0)
  async function activate(id: number) {
    try {
      setError('')
      await request(`/api/lotes/${id}/ativar`, {method: 'POST'})
      refresh()
    } catch (err) {
      setError((err as Error).message)
    }
  }
  if (!lots.length) return <Empty text="Os lotes baixados ou importados aparecerão aqui."/>
  return <>{error && <p className="alert error">{error}</p>}
    {available.length > 1 && <details className="version-details">
      <summary>Comparar versões do mesmo período</summary>
      <div className="table-tools">
        <label>Lote A<select value={reference?.id || 0} onChange={event => {setBase(Number(event.target.value)); setOther(0)}}>
          <option value={0}>Selecione</option>{available.map(lot => <option key={lot.id} value={lot.id}>
            #{lot.id} · {lot.conjunto} · {lot.mes} · {lot.origem}
          </option>)}</select></label>
        <label>Lote B<select value={selected} disabled={!candidates.length} onChange={event => setOther(Number(event.target.value))}>
          <option value={0}>{reference && !candidates.length ? 'Sem outra versão' : 'Selecione'}</option>
          {candidates.map(lot => <option key={lot.id} value={lot.id}>#{lot.id} · {lot.origem}</option>)}
        </select></label>
      </div>
      {versions.error && <p className="alert error">{versions.error}</p>}
      {versions.data && <div className="table-scroll"><table><thead><tr>
        <th>Bloco</th><th className="numeric">Lote A</th><th className="numeric">Lote B</th>
        <th className="numeric">Diferença B − A</th><th>Status</th>
      </tr></thead><tbody>{versions.data.map(row => <tr key={String(row.bloco)}>
        <td>{String(row.bloco)}</td><td className="numeric">{money(row.a)}</td><td className="numeric">{money(row.b)}</td>
        <td className="numeric">{money(row.diferenca)}</td><td>{String(row.status)}</td>
      </tr>)}</tbody></table></div>}
    </details>}
    <div className="table-scroll"><table>
    <thead><tr><th>Lote</th><th>Conjunto</th><th>Período</th><th>Origem</th><th>Carregado em</th><th>Status</th><th>Ação</th></tr></thead>
    <tbody>{lots.map(lot => <tr key={lot.id}><td>#{lot.id}</td><td>{lot.conjunto.toUpperCase()}</td><td>{lot.mes || 'Exercício'}</td>
      <td>{lot.origem}<small className="missing-list">{lot.rotulo}</small></td><td>{dateFormat.format(new Date(lot.criado))}</td>
      <td>{lot.conjunto.startsWith('inspecao_') ? 'Inspeção' : lot.ativo ? 'Ativo' : 'Versão separada'}</td>
      <td><a className="text-button accent" target="_blank" rel="noreferrer" href={`/api/lotes/${lot.id}/payload`}>Ver dados brutos</a>
        {!lot.ativo && !lot.conjunto.startsWith('inspecao_') && <button className="text-button action-link" onClick={() => void activate(lot.id)}>Ativar</button>}</td></tr>)}
    </tbody></table></div></>
}

function Deliveries({scope, revision}: {scope: Scope; revision: number}) {
  const {data, error, loading} = useData<Record<string, unknown>[]>('/api/entregas?' + params(scope), revision)
  if (error) return <p className="alert error">{error}</p>
  if (loading) return <p className="loading">Consultando entregas…</p>
  if (!data?.length) return <Empty text="Sincronize o SICONFI para consultar o extrato de entregas."/>
  const cols = [...new Set(data.flatMap(row => Object.keys(row)))]
  return <><div className="section-heading"><h2>Extrato de entregas</h2><p>{data.length} entregas no exercício</p></div>
    <div className="table-scroll tall"><table><thead><tr>{cols.map(col => <th key={col}>{col.replaceAll('_', ' ')}</th>)}</tr></thead>
      <tbody>{data.map((row, index) => <tr key={index}>{cols.map(col => <td key={col}>{String(row[col] ?? '—')}</td>)}</tr>)}</tbody>
    </table></div></>
}

function MappingPanel({scope, view, revision}: {scope: Scope; view: View; revision: number}) {
  type Rule = Record<string, string>
  const {data, error} = useData<Record<string, Rule[]>>('/api/mapeamento', revision)
  const [block, setBlock] = useState<Block>('Receitas')
  const rules = data?.[view === 'msce' ? 'msc' : view] || []
  return <><div className="section-heading"><h2>Regras de classificação</h2><p>Configuradas em backend/config/siconfi_pcasp_mapping.json.</p></div>
    {error && <p className="alert error">{error}</p>}
    <div className="table-scroll"><table><thead><tr><th>Bloco</th><th>Conta / anexo</th><th>Natureza / coluna</th><th>Descrição / conta do demonstrativo</th></tr></thead>
      <tbody>{rules.map((rule, index) => <tr key={index}><td>{rule.bloco}</td><td className="code">{rule.prefixo || rule.anexo}</td>
        <td>{rule.natureza || rule.coluna}</td><td>{rule.descricao || rule.conta}</td></tr>)}</tbody></table></div>
    <div className="table-tools"><label>Inspecionar registros que compõem o total
      <select value={block} onChange={event => setBlock(event.target.value as Block)}>{blocks.map(item => <option key={item}>{item}</option>)}</select></label></div>
    <LedgerTable key={block} scope={scope} source="siconfi" view={view} revision={revision} block={block}/>
  </>
}

createRoot(document.getElementById('root')!).render(<App/>)
