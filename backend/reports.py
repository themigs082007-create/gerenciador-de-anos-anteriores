import csv
import io
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from fastapi.responses import Response

from .ledger import BLOCKS, comparable, period_total, reconcile
from .grid import STANDARD, display
from .reconciliation import reconcile_detailed

SHEETS = ('Receitas', 'Empenhos', 'Liquidacoes', 'Pagamentos', 'Restos_a_Pagar')
HEADERS = ('origem', 'municipio', 'exercicio', 'mes', 'bloco', 'codigo_classificacao',
           'descricao_classificacao', 'orgao', 'fonte_recurso', 'evento', 'valor_liquido')


def money(amount):
    return Decimal(amount) / 100 if amount is not None else None


def export_row(row, city, year):
    return [row['fonte'].upper(), city, year, row['mes'], row['bloco'], row['codigo'],
            row['descricao'], row['orgao'], row['fonte_recurso'], row['evento'], money(row['centavos'])]


def csv_report(rows, city, year):
    stream = io.StringIO(newline='')
    writer = csv.writer(stream, delimiter=';')
    writer.writerow(HEADERS)
    for row in rows:
        data = export_row(row, city, year)
        data[-1] = f'{data[-1]:.2f}'.replace('.', ',')
        writer.writerow(data)
    return stream.getvalue().encode('utf-8-sig')


def tab(workbook, name, headers, rows, monetary=()):
    sheet = workbook.create_sheet(name)
    sheet.append(headers)
    for index, header in enumerate(sheet[1], 1):
        header.font = Font(bold=True, color='FFFFFF')
        header.fill = PatternFill('solid', fgColor='152C43')
        sheet.column_dimensions[get_column_letter(index)].width = max(16, min(44, len(str(header.value)) + 6))
    for index, row in enumerate(rows, 2):
        sheet.append(row)
        for col in range(1, len(headers) + 1):
            cell = sheet.cell(index, col)
            if cell.data_type == 'f':
                cell.data_type = 's'
        for col in monetary:
            sheet.cell(index, col).number_format = '"R$" #,##0.00;[Red]-"R$" #,##0.00'
    sheet.freeze_panes = 'B2'
    sheet.auto_filter.ref = sheet.dimensions


def finish(workbook):
    stream = io.BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def source_report(records, city, year, view):
    wb = Workbook()
    wb.remove(wb.active)
    periods = [12] if view == 'msce' else list(range(1, (6 if view == 'rreo' else 1 if view == 'dca' else 12) + 1))
    by_block = {block: [] for block in BLOCKS}
    for row in records:
        by_block[row['bloco']].append(row)
    if any(row['mes'] == 13 for row in by_block[BLOCKS[4]]):
        periods.append(13)
    summary = []
    for block, rows in by_block.items():
        totals = {}
        for row in rows:
            if comparable(row):
                totals[row['mes']] = totals.get(row['mes'], 0) + row['centavos']
        summary.append([block, *(money(totals.get(p)) for p in periods), money(period_total(totals, view, block))])
    tab(wb, 'Resumo_Mensal', ['Bloco', *('Encerramento' if p == 13 or view == 'msce' else f'Período {p:02}' for p in periods), 'Total'], summary,
        range(2, len(periods) + 3))
    for block, name in zip(BLOCKS, SHEETS):
        tab(wb, name, [*HEADERS, 'lote', 'conta_pcasp', 'fornecedor', 'exercicio_origem'],
            ([*export_row(row, city, year), row['lote'], row['conta'], row['fornecedor'], row['exercicio_origem']]
             for row in by_block[block]), (11,))
    return finish(wb)


def reconciliation_report(records):
    wb = Workbook()
    wb.remove(wb.active)
    sources = ('audesp', 'siconfi', 'erp')
    monthly = reconcile(records, sources)
    classified = reconcile(records, sources, classified=True)
    counts = [[name, sum(row['status'] == name for row in classified)] for name in ('OK', 'Divergente', 'Ausente')]
    tab(wb, 'Resumo Executivo', ['Classificações por período', 'Quantidade'], counts)
    headers = ('Período', 'Bloco', 'Classificação', 'AUDESP', 'SICONFI', 'ERP', 'SICONFI − AUDESP',
               'Diferença %', 'ERP − AUDESP', 'ERP − SICONFI', 'Status', 'Origens ausentes')
    for name, rows in (
        ('Divergências Mensais', [row for row in monthly if row['status'] != 'OK']),
        ('Divergências por Classificação', [row for row in classified if row['status'] != 'OK']),
        ('Itens Não Conciliados', [row for row in classified if row['ausentes']]),
    ):
        tab(wb, name, headers,
            ([row['mes'], row['bloco'], row['codigo'], *(money(row[s]) for s in sources),
              money(row['diferenca']), row['percentual'], money(row['diferenca_erp_audesp']),
              money(row['diferenca_erp_siconfi']), row['status'], ', '.join(row['ausentes'])] for row in rows),
            (4, 5, 6, 7, 9, 10))
    return finish(wb)


def detailed_report(records):
    wb = Workbook()
    wb.remove(wb.active)
    fields = ('mes', 'bloco', 'codigo', 'descricao', 'orgao', 'fornecedor', 'documento', 'beneficiario_erp', 'beneficiario_audesp',
              'erp', 'audesp', 'siconfi', 'diferenca_erp_audesp', 'diferenca_erp_siconfi', 'diferenca', 'status')
    headings = [STANDARD[field][0] for field in fields]
    sheets = ('Conciliacao_Receitas', 'Conciliacao_Empenhos', 'Conciliacao_Liquidacoes',
              'Conciliacao_Pagamentos', 'Conciliacao_Restos')

    def values(rows):
        for row in rows:
            yield [money(row.get(f)) if STANDARD[f][1] == 'moeda' else row.get(f) for f in fields]

    positions = tuple(i for i, field in enumerate(fields, 1) if STANDARD[field][1] == 'moeda')
    monthly = reconcile(records, ('audesp', 'siconfi', 'erp'))
    tab(wb, 'Resumo 3 Vias', headings, values(monthly), positions)
    for block, name in zip(BLOCKS, sheets):
        matched = reconcile_detailed(records, block)
        if block != BLOCKS[0]:
            matched.extend(dict(row, descricao='Conferência agregada do período') for row in monthly if row['bloco'] == block)
        tab(wb, name, headings, values(matched), positions)
    return finish(wb)


def grid_export(result, visible, format):
    fields = {c['chave']: c for c in result['colunas']}
    selected = [field for field in visible if field in fields]
    headers = [fields[field]['rotulo'] for field in selected]
    positions = [i for i, field in enumerate(selected, 1) if fields[field]['tipo'] == 'moeda'
                 and not field.startswith('raw__')]

    def rows():
        for row in result['linhas']:
            yield [money(row.get(field)) if i in positions else
                   display(row.get(field)) if isinstance(row.get(field), (list, dict)) else row.get(field)
                   for i, field in enumerate(selected, 1)]

    if format == 'csv':
        stream = io.StringIO(newline='')
        writer = csv.writer(stream, delimiter=';')
        writer.writerow(headers)
        for row in rows():
            writer.writerow([f'{v:.2f}'.replace('.', ',') if isinstance(v, Decimal) else v for v in row])
        content, mime = stream.getvalue().encode('utf-8-sig'), 'text/csv'
    else:
        wb = Workbook()
        wb.remove(wb.active)
        tab(wb, 'Visualização', headers, rows(), positions)
        content, mime = finish(wb), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    return Response(content, media_type=mime, headers={'Content-Disposition': f'attachment; filename="visualizacao.{format}"'})
