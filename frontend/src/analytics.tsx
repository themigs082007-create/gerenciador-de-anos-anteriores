import {useEffect, useState} from 'react'
import {blocks, money, request, useData, type Block, type Scope, type Source} from './api'
import {Chart} from './charts'
import type {Column} from './DataGrid'

const sources: Record<Source, string> = {audesp: 'AUDESP', siconfi: 'SICONFI', erp: 'Sistema Contábil'}
const graphTypes = {bar: 'Barras verticais', horizontal: 'Barras horizontais', line: 'Linhas', area: 'Área', donut: 'Pizza / Donut'}
const metrics = {liquido: 'Valor líquido', bruto: 'Valor bruto', anulacoes: 'Anulações', quantidade: 'Quantidade de lançamentos'}
type Annual = {linhas: ({ano: number} & Record<Block, number | null>)[]; anos_receitas: number[]}
type Ranking = {nome: string; centavos: number; percentual: string | null}
type Top = {linhas: Ranking[]; demais: Ranking; total: number}
type BIConfig = {
  fonte: Source; bloco: Block; visao: 'msc' | 'rreo' | 'dca'; exercicios: number[] | 'todos'; tipo: keyof typeof graphTypes;
  dimensao: string; serie: string; metrica: keyof typeof metrics; limite: number | 'todos'; filtros_coluna: Record<string, string>
}
type BIResult = {anos: number[]; colunas: Column[]; linhas: {categoria: string; serie: string; valor: number}[]; total: number; quantidade: number}
type Favorite = {id: number; nome: string; configuracao: BIConfig}
const initial: BIConfig = {fonte: 'audesp', bloco: 'Receitas', visao: 'msc', exercicios: 'todos', tipo: 'bar',
  dimensao: 'mes', serie: '', metrica: 'liquido', limite: 10, filtros_coluna: {}}
const annualExpenses = ['Empenhos', 'Liquidações', 'Pagamentos'] as const
const decimal = new Intl.NumberFormat('pt-BR', {maximumFractionDigits: 2})
const axisMoney = (n: number) => 'R$ ' + new Intl.NumberFormat('pt-BR', {notation: 'compact'}).format(n / 100)
type Point = {seriesName: string; name: string; value: number | null; dataIndex: number}

function cartesian(labels: string[], series: {name: string; values: (number | null)[]}[], type: keyof typeof graphTypes,
  currency: boolean, yearly = false) {
  const horizontal = type === 'horizontal'
  const format = currency ? money : (value: unknown) => typeof value === 'number' ? decimal.format(value) : '—'
  const category = {type: 'category', data: labels, axisLabel: {width: 120, overflow: 'truncate', rotate: !horizontal && labels.length > 8 ? 28 : 0}}
  const numbers = {type: 'value', axisLabel: {formatter: currency ? axisMoney : (value: number) => decimal.format(value)}}
  return {
    tooltip: {trigger: 'axis', renderMode: 'richText', formatter: (input: Point | Point[]) => {
      const points = Array.isArray(input) ? input : [input]
      return [points[0]?.name, ...points.map(point => {
        const previous = series.find(item => item.name === point.seriesName)?.values[point.dataIndex - 1]
        const variation = yearly && previous != null && previous !== 0 && point.value != null
          ? ` · ${decimal.format((point.value - previous) * 100 / Math.abs(previous))}% vs. ano anterior` : ''
        return `${point.seriesName}  ${format(point.value)}${variation}`
      })].join('\n')
    }},
    legend: {type: 'scroll', top: 0},
    grid: {left: 14, right: 20, top: 42, bottom: labels.length > 16 ? 58 : 18, containLabel: true},
    xAxis: horizontal ? numbers : category, yAxis: horizontal ? {...category, inverse: true} : numbers,
    dataZoom: labels.length > 16 ? [{type: 'slider', [horizontal ? 'yAxisIndex' : 'xAxisIndex']: 0, startValue: 0, endValue: 15}] : [],
    series: series.map(item => ({name: item.name, type: type === 'line' || type === 'area' ? 'line' : 'bar',
      data: item.values, ...(type === 'area' ? {areaStyle: {opacity: .2}} : {}), barMaxWidth: 48}))
  }
}

function donut(data: {name: string; value: number}[], currency: boolean) {
  return {
    tooltip: {trigger: 'item', renderMode: 'richText', formatter: (point: Point) =>
      `${point.name}\n${currency ? money(point.value) : decimal.format(point.value ?? 0)}`},
    series: [{type: 'pie', radius: ['45%', '72%'], avoidLabelOverlap: true, data: data.filter(item => item.value > 0),
      label: {overflow: 'truncate', width: 110}, itemStyle: {borderColor: '#fff', borderWidth: 2}}]
  }
}

function SourceSelect({value, change}: {value: Source; change: (source: Source) => void}) {
  return <label>Fonte<select value={value} onChange={e => change(e.target.value as Source)}>
    {Object.entries(sources).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
  </select></label>
}

export function Analytics({scope, revision}: {scope: Scope; revision: number}) {
  const [source, setSource] = useState<Source>('audesp')
  const [expense, setExpense] = useState<Block | 'all'>('all')
  const [year, setYear] = useState(scope.exercicio)
  const [others, setOthers] = useState(true)
  const common = new URLSearchParams({municipio: scope.municipio, fonte: source})
  const annual = useData<Annual>('/api/analytics/evolucao-anual?' + common, revision)
  const years = annual.data?.anos_receitas || []
  const selectedYear = years.includes(year) ? year : years.at(-1)
  const top = useData<Top>(selectedYear ? '/api/analytics/top-receitas?' + common + '&exercicio=' + selectedYear : '', revision)
  const yearly = annual.data?.linhas || []
  const labels = yearly.map(row => String(row.ano))
  const series = (fields: readonly Block[]) => fields.map(name => ({name, values: yearly.map(row => row[name])}))
  const ranks = [...top.data?.linhas || [], ...(others && top.data?.demais.centavos ? [top.data.demais] : [])]
  return <div className="bi-stack">
    <section className="surface">
      <div className="table-tools"><SourceSelect value={source} change={setSource}/>
        <label>Indicador de despesas<select value={expense} onChange={e => setExpense(e.target.value as Block | 'all')}>
          <option value="all">Comparativo</option>{annualExpenses.map(block => <option key={block}>{block}</option>)}
        </select></label></div>
      {annual.error && <p className="alert error">{annual.error}</p>}
      <div className="bi-pair">
        <Chart title="Evolução anual de despesas" option={cartesian(labels, series(expense === 'all' ? annualExpenses : [expense]), 'bar', true, true)} empty={!labels.length}/>
        <Chart title="Evolução anual de receitas" option={cartesian(labels, series(['Receitas']), 'bar', true, true)} empty={!labels.length}/>
      </div>
    </section>
    <section className="surface">
      <div className="table-tools"><label>Exercício da arrecadação<select value={selectedYear || ''} onChange={e => setYear(Number(e.target.value))}>
        {!years.length && <option value="">Sem exercícios</option>}{years.map(value => <option key={value}>{value}</option>)}
      </select></label><label className="check"><input type="checkbox" checked={others} onChange={e => setOthers(e.target.checked)}/> Incluir Demais receitas</label></div>
      {top.error && <p className="alert error">{top.error}</p>}
      <div className="bi-pair">
        <Chart title="Top 10 arrecadações" option={donut(ranks.map(item => ({name: item.nome, value: item.centavos})), true)} empty={!ranks.some(item => item.centavos > 0)}/>
        <div className="table-scroll"><table><thead><tr><th>Posição</th><th>Classificação / descrição</th><th className="numeric">Arrecadação</th><th className="numeric">Participação</th></tr></thead>
          <tbody>{ranks.map((item, n) => <tr key={n}><td>{item.nome === 'Demais receitas' ? '—' : n + 1}</td><td>{item.nome}</td>
            <td className="numeric">{money(item.centavos)}</td><td className="numeric">{item.percentual?.replace('.', ',') ?? '—'}{item.percentual != null && '%'}</td></tr>)}</tbody>
        </table><div className="totals row between"><strong>Total geral</strong><b>{money(top.data?.total)}</b></div>
        {ranks.some(item => item.centavos < 0) && <p className="loading">O gráfico exibe os valores positivos. O ranking inclui as deduções.</p>}</div>
      </div>
    </section>
    <Builder scope={scope} revision={revision}/>
  </div>
}

function Builder({scope, revision}: {scope: Scope; revision: number}) {
  const [config, setConfig] = useState<BIConfig>(initial)
  const [data, setData] = useState<BIResult>()
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [favoritesRevision, refresh] = useState(0)
  const [favorite, setFavorite] = useState(0)
  const [name, setName] = useState('')
  const [filterField, setFilterField] = useState('descricao')
  const favorites = useData<Favorite[]>('/api/bi-views', favoritesRevision)
  const body = JSON.stringify({...config, municipio: scope.municipio})
  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    const timer = setTimeout(() => {
      request<BIResult>('/api/analytics/bi', {method: 'POST', headers: {'Content-Type': 'application/json'}, body, signal: controller.signal})
        .then(value => {setData(value); setError('')})
        .catch(err => {if (!controller.signal.aborted) setError(err.message)})
        .finally(() => {if (!controller.signal.aborted) setLoading(false)})
    }, 180)
    return () => {clearTimeout(timer); controller.abort()}
  }, [body, revision])

  function update<K extends keyof BIConfig>(field: K, value: BIConfig[K]) {
    setConfig(current => ({...current, [field]: value}))
  }

  async function save() {
    try {
      const response = await request<{id: number}>('/api/bi-views', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({nome: name.trim(), configuracao: config})})
      setFavorite(response.id)
      refresh(favoritesRevision + 1)
    } catch (err) {setError((err as Error).message)}
  }

  async function remove() {
    if (!window.confirm('Excluir o painel salvo?')) return
    try {
      await request('/api/bi-views/' + favorite, {method: 'DELETE'})
      setFavorite(0); setName(''); refresh(favoritesRevision + 1)
    } catch (err) {setError((err as Error).message)}
  }

  const rows = data?.linhas || []
  const moneyMetric = config.metrica !== 'quantidade'
  const categories = [...new Set(rows.map(item => item.categoria))]
  const series = [...new Set(rows.map(item => item.serie))]
  const lookup = new Map(rows.map(row => [JSON.stringify([row.categoria, row.serie]), row.valor]))
  const values = series.map(name => ({name: name || metrics[config.metrica], values: categories.map(category => lookup.get(JSON.stringify([category, name])) ?? null)}))
  const slices = categories.map(name => ({name, value: series.reduce((sum, s) => sum + (lookup.get(JSON.stringify([name, s])) || 0), 0)}))
  const columns = data?.colunas || []
  const years = data?.anos || []
  function exportData() {
    const escape = (v: string) => '"' + v.replaceAll('"', '""') + '"'
    const csv = ['categoria;serie;valor', ...rows.map(row => [escape(row.categoria), escape(row.serie),
      moneyMetric ? (row.valor / 100).toFixed(2).replace('.', ',') : row.valor].join(';'))].join('\r\n')
    const url = URL.createObjectURL(new Blob(['\uFEFF', csv], {type: 'text/csv;charset=utf-8'}))
    const link = document.createElement('a')
    link.href = url; link.download = 'dados-bi.csv'; link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  return <section className="surface">
    <div className="section-heading"><h2>Construtor BI</h2><button className="button" disabled={!rows.length || loading} onClick={exportData}>Exportar dados CSV</button></div>
    <div className="field-grid table-tools">
      <SourceSelect value={config.fonte} change={value => setConfig(current => ({...current, fonte: value, dimensao: 'mes', serie: '', filtros_coluna: {}, exercicios: 'todos'}))}/>
      <label>Bloco<select value={config.bloco} onChange={e => setConfig(current => ({...current, bloco: e.target.value as Block, dimensao: 'mes', serie: '', filtros_coluna: {}, exercicios: 'todos'}))}>
        {blocks.map(block => <option key={block}>{block}</option>)}</select></label>
      {config.fonte === 'siconfi' && <label>Visão<select value={config.visao} onChange={e => update('visao', e.target.value as BIConfig['visao'])}>
        <option value="msc">MSC</option><option value="rreo">RREO</option><option value="dca">DCA</option></select></label>}
      <label>Gráfico<select value={config.tipo} onChange={e => update('tipo', e.target.value as BIConfig['tipo'])}>
        {Object.entries(graphTypes).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
      <label>Dimensão<select value={config.dimensao} onChange={e => update('dimensao', e.target.value)}>
        {columns.map(col => <option key={col.chave} value={col.chave}>{col.rotulo}</option>)}</select></label>
      <label>Série secundária<select value={config.serie} onChange={e => update('serie', e.target.value)} disabled={config.tipo === 'donut'}>
        <option value="">Sem série</option>{columns.map(col => <option key={col.chave} value={col.chave}>{col.rotulo}</option>)}</select></label>
      <label>Métrica<select value={config.metrica} onChange={e => update('metrica', e.target.value as BIConfig['metrica'])}>
        {Object.entries(metrics).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
      <label>Itens<select value={config.limite} onChange={e => update('limite', e.target.value === 'todos' ? 'todos' : Number(e.target.value))}>
        <option value="todos">Todos</option>{[10,20,50].map(n => <option value={n} key={n}>Top {n}</option>)}</select></label>
    </div>
    <fieldset className="bi-years"><legend>Exercícios</legend><label className="check">
      <input type="checkbox" checked={config.exercicios === 'todos'} onChange={e => update('exercicios', e.target.checked ? 'todos' : [])}/> Todos
    </label>{years.map(year => <label key={year} className="check"><input type="checkbox" checked={config.exercicios === 'todos' || config.exercicios.includes(year)}
      onChange={e => {const selected = config.exercicios === 'todos' ? years : config.exercicios
        update('exercicios', e.target.checked ? [...selected, year] : selected.filter(value => value !== year))}}/>{year}</label>)}</fieldset>
    <div className="table-tools">
      <label>Filtrar coluna<select value={filterField} onChange={e => setFilterField(e.target.value)}>
        {columns.map(col => <option key={col.chave} value={col.chave}>{col.rotulo}</option>)}</select></label>
      <label>Termo ou faixa<input value={config.filtros_coluna[filterField] || ''} onChange={e => {
        const next = {...config.filtros_coluna}
        if (e.target.value) next[filterField] = e.target.value
        else delete next[filterField]
        update('filtros_coluna', next)
      }}/></label>
      {Object.entries(config.filtros_coluna).map(([field, value]) => <button className="button small" key={field} onClick={() => {
        const next = {...config.filtros_coluna}; delete next[field]; update('filtros_coluna', next)
      }}>{columns.find(col => col.chave === field)?.rotulo || field} · {value} ×</button>)}
    </div>
    <div className="table-tools">
      <select aria-label="Painéis BI salvos" value={favorite} onChange={e => {
        const id = Number(e.target.value)
        setFavorite(id)
        const item = favorites.data?.find(view => view.id === id)
        if (item) {setConfig({...initial, ...item.configuracao}); setName(item.nome)}
        else setName('')
      }}><option value={0}>Painéis BI salvos</option>{favorites.data?.map(item => <option value={item.id} key={item.id}>{item.nome}</option>)}</select>
      <input aria-label="Nome do painel BI" placeholder="Nome do painel" maxLength={100} value={name} onChange={e => setName(e.target.value)}/>
      <button className="button" disabled={!name.trim()} onClick={() => void save()}>Salvar configuração BI</button>
      {!!favorite && <button className="button" onClick={() => void remove()}>Excluir painel</button>}
    </div>
    {(error || favorites.error) && <p className="alert error" role="alert">{error || favorites.error}</p>}
    {loading && <p className="loading">Atualizando gráfico…</p>}
    <Chart title={`${config.bloco} · ${metrics[config.metrica]}`} empty={config.tipo === 'donut' ? !slices.some(item => item.value > 0) : !rows.length}
      option={config.tipo === 'donut' ? donut(slices, moneyMetric) : cartesian(categories, values, config.tipo, moneyMetric)}/>
    {config.tipo === 'donut' && slices.some(item => item.value < 0) && <p className="loading">Use barras ou linhas para visualizar valores negativos.</p>}
    {data && <div className="totals row between"><strong>Total antes do corte Top N</strong><b>{moneyMetric ? money(data.total) : decimal.format(data.total)}</b></div>}
  </section>
}
