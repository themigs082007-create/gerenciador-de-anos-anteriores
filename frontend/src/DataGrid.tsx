import {useEffect, useState, type ReactNode} from 'react'
import {ArrowDown, ArrowDownUp, ArrowUp, Columns3, Download, Search} from 'lucide-react'
import {money, request, useData, type Row} from './api'
import {Dialog} from './dialogs'

export type Column = {chave: string; rotulo: string; tipo: 'texto' | 'numero' | 'moeda' | 'data'; origem: 'padrao' | 'bruto'}
type Filters = Record<string, string | string[]>
type Sort = {campo: string; desc: boolean}
type Layout = {id: number; nome: string; colunas: string[]; filtros: Filters; ordenacao: Sort; padrao: boolean}
type GridResult = {
  linhas: Row[]; quantidade: number; colunas: Column[]; opcoes_coluna: Record<string, string[]>;
  totais?: Record<string, number>; siconfi_periodos?: Record<string, number>
}
const taxes = ['Todos', 'IPTU', 'ISS', 'ITBI', 'IPVA', 'ICMS', 'FPM', 'Taxas']
const defaultSort = {campo: 'mes', desc: false}

function valueText(value: unknown) {
  return value == null ? '' : typeof value === 'object' ? JSON.stringify(value) : String(value)
}

function formatted(column: Column, value: unknown) {
  if (value == null || value === '') return '—'
  if (column.tipo === 'moeda') {
    if (column.origem === 'padrao') return money(value)
    const raw = String(value).trim().replace(/^R\$\s*/, '')
    const number = Number(raw.includes(',') ? raw.replaceAll('.', '').replace(',', '.') : raw)
    if (Number.isFinite(number)) return money(Math.round(number * 100))
  }
  return valueText(value)
}

export function DataGrid({endpoint, scope, query, revision, essential, revenue, grouped, toggleGroup, toolbar, conference}: {
  endpoint: string; scope: string; query: string; revision: number; essential: string[]; revenue?: boolean;
  grouped?: boolean; toggleGroup?: () => void; toolbar?: ReactNode; conference?: boolean
}) {
  const [visible, setVisible] = useState<string[] | null>(null)
  const [filters, setFilters] = useState<Filters>({})
  const [sort, setSort] = useState<Sort>(defaultSort)
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(0)
  const [layout, setLayout] = useState(0)
  const [layoutRevision, refreshLayouts] = useState(0)
  const [initialized, setInitialized] = useState(false)
  const [columnsOpen, setColumnsOpen] = useState(false)
  const [columnSearch, setColumnSearch] = useState('')
  const [saveOpen, setSaveOpen] = useState(false)
  const [name, setName] = useState('')
  const [defaultLayout, setDefaultLayout] = useState(false)
  const [error, setError] = useState('')
  const [raw, setRaw] = useState<Row>()
  const {data: layouts, error: layoutError} = useData<Layout[]>('/api/layouts?' + new URLSearchParams({escopo: scope}), layoutRevision)

  function apply(next?: Layout) {
    setVisible(next?.colunas ?? null)
    setFilters(next?.filtros || {})
    setSort(next?.ordenacao?.campo ? next.ordenacao : defaultSort)
    setPage(0)
    setLayout(next?.id || 0)
  }

  useEffect(() => {
    if (!initialized && layouts) {
      apply(layouts.find(item => item.padrao))
      setInitialized(true)
    }
  }, [layouts, initialized])

  useEffect(() => {setPage(0)}, [query, revision])
  const params = new URLSearchParams(query)
  params.set('busca', search)
  params.set('filtros_coluna', JSON.stringify(filters))
  params.set('ordenar', sort.campo)
  params.set('desc', String(sort.desc))
  params.set('offset', String(page * 50))
  const {data, error: dataError, loading} = useData<GridResult>(endpoint + '?' + params, revision)
  const [previous, setPrevious] = useState<GridResult>()
  useEffect(() => {if (data) setPrevious(data)}, [data])
  const shown = data ?? previous
  const columns = shown?.colunas || []
  const byField = new Map(columns.map(column => [column.chave, column]))
  const keys = (visible ?? essential).filter(key => byField.has(key))
  const exportUrl = (format: string) => {
    const file = new URLSearchParams(params)
    file.delete('offset')
    file.set('formato', format)
    file.set('colunas', JSON.stringify(keys))
    return endpoint + '?' + file
  }

  function filter(field: string, value: string) {
    setPage(0)
    setFilters(current => {
      const next = {...current}
      if (value) next[field] = value
      else delete next[field]
      return next
    })
  }

  async function save() {
    try {
      const saved = await request<{id: number}>('/api/layouts', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({nome: name.trim(), escopo: scope, colunas: keys, filtros: filters, ordenacao: sort, padrao: defaultLayout})
      })
      setLayout(saved.id)
      setSaveOpen(false)
      setError('')
      refreshLayouts(value => value + 1)
    } catch (err) {setError((err as Error).message)}
  }

  async function remove() {
    if (!window.confirm('Excluir o layout selecionado?')) return
    try {
      await request('/api/layouts/' + layout, {method: 'DELETE'})
      setLayout(0)
      refreshLayouts(value => value + 1)
    } catch (err) {setError((err as Error).message)}
  }

  return <>
    <div className="table-tools">
      <label className="search"><Search size={16}/><input aria-label="Buscar lançamentos" value={search} placeholder="Buscar em todas as colunas" onChange={e => {setPage(0); setSearch(e.target.value)}}/></label>
      {toolbar}
      {toggleGroup && <label className="check"><input type="checkbox" checked={grouped} onChange={toggleGroup}/> Agrupar</label>}
      <button className="button" onClick={() => setColumnsOpen(true)}><Columns3 size={16}/> Colunas ({keys.length}/{columns.length})</button>
      <select aria-label="Layouts salvos" value={layout} onChange={e => apply(layouts?.find(item => item.id === Number(e.target.value)))}>
        <option value={0}>Layouts salvos</option>{layouts?.map(item => <option value={item.id} key={item.id}>{item.nome}{item.padrao ? ' ★' : ''}</option>)}
      </select>
      <button className="button" onClick={() => {setName(''); setDefaultLayout(false); setSaveOpen(true)}}>Salvar layout atual</button>
      {!!layout && <><button className="button" onClick={() => {
        const item = layouts?.find(item => item.id === layout)
        if (item) {setName(item.nome); setDefaultLayout(item.padrao); setSaveOpen(true)}
      }}>Atualizar layout</button><button className="button" onClick={() => void remove()}>Excluir layout</button></>}
      {Object.keys(filters).length > 0 && <button className="button" onClick={() => {setFilters({}); setPage(0)}}>Limpar filtros</button>}
      {keys.length > 0 && <><a className="button" href={exportUrl('xlsx')}><Download size={15}/> Excel da visão</a><a className="button" href={exportUrl('csv')}>CSV da visão</a></>}
    </div>
    {revenue && <div className="table-tools tax-filters">{taxes.map(tax => <button key={tax} className={`button small ${search === (tax === 'Todos' ? '' : tax) ? 'primary' : ''}`}
      onClick={() => {setSearch(tax === 'Todos' ? '' : tax); setPage(0)}}>{tax}</button>)}</div>}
    {conference && <div className="totals row gap"><strong>SICONFI · conferência agregada</strong>
      <span>{money(params.has('mes') ? shown?.siconfi_periodos?.[params.get('mes')!] : shown?.siconfi_periodos && Object.values(shown.siconfi_periodos).length ?
        Object.values(shown.siconfi_periodos).reduce((a, b) => a + b, 0) : undefined)}</span>
      <small>O SICONFI apresenta saldos contábeis. O pareamento por beneficiário compara Sistema Contábil e AUDESP.</small>
    </div>}
    {(error || layoutError || dataError) && <p className="alert error" role="alert">{error || layoutError || dataError}</p>}
    <div className="table-scroll tall universal-grid" aria-busy={loading}><table><thead><tr>
      {keys.map(field => {
        const col = byField.get(field)!
        return <th key={field} className={col.tipo === 'moeda' ? 'numeric' : ''} aria-sort={sort.campo === field ? sort.desc ? 'descending' : 'ascending' : 'none'}>
          <button className="text-button" onClick={() => {setPage(0); setSort({campo: field, desc: sort.campo === field && !sort.desc})}}>
            {col.rotulo}<ArrowDownUp size={12}/></button></th>
      })}
      {toggleGroup && !grouped && <th>Registro</th>}
    </tr><tr>{keys.map((field, index) => {
      const col = byField.get(field)!
      const id = `grid-facet-${index}`
      const options = shown?.opcoes_coluna[field] || []
      return <th key={field}>
        <input aria-label={`Filtrar ${col.rotulo}`} list={id} placeholder={col.tipo === 'moeda' ? 'Valor ou 10..100' : col.tipo === 'data' ? 'Data ou início..fim' : 'Filtrar'}
          value={Array.isArray(filters[field]) ? filters[field].join(' · ') : filters[field] || ''} onChange={e => filter(field, e.target.value)}/>
        <datalist id={id}>{options.map(value => <option key={value} value={col.tipo === 'moeda' && col.origem === 'padrao' ? String(Number(value) / 100) : value}/>)}</datalist>
      </th>
    })}{toggleGroup && !grouped && <th/>}</tr></thead><tbody>
      {shown?.linhas.map((row, index) => <tr key={index}>{keys.map(field => {
        const col = byField.get(field)!
        const value = formatted(col, row[field])
        return <td key={field} title={value} className={col.tipo === 'moeda' ? 'numeric' : ''}>
          {field === 'status' ? <span className={`status ${value === 'OK' ? 'good' : value.startsWith('Diverg') ? 'different' : 'missing'}`}>{value}</span> : value}
        </td>
      })}{toggleGroup && !grouped && <td><button className="text-button accent" onClick={() => setRaw(row)}>Abrir</button></td>}</tr>)}
    </tbody></table></div>
    {loading && <p className="loading" role="status">Consultando dados…</p>}
    {!loading && !shown?.quantidade && <p className="loading">Nenhum lançamento para esta seleção.</p>}
    {!loading && shown?.totais && toggleGroup && <div className="totals row gap"><strong>Total filtrado</strong>
      <span>Bruto {money(shown.totais.bruto)}</span><span>Anulações {money(shown.totais.anulacoes)}</span><b>{money(shown.totais.liquido)}</b>
    </div>}
    <div className="pagination"><span>{shown?.quantidade ? `${page * 50 + 1}–${Math.min((page + 1) * 50, shown.quantidade)} de ${shown.quantidade.toLocaleString('pt-BR')}` : '0 registros'}</span>
      <div className="row gap"><button className="button small" disabled={!page || loading} onClick={() => setPage(page - 1)}>Anterior</button>
      <button className="button small" disabled={loading || (page + 1) * 50 >= (shown?.quantidade || 0)} onClick={() => setPage(page + 1)}>Próxima</button></div>
    </div>
    {raw && <Dialog title="Registro de origem" close={() => setRaw(undefined)}><div className="dialog-body"><p>Lote {String(raw.lote)}</p><pre>{JSON.stringify(raw.bruto, null, 2)}</pre></div></Dialog>}
    {columnsOpen && <Dialog title="Colunas da visualização" close={() => setColumnsOpen(false)}><div className="dialog-body">
      <input aria-label="Buscar coluna" value={columnSearch} onChange={e => setColumnSearch(e.target.value)} placeholder="Buscar coluna…"/>
      <div className="row gap"><button className="button small" onClick={() => setVisible(columns.map(column => column.chave))}>Todas</button>
        <button className="button small" onClick={() => setVisible(null)}>Essenciais</button><button className="button small" onClick={() => setVisible([])}>Limpar</button></div>
      <div className="column-list">{[...keys, ...columns.map(c => c.chave).filter(field => !keys.includes(field))].map(field => {
        const col = byField.get(field)!
        if (!col.rotulo.toLocaleLowerCase().includes(columnSearch.toLocaleLowerCase())) return null
        const index = keys.indexOf(field)
        function move(direction: number) {
          const next = [...keys]
          ;[next[index], next[index + direction]] = [next[index + direction], next[index]]
          setVisible(next)
        }
        return <div className="row between" key={field}>
          <label className="check"><input type="checkbox" checked={index >= 0} onChange={e => setVisible(e.target.checked ? [...keys, field] : keys.filter(k => k !== field))}/>{col.rotulo} <small>{col.origem}</small></label>
          {index >= 0 && <div className="row gap"><button className="icon-button" aria-label={`Subir ${col.rotulo}`} disabled={index === 0} onClick={() => move(-1)}><ArrowUp size={14}/></button>
            <button className="icon-button" aria-label={`Descer ${col.rotulo}`} disabled={index === keys.length - 1} onClick={() => move(1)}><ArrowDown size={14}/></button></div>}
        </div>
      })}</div>
    </div></Dialog>}
    {saveOpen && <Dialog title="Salvar layout atual" close={() => setSaveOpen(false)}><form className="dialog-body" onSubmit={e => {e.preventDefault(); void save()}}>
      <label>Nome<input value={name} onChange={e => setName(e.target.value)} maxLength={100} required/></label>
      <label className="check"><input type="checkbox" checked={defaultLayout} onChange={e => setDefaultLayout(e.target.checked)}/> Definir como layout padrão desta aba</label>
      {error && <p className="alert error">{error}</p>}<button className="button primary" disabled={!name.trim()}>Salvar</button>
    </form></Dialog>}
  </>
}
