import json
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from .ledger import BLOCKS, cents, comparable, iso_date, key, period_total

STANDARD = {
    'ano': ('Exercício', 'numero'), 'mes': ('Período', 'numero'), 'data_iso': ('Data', 'data'),
    'codigo': ('Código de classificação', 'texto'), 'descricao': ('Descrição', 'texto'),
    'evento': ('Evento', 'texto'), 'centavos': ('Valor líquido', 'moeda'),
    'fornecedor': ('Beneficiário', 'texto'), 'orgao': ('Órgão', 'texto'), 'fonte_recurso': ('Fonte de recurso', 'texto'),
    'documento': ('Empenho / documento', 'texto'), 'identificador': ('CPF / CNPJ', 'texto'),
    'conta': ('Conta PCASP', 'texto'), 'bloco': ('Bloco', 'texto'), 'lote': ('Lote', 'numero'),
    'exercicio_origem': ('Exercício de origem', 'texto'), 'tipo_rp': ('Tipo de restos a pagar', 'texto'),
    'beneficiario_erp': ('Beneficiário · Sistema Contábil', 'texto'), 'beneficiario_audesp': ('Beneficiário · AUDESP', 'texto'),
    'erp': ('Sistema Contábil', 'moeda'), 'audesp': ('AUDESP', 'moeda'), 'siconfi': ('SICONFI', 'moeda'),
    'diferenca': ('SICONFI − AUDESP', 'moeda'), 'diferenca_erp_audesp': ('ERP − AUDESP', 'moeda'),
    'diferenca_erp_siconfi': ('ERP − SICONFI', 'moeda'), 'status': ('Status', 'texto'),
    'ausentes': ('Origens ausentes', 'texto'), 'quantidade': ('Lançamentos', 'numero'),
    'valor_bruto': ('Bruto', 'moeda'), 'anulacoes': ('Anulações', 'moeda'),
    'funcao': ('Função', 'texto'), 'subfuncao': ('Subfunção', 'texto'), 'aplicacao': ('Aplicação', 'texto'),
    'categoria': ('Categoria', 'texto'), 'grupo': ('Origem da receita', 'texto'), 'especie': ('Espécie', 'texto'),
    'rubrica': ('Rubrica', 'texto'), 'alinea': ('Alínea', 'texto'), 'subalinea': ('Subalínea', 'texto'),
}
TAXES = {
    'IPTU': ('iptu', 'propriedade_predial_e_territorial_urbana'),
    'ISS': ('iss', 'issqn', 'servicos_de_qualquer_natureza'),
    'ITBI': ('itbi', 'transmissao_inter_vivos', 'transmissao_intervivos'),
    'IPVA': ('ipva', 'propriedade_de_veiculos_automotores'),
    'ICMS': ('icms', 'circulacao_de_mercadorias'),
    'FPM': ('fpm', 'fundo_de_participacao_dos_municipios'),
    'Taxas': ('taxas', 'taxa'),
}


def display(value):
    if value is None:
        return ''
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


def matches(value, term, revenue=False):
    needle, haystack = key(term), key(display(value))
    if revenue:
        for label, aliases in TAXES.items():
            if needle in (key(label), 'issqn' if label == 'ISS' else key(label)):
                return any(f'_{alias}_' in f'_{haystack}_' for alias in aliases)
    return needle in haystack


def flatten(row):
    return {**row, **{f'raw__{k}': v for k, v in row.get('bruto', {}).items()}}


def column(field, sample=None):
    if field in STANDARD:
        label, kind = STANDARD[field]
    else:
        label = field.removeprefix('raw__')
        slug = key(label)
        kind = ('data' if slug.startswith(('dt_', 'data_')) or slug == 'data' else
                'moeda' if slug.startswith(('vl_', 'valor_')) or slug == 'valor' else
                'numero' if isinstance(sample, (int, float, Decimal)) and not isinstance(sample, bool) else 'texto')
    return dict(chave=field, rotulo=label, tipo=kind, origem='bruto' if field.startswith('raw__') else 'padrao')


def sortable(field, value, kind):
    try:
        if kind == 'moeda':
            return cents(value) if field.startswith('raw__') else int(value)
        if kind == 'numero':
            return Decimal(str(value))
        if kind == 'data':
            return iso_date(value) or str(value)
    except (ValueError, TypeError, InvalidOperation):
        return None
    return key(display(value))


def filter_row(row, filters, metadata=None):
    revenue = row.get('bloco') == BLOCKS[0]
    for field, condition in filters.items():
        value = row.get(field)
        terms = condition if isinstance(condition, list) else [condition]
        meta = metadata.get(field) if metadata else None
        kind = (meta or column(field, value))['tipo']

        def hit(term):
            if '..' in term and kind in ('moeda', 'numero', 'data'):
                start, _, end = term.partition('..')
                try:
                    bounds = [cents(v) if kind == 'moeda' else sortable(field, v, kind) if v else None
                              for v in (start, end) if v]
                    low = bounds[0] if start else None
                    high = bounds[-1] if end else None
                    current = sortable(field, value, kind)
                    return current is not None and (low is None or current >= low) and (high is None or current <= high)
                except (ValueError, TypeError, IndexError):
                    return False
            text = display(value)
            if kind == 'moeda' and not field.startswith('raw__') and value is not None:
                text = f'{Decimal(value) / 100:.2f}'
            return matches(text, term, revenue)
        if terms and not any(hit(term) for term in terms):
            return False
    return True


def parse_filters(value):
    data = json.loads(value)
    if not isinstance(data, dict) or any(not isinstance(v, str) and
        (not isinstance(v, list) or any(not isinstance(x, str) for x in v)) for v in data.values()):
        raise ValueError('Filtros inválidos')
    return data


def query(records, filters, ordenar='mes', desc=False, mes=None, busca='', grouped=False, view='msc',
          legacy=None, exact=False, pending='todos', standard=()):
    metadata = {field: column(field) for field in standard}
    options = defaultdict(dict)
    rows, totals, months = [], dict(bruto=0, anulacoes=0, liquido=0), defaultdict(int)
    for original in records:
        row = flatten(original)
        for field, value in row.items():
            if field not in STANDARD and not field.startswith('raw__'):
                continue
            if field not in metadata:
                metadata[field] = column(field, value)
            if value not in (None, '') and len(options[field]) < 300:
                options[field].setdefault(display(value), None)
        if mes is not None and row['mes'] != mes:
            continue
        if pending != 'todos':
            status = row.get('status', '')
            absent = status.startswith(('Só no', 'Ausente'))
            if not {'ok': status == 'OK', 'ausentes': absent, 'divergentes': status != 'OK' and not absent}.get(pending):
                continue
        if legacy and any((display(row.get(field)) != value if exact else not matches(row.get(field), value))
                          for field, value in legacy.items()):
            continue
        if busca and not matches(' '.join(display(v) for k, v in row.items() if k != 'bruto'), busca, row.get('bloco') == BLOCKS[0]):
            continue
        if not filter_row(row, filters, metadata):
            continue
        if 'centavos' in row and comparable(row):
            value = row['centavos']
            totals['liquido'] += value
            totals['bruto' if value >= 0 else 'anulacoes'] += value
            months[row['mes']] += value
        rows.append(row)
    if grouped:
        groups = {}
        for row in rows:
            identity = tuple(row.get(field) for field in ('mes', 'codigo', 'descricao', 'fornecedor', 'orgao', 'fonte_recurso', 'evento'))
            group = groups.setdefault(identity, {**{field: row.get(field) for field in metadata if field in STANDARD},
                                                 'centavos': 0, 'quantidade': 0, 'valor_bruto': 0, 'anulacoes': 0})
            value = row['centavos']
            group['centavos'] += value
            group['valor_bruto' if value >= 0 else 'anulacoes'] += value
            group['quantidade'] += 1
        rows = list(groups.values())
        metadata.update({field: column(field) for field in ('quantidade', 'valor_bruto', 'anulacoes')})
    rows.sort(key=lambda row: (row.get('mes', 0), row.get('data_iso') or '', row.get('id', 0)))
    if ordenar != 'mes' or desc:
        kind = metadata.get(ordenar, column(ordenar))['tipo']
        known, missing = [], []
        for row in rows:
            value = sortable(ordenar, row.get(ordenar), kind)
            if value is None or value == '':
                missing.append(row)
            else:
                known.append((value, row))
        known.sort(key=lambda item: item[0], reverse=desc)
        rows = [row for _, row in known] + missing
    if view == 'rreo' and rows and rows[0].get('bloco') == BLOCKS[4]:
        totals['liquido'] = period_total(months, view, BLOCKS[4])
    return dict(linhas=rows, quantidade=len(rows), totais=totals, colunas=list(metadata.values()),
                opcoes_coluna={field: sorted(values, key=key) for field, values in options.items()})
