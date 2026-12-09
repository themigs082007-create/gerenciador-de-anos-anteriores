import csv
import io
import json
import re
import unicodedata
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import lru_cache
from pathlib import Path

from openpyxl import load_workbook

BLOCKS = ('Receitas', 'Empenhos', 'Liquidações', 'Pagamentos', 'Restos a Pagar')
MONTHS = 'Janeiro Fevereiro Março Abril Maio Junho Julho Agosto Setembro Outubro Novembro Dezembro'.split()
CONFIG = Path(__file__).parent / 'config' / 'siconfi_pcasp_mapping.json'
FIELDS = ('orgao', 'fonte_recurso', 'aplicacao', 'funcao', 'subfuncao', 'fornecedor',
          'categoria', 'grupo', 'especie', 'rubrica', 'alinea', 'subalinea', 'exercicio_origem', 'tipo_rp')
MAX_FILE = 128 * 1024 * 1024
ERP_DATASETS = dict(zip(('receitas', 'empenhos', 'liquidacoes', 'pagamentos', 'restos'), BLOCKS))
DATE_FIELDS = ('dt_emissao_despesa', 'dt_emissao', 'dt_empenho', 'data_emissao', 'data_pagamento',
               'dt_pagamento', 'dt_liquidacao', 'data_liquidacao', 'data', 'dt_referencia', 'data_referencia')


def iso_date(value, excel=False):
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    value = str(value or '').strip()
    for width, pattern in ((10, '%Y-%m-%d'), (10, '%d/%m/%Y'), (8, '%d/%m/%y')):
        try:
            return datetime.strptime(value[:width].split(' ')[0], pattern).date().isoformat()
        except ValueError:
            pass
    if excel and re.fullmatch(r'[0-9]{4,6}(?:\.[0-9]+)?', value):
        return (date(1899, 12, 30) + timedelta(days=int(Decimal(value)))).isoformat()
    return ''


def record_identity(raw):
    row = {key(k): v for k, v in raw.items()}
    return dict(data_iso=iso_date(pick(row, *DATE_FIELDS)),
                documento=str(pick(row, 'nr_empenho', 'numero_empenho', 'documento')),
                identificador=str(pick(row, 'id_fornecedor', 'id_credor', 'identificador_despesa', 'cpf_cnpj', 'cnpj', 'cpf')))


def key(value):
    return normalized_text(str(value or ''))


@lru_cache(maxsize=8192)
def normalized_text(value):
    value = unicodedata.normalize('NFKD', value).encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z0-9]+', '_', value.lower()).strip('_')


def pick(row, *names):
    return next((row[name] for name in names if row.get(name) not in (None, '')), '')


def cents(value):
    if isinstance(value, bool) or value is None:
        raise ValueError('Valor monetário inválido')
    value = str(value).strip().replace('R$', '').replace('\u00a0', '').replace(' ', '')
    if value.startswith('(') and value.endswith(')'):
        value = '-' + value[1:-1]
    if ',' in value:
        if not re.fullmatch(r'[+-]?(?:[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+),[0-9]+', value):
            raise ValueError(f'Valor monetário inválido: {value}')
        value = value.replace('.', '').replace(',', '.')
    elif not re.fullmatch(r'[+-]?[0-9]+(?:\.[0-9]+)?', value):
        raise ValueError(f'Valor monetário inválido: {value}')
    try:
        result = int((Decimal(value) * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
        if abs(result) >= 2**53:
            raise ValueError('Valor excede o limite de precisão da interface')
        return result
    except InvalidOperation as exc:
        raise ValueError(f'Valor monetário inválido: {value}') from exc


def period(value, maximum=12):
    name = key(value)
    if str(value).strip().startswith('-'):
        raise ValueError(f'Período inválido: {value}')
    named = {key(month): n for n, month in enumerate(MONTHS, 1)}
    number = named.get(name)
    if number is None:
        match = re.fullmatch(r'([0-9]{1,2})(?:_0*|_bimestre|_mes)?', name)
        number = int(match[1]) if match else 0
    if not 1 <= number <= maximum:
        raise ValueError(f'Período inválido: {value}')
    return number


EVENTS = {
    **dict.fromkeys(('empenhado', 'empenho', 'valor_empenhado', 'reforco', 'reforco_de_empenho'), (BLOCKS[1], 1)),
    **dict.fromkeys(('anulacao', 'anulacao_de_empenho', 'anulacao_empenho'), (BLOCKS[1], -1)),
    **dict.fromkeys(('liquidado', 'liquidacao', 'valor_liquidado'), (BLOCKS[2], 1)),
    **dict.fromkeys(('anulacao_de_liquidacao', 'anulacao_liquidacao', 'estorno_de_liquidacao'), (BLOCKS[2], -1)),
    **dict.fromkeys(('pago', 'pagamento', 'valor_pago'), (BLOCKS[3], 1)),
    **dict.fromkeys(('anulacao_de_pagamento', 'anulacao_pagamento', 'estorno_de_pagamento'), (BLOCKS[3], -1)),
}
ALIASES = {key(name): name for name in BLOCKS}
ALIASES.update({event: block for event, (block, _) in EVENTS.items()})
ALIASES.update(receita=BLOCKS[0], receita_realizada=BLOCKS[0], restos=BLOCKS[4], rp=BLOCKS[4])


def read_csv(content):
    for encoding in ('utf-8-sig', 'cp1252', 'latin-1'):
        try:
            decoded = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if not decoded.strip():
        raise ValueError('CSV vazio')
    first_line = decoded.lstrip().splitlines()[0]
    delimiter = max((';', ','), key=lambda d: len(next(csv.reader([first_line], delimiter=d))))
    reader = csv.DictReader(io.StringIO(decoded), delimiter=delimiter)
    columns = reader.fieldnames or []
    if not columns or len({key(c) for c in columns}) != len(columns):
        raise ValueError('Cabeçalhos ausentes ou duplicados')
    rows = []
    for row in reader:
        if None in row or any(value is None for value in row.values()):
            raise ValueError(f'CSV irregular na linha {reader.line_num}')
        rows.append(row)
    return columns, rows


def read_file(name, content, source):
    if len(content) > MAX_FILE:
        raise ValueError('Arquivo excede 128 MiB')
    suffix = Path(name).suffix.lower()
    if suffix == '.csv':
        return [(name, *read_csv(content))]
    if suffix == '.zip' and source in ('audesp', 'erp'):
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            extensions = ('.csv', '.xlsx') if source == 'erp' else ('.csv',)
            files = [entry for entry in archive.infolist() if entry.filename.lower().endswith(extensions)]
            if not files or sum(entry.file_size for entry in files) > MAX_FILE:
                raise ValueError('ZIP sem CSV ou conteúdo expandido acima de 128 MiB')
            return [doc for entry in files for doc in read_file(entry.filename, archive.read(entry), source)]
    if suffix == '.xls' and source == 'erp':
        import xlrd
        try:
            book = xlrd.open_workbook(file_contents=content)
            sheet = book.sheet_by_index(0)
            headers = [str(v).strip() for v in sheet.row_values(0)]
            if not headers or '' in headers or len(set(headers)) != len(headers):
                raise ValueError('A primeira planilha precisa de cabeçalhos únicos e preenchidos')
            rows = []
            for n in range(1, sheet.nrows):
                cells = [xlrd.xldate_as_datetime(cell.value, book.datemode) if cell.ctype == xlrd.XL_CELL_DATE
                         else cell.value for cell in sheet.row(n)]
                if any(value != '' for value in cells):
                    rows.append(dict(zip(headers, cells)))
            return [(name, headers, rows)]
        except (xlrd.XLRDError, IndexError) as exc:
            raise ValueError(f'Arquivo XLS inválido: {exc}') from exc
    if suffix == '.xlsx' and source == 'erp':
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > MAX_FILE:
                raise ValueError('Excel expandido acima de 128 MiB')
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        try:
            rows = workbook.active.values
            columns = [str(cell or '') for cell in next(rows, ())]
            if not columns or '' in columns or len(set(columns)) != len(columns):
                raise ValueError('A primeira aba precisa de cabeçalhos únicos e preenchidos')
            return [(name, columns, [dict(zip(columns, row)) for row in rows if any(v is not None for v in row)])]
        finally:
            workbook.close()
    raise ValueError('Formato incompatível com a origem')


def record(block, value, raw, code='', desc='', event='', account='', **dims):
    return dict(bloco=block, centavos=value, codigo=str(code or ''), descricao=str(desc or ''),
                evento=str(event or ''), conta=str(account or ''),
                **{field: str(dims.get(field) or '') for field in FIELDS}, bruto=raw)


def split_code(value):
    match = re.match(r'^\s*([0-9][0-9.]*)\s*[-–]\s*(.*)$', str(value))
    if match:
        return match[1].replace('.', ''), match[2]
    return (str(value).replace('.', ''), '') if re.fullmatch(r'[0-9.]+', str(value)) else ('', str(value))


def audesp(raw, dataset):
    row = {key(k): v for k, v in raw.items()}
    dims = dict(
        orgao=pick(row, 'orgao', 'nm_orgao', 'ds_orgao'),
        fonte_recurso=pick(row, 'ds_fonte_recurso', 'fonte_recurso', 'fonte_de_recurso'),
        aplicacao=pick(row, 'ds_cd_aplicacao_fixo', 'codigo_de_aplicacao', 'cod_aplicacao_fixo'),
        funcao=pick(row, 'ds_funcao', 'funcao', 'ds_funcao_governo', 'funcao_de_governo'),
        subfuncao=pick(row, 'ds_subfuncao', 'subfuncao', 'ds_subfuncao_governo', 'subfuncao_de_governo'),
        fornecedor=pick(row, 'nm_fornecedor', 'fornecedor', 'nome_do_credor', 'ds_despesa'),
        categoria=pick(row, 'ds_categoria', 'categoria', 'categoria_economica'),
        grupo=pick(row, 'ds_origem', 'origem_receita', 'origem', 'ds_subcategoria'),
        especie=pick(row, 'ds_especie', 'especie', 'ds_fonte'),
        rubrica=pick(row, 'ds_rubrica', 'rubrica', 'ds_d1'),
        alinea=pick(row, 'ds_alinea', 'alinea', 'ds_dd2'),
        subalinea=pick(row, 'ds_subalinea', 'subalinea', 'ds_tipo', 'ds_d3'),
        exercicio_origem=pick(row, 'exercicio_origem', 'ano_empenho', 'exercicio_empenho', 'ano_inscricao'),
    )
    if dataset == 'receitas':
        code, desc = split_code(dims['subalinea'] or dims['alinea'])
        return [record(BLOCKS[0], cents(pick(row, 'vl_arrecadacao', 'arrecadacao', 'valor_arrecadado', 'valor_liquido')),
                       raw, pick(row, 'codigo_classificacao', 'natureza_receita') or code,
                       pick(row, 'descricao_classificacao') or desc, 'Arrecadação', **dims)]
    event = pick(row, 'evento', 'tipo_evento', 'tp_despesa')
    code, desc = split_code(pick(row, 'subelemento', 'ds_subelemento', 'ds_elemento', 'elemento',
                                 'ds_natureza_despesa', 'natureza_despesa'))
    code = pick(row, 'codigo_classificacao', 'cd_natureza_despesa', 'cd_elemento') or code
    desc = pick(row, 'descricao_classificacao') or desc
    if dataset == 'despesas':
        if key(event) not in EVENTS:
            raise ValueError(f'Evento AUDESP sem regra de sinal: {event!r}')
        block, sign = EVENTS[key(event)]
        value = cents(pick(row, 'vl_despesa', 'valor_despesa', 'valor', 'valor_liquido'))
        return [record(block, sign * abs(value), raw, code, desc, event, **dims)]
    official = {k: v for k, v in row.items() if k.endswith(('_rp_proc', '_rp_nao_proc'))}
    if official:
        result = []
        for suffix, kind in (('rp_proc', 'Processados'), ('rp_nao_proc', 'Não processados')):
            for field, label in (
                ('inscrito', 'Inscritos'), ('saldo_inicial', 'Saldo inicial'), ('cancelado', 'Cancelados'),
                ('pago', 'Pagos'), ('estorno_pago', 'Estorno de pagamentos'),
                ('liquidado', 'Liquidados'), ('estorno_liquidado', 'Estorno de liquidações'),
            ):
                value = official.get(f'vl_{field}_{suffix}')
                if value not in (None, '') and (amount := cents(value)):
                    result.append(record(BLOCKS[4], amount, raw, code, desc, label, tipo_rp=kind, **dims))
        return result
    components = {
        'Inscritos': ('vl_inscrito', 'vl_inscricao', 'valor_inscrito', 'inscritos'),
        'Liquidados': ('vl_liquidado', 'vl_liquidacao', 'valor_liquidado', 'liquidados'),
        'Pagos': ('vl_pago', 'vl_pagamento', 'valor_pago', 'pagos'),
        'Cancelados': ('vl_cancelado', 'vl_cancelamento', 'valor_cancelado', 'cancelados'),
        'Saldo': ('vl_saldo', 'saldo', 'valor_liquido', 'saldo_a_pagar'),
    }
    result = [record(BLOCKS[4], cents(value), raw, code, desc, label, **dims)
              for label, aliases in components.items() if (value := pick(row, *aliases)) != '']
    if not result:
        raise ValueError(f'Campos de Restos a Pagar desconhecidos: {list(row)}')
    return result


def mapping():
    return json.loads(CONFIG.read_text(encoding='utf-8'))


def siconfi(raw, dataset, config):
    row = {key(k): v for k, v in raw.items()}
    if dataset in ('msc', 'msce'):
        account = str(pick(row, 'conta_contabil', 'co_conta_contabil')).replace('.', '')
        if not account or 'tipo_valor' not in row or 'valor' not in row or 'natureza_conta' not in row:
            raise ValueError(f'Campos MSC incompatíveis: {list(row)}')
        if str(row['tipo_valor']).lower() != 'period_change':
            return []
        direct = {kind: pick(row, alias, kind.lower()) for kind, alias in (
            ('NR', 'natureza_receita'), ('ND', 'natureza_despesa'), ('FR', 'fonte_recursos'),
            ('PO', 'poder_orgao'), ('FF', 'funcao'), ('SF', 'subfuncao'), ('AI', 'ano_inscricao'),
        )}
        for index in range(1, 7):
            kind = pick(row, f'ic{index}', f'tipo_ic{index}')
            if kind in direct:
                direct[kind] = pick(row, f'ic{index}_valor', f'valor_ic{index}') or direct[kind]
        rules = [rule for rule in config['msc'] if account.startswith(rule['prefixo'])]
        if not rules:
            return []
        nature = str(row['natureza_conta']).upper()
        if nature not in ('D', 'C'):
            raise ValueError(f'Natureza MSC inválida: {nature}')
        value = cents(row['valor'])
        code = direct['NR'] if account.startswith('621') else direct['ND']
        longest = max(len(rule['prefixo']) for rule in rules)
        return [record(rule['bloco'], abs(value) * (1 if nature == rule['natureza'] else -1),
                       raw, code, rule['descricao'], rule.get('evento', 'Movimento'), account,
                       orgao=direct['PO'], fonte_recurso=direct['FR'], funcao=direct['FF'],
                       subfuncao=direct['SF'], exercicio_origem=direct['AI'], tipo_rp=rule.get('tipo_rp'))
                for rule in rules if len(rule['prefixo']) == longest]
    if 'valor' not in row or 'anexo' not in row or 'coluna' not in row:
        raise ValueError(f'Campos {dataset.upper()} incompatíveis: {list(row)}')
    annex, column, account = (key(pick(row, field)) for field in ('anexo', 'coluna', 'cod_conta'))
    for rule in config[dataset]:
        if (re.fullmatch(rule['anexo'], annex) and re.fullmatch(rule['coluna'], column)
                and re.fullmatch(rule['conta'], account)
                and re.fullmatch(rule.get('rotulo_conta', '.*'), key(row.get('conta')))):
            return [record(rule['bloco'], cents(row['valor']) * rule.get('sinal', 1), raw, '',
                           row.get('conta'), rule.get('evento', row['coluna']), row.get('cod_conta'),
                           tipo_rp=rule.get('tipo_rp') or (
                               'Não processados' if 'nao_processados' in column or account.startswith('restosapagarnaoprocessados')
                               else 'Processados' if 'processados' in column or account.startswith('restosapagarprocessados')
                               else ''
                           ))]
    return []


def federal_entries(raw, dataset, config, month, previous=None):
    rows = [entry for item in raw for entry in siconfi(item, dataset, config)]
    if dataset != 'rreo' or month == 1:
        return rows
    paid = [row for row in rows if row['bloco'] == BLOCKS[3]]
    if not paid:
        return rows
    prior = [entry for item in (previous or []) for entry in siconfi(item, dataset, config)
             if entry['bloco'] == BLOCKS[3]]
    if not prior:
        return [row for row in rows if row['bloco'] != BLOCKS[3]]
    return [*rows, *(dict(row, centavos=-row['centavos'], evento='Acumulado anterior deduzido') for row in prior)]


def erp(raw, columns, dataset='erp'):
    row = {field: raw.get(column) for field, column in columns.items()}
    block = ERP_DATASETS.get(dataset) or ALIASES.get(key(row.get('bloco')))
    if not block:
        raise ValueError(f"Bloco ERP desconhecido: {row.get('bloco')}")
    day = iso_date(row['mes'], excel=True)
    month = int(day[5:7]) if day else period(row['mes'], 13 if block == BLOCKS[4] else 12)
    event = str(row.get('evento') or '')
    value = cents(row['valor'])
    if event.strip().startswith('-') or key(event).startswith(('anula', 'estorno', 'cancel', 'negativ')):
        value = -abs(value)
    entry = record(block, value, raw, row.get('codigo'), row.get('descricao'), event or 'ERP',
                   fornecedor=row.get('fornecedor'), orgao=row.get('orgao'))
    entry.update(data_iso=day, documento=str(row.get('documento') or ''), identificador=str(row.get('identificador') or ''))
    return month, entry


def comparable(row):
    return row['bloco'] != BLOCKS[4] or row.get('fonte') == 'erp' or row['evento'] in ('Inscritos', 'Saldo informado', 'ERP')


def period_total(months, view, block):
    if not months:
        return None
    if view == 'rreo' and block == BLOCKS[4]:
        return months[max(months)]
    return sum(months.values())


def classification(row):
    code = str(row['codigo']).strip()
    return re.sub(r'[\s.\-]', '', code).upper()


def reconcile(records, sources, classified=False):
    values = defaultdict(dict)
    for row in records:
        source = row['fonte']
        if source not in sources or not comparable(row):
            continue
        code = classification(row) if classified else ''
        # A missing classification has no cross-source identity.
        identity = code or (f'[{source}: sem código]' if classified else '')
        group = values[row['mes'], row['bloco'], identity]
        group[source] = group.get(source, 0) + row['centavos']
    result = []
    for (month, block, code), totals in sorted(values.items()):
        missing = [source for source in sources if source not in totals]
        base = totals.get(sources[0])
        other = totals.get(sources[1])
        diff = other - base if other is not None and base is not None else None
        pct = str((Decimal(diff) * 100 / abs(base)).quantize(Decimal('.01'))) if diff is not None and base else None
        result.append(dict(mes=month, bloco=block, codigo=code, **{source: totals.get(source) for source in sources},
                           diferenca=diff, percentual=pct, ausentes=missing,
                           status='Ausente' if missing else 'OK' if len(set(totals.values())) == 1 else 'Divergente',
                           diferenca_erp_audesp=(totals['erp'] - base if 'erp' in totals and base is not None else None),
                           diferenca_erp_siconfi=(totals['erp'] - other if 'erp' in totals and other is not None else None)))
    return result
