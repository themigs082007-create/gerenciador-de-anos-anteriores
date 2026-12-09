import {useState} from 'react'
import {Inbox} from 'lucide-react'
import {blocks, money, params, periods, periodTotal, type Block, type Scope, type Source, type View} from './api'
import {DataGrid} from './DataGrid'

export type Totals = Record<Block, Record<string, number>>

export function Empty({text = 'Sincronize os dados oficiais ou importe um arquivo para preencher esta visão.'}: {text?: string}) {
  return <div className="empty"><span><Inbox size={22}/></span><strong>Nenhum registro disponível</strong><p>{text}</p></div>
}

export function Matrix({data, view, choose}: {data?: Totals; view: View; choose: (block: Block, month?: number) => void}) {
  const columns = view === 'msc' && data?.['Restos a Pagar'][13] !== undefined ?
    [...periods(view), 'Enc.'] : periods(view)
  return <>
    <div className="table-scroll"><table className="matrix"><thead><tr><th>Classificação contábil</th>
      {columns.map(month => <th className="numeric" key={month}>{month}</th>)}<th className="numeric total">Total do exercício</th>
    </tr></thead><tbody>{blocks.map(block => {
      const row = data?.[block] || {}
      return <tr key={block}><th scope="row"><button className="text-button" onClick={() => choose(block)}>{block}</button></th>
        {columns.map((month, index) => {
          const period = view === 'msce' ? 12 : index + 1
          return <td className="numeric" key={month}>{row[period] === undefined ? '—' :
            <button className="text-button" onClick={() => choose(block, period)}>{money(row[period])}</button>}</td>
        })}
        <td className="numeric total">{money(periodTotal(row, view, block))}</td>
      </tr>
    })}</tbody></table></div>
    {data && !blocks.some(block => Object.keys(data[block]).length) && <Empty/>}
  </>
}


function PeriodSelect({month, setMonth, view, closure}: {month: number; setMonth: (n: number) => void; view: View; closure?: boolean}) {
  return <select aria-label="Filtrar por período" value={month} onChange={e => setMonth(Number(e.target.value))}>
    <option value={0}>Todos os períodos</option>
    {periods(view).map((label, n) => <option key={label} value={view === 'msce' ? 12 : n + 1}>{label}</option>)}
    {closure && <option value={13}>Encerramento</option>}
  </select>
}

export function LedgerTable({scope, source, view, block, initialMonth, revision}: {
  scope: Scope; source: Source; view: View; block: Block; initialMonth?: number; revision: number
}) {
  const [month, setMonth] = useState(initialMonth || 0)
  const [group, setGroup] = useState(false)
  const revenue = block === 'Receitas'
  const keys = ['mes', 'data_iso', ...(!revenue ? ['documento', 'fornecedor'] : []), 'codigo', 'descricao',
    'orgao', 'evento', 'centavos', ...(source === 'siconfi' ? ['conta'] : []), ...(group ? ['quantidade'] : [])]
  return <DataGrid endpoint="/api/lancamentos" scope={source + ':' + block} revision={revision} essential={keys} revenue={revenue}
    grouped={group} toggleGroup={() => setGroup(!group)}
    query={params(scope, {fonte: source, visao: view, bloco: block, grupo: group, ...(month ? {mes: month} : {})})}
    toolbar={<PeriodSelect month={month} setMonth={setMonth} view={view} closure={source !== 'siconfi' && block === 'Restos a Pagar'}/>}/>
}

export function Comparison({scope, revision, block}: {scope: Scope; revision: number; block?: Block}) {
  const [month, setMonth] = useState(0)
  const [grouped, setGrouped] = useState(false)
  const [pending, setPending] = useState('todos')
  const expense = Boolean(block && block !== 'Receitas')
  const fields = ['mes', ...(!block ? ['bloco'] : expense ? ['data_iso', 'documento', 'beneficiario_erp', 'beneficiario_audesp'] :
    ['codigo', 'descricao', 'orgao', 'fornecedor']), 'erp', 'audesp', ...(!expense ? ['siconfi', 'diferenca', 'diferenca_erp_siconfi'] : []),
    'diferenca_erp_audesp', 'status', ...(!expense ? ['ausentes'] : [])]
  return <DataGrid endpoint="/api/conciliacao/detalhada" scope={`conciliacao:${block || 'Resumo'}`}
    query={params(scope, {agregado: grouped, pendencias: pending, ...(month ? {mes: month} : {}), ...(block ? {bloco: block} : {})})}
    revision={revision} essential={fields} revenue={block === 'Receitas'} conference={expense}
    toolbar={<>
      <PeriodSelect month={month} setMonth={setMonth} view="msc" closure={!block || block === 'Restos a Pagar'}/>
      {expense && <select aria-label="Nível de pareamento" value={String(grouped)} onChange={e => setGrouped(e.target.value === 'true')}>
        <option value="false">Lançamento a lançamento</option><option value="true">Por beneficiário + mês</option>
      </select>}
      <select aria-label="Filtrar pendências" value={pending} onChange={e => setPending(e.target.value)}>
        <option value="todos">Todos</option><option value="ok">OK</option><option value="divergentes">Divergentes</option><option value="ausentes">Ausentes</option>
      </select>
    </>}/>
}
