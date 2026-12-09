import re
from collections import defaultdict

from .ledger import BLOCKS, classification, comparable, key, reconcile


def beneficiary(row):
    text = row.get('fornecedor', '')
    identifier = ''
    for candidate in (row.get('identificador', ''), text):
        match = re.search(r'(?<!\d)(?:\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}|\d{3}\.?\d{3}\.?\d{3}-?\d{2})(?!\d)', candidate)
        if match:
            identifier = re.sub(r'\D', '', match[0])
            break
    name = re.sub(r'(?<!\d)(?:\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}|\d{3}\.?\d{3}\.?\d{3}-?\d{2})(?!\d)', '', text)
    name = re.sub(r'(?:_(?:ltda|s_a|sa|eireli|epp|me|slu))+$', '', key(name))
    return name, identifier


def match_expenses(records, grouped):
    names = defaultdict(set)
    prepared = []
    for row in records:
        name, identifier = beneficiary(row)
        if name and identifier:
            names[name].add(identifier)
        prepared.append((row, name, identifier))
    sides = {'erp': [], 'audesp': []}
    groups = {}
    for row, name, identifier in prepared:
        if not identifier and len(names[name]) == 1:
            identifier = next(iter(names[name]))
        identity = identifier or name
        item = dict(row, pessoa=identity, documento=row.get('documento', ''), data_iso=row.get('data_iso', ''))
        if grouped and identity:
            signature = row['fonte'], row['mes'], identity
            if signature in groups:
                groups[signature]['centavos'] += row['centavos']
                continue
            groups[signature] = item
        sides[row['fonte']].append(item)

    left, right = sides['erp'], sides['audesp']
    remaining_left, remaining_right = set(range(len(left))), set(range(len(right)))
    pairs = []

    def match(signature, status, unique=False, compatible=lambda a, b: True):
        index_a, index_b = defaultdict(list), defaultdict(list)
        for items, indexes, index in ((left, remaining_left, index_a), (right, remaining_right, index_b)):
            for i in sorted(indexes):
                value = signature(items[i])
                if value is not None:
                    index[value].append(i)
        for sig in sorted(index_a.keys() & index_b.keys()):
            aa, bb = index_a[sig], index_b[sig]
            if unique and (len(aa) != 1 or len(bb) != 1):
                continue
            for i, j in zip(aa, bb):
                if compatible(left[i], right[j]):
                    pairs.append((left[i], right[j], status))
                    remaining_left.remove(i)
                    remaining_right.remove(j)

    def same_document(a, b):
        return not a['documento'] or not b['documento'] or key(a['documento']) == key(b['documento'])

    if not grouped:
        match(lambda r: (r['mes'], key(r['documento']), r['pessoa'], r['centavos'])
              if r['documento'] and r['pessoa'] else None, 'OK')
    match(lambda r: (r['mes'], r['pessoa'], r['centavos']) if r['pessoa'] else None, 'OK',
          compatible=same_document if not grouped else lambda a, b: True)
    if not grouped:
        match(lambda r: (r['mes'], key(r['documento']), r['centavos'], r['data_iso'])
              if r['documento'] and r['data_iso'] and r['pessoa'] else None, 'Divergência de Beneficiário', unique=True,
              compatible=lambda a, b: a['pessoa'] != b['pessoa'])
        match(lambda r: (r['mes'], key(r['documento']), r['pessoa'])
              if r['documento'] and r['pessoa'] else None, 'Divergência de Valor', unique=True)
    match(lambda r: (r['mes'], r['pessoa']) if r['pessoa'] else None, 'Divergência de Valor', unique=True,
          compatible=lambda a, b: a['centavos'] != b['centavos'] and (grouped or same_document(a, b)))
    pairs += [(left[i], None, 'Só no Sistema Contábil') for i in sorted(remaining_left)]
    pairs += [(None, right[i], 'Só no AUDESP') for i in sorted(remaining_right)]
    return pairs


def reconcile_detailed(records, block, grouped=False):
    if block == BLOCKS[0]:
        codes = defaultdict(set)
        selected = [row for row in records if row['bloco'] == block]
        for row in selected:
            description = key(row.get('descricao'))
            if description and classification(row):
                codes[description].add(classification(row))
        labels, dimensions, normalized = {}, defaultdict(set), []
        for row in selected:
            description = key(row.get('descricao'))
            code = classification(row)
            if not code and len(codes[description]) == 1:
                code = next(iter(codes[description]))
            identity = code or description
            if identity:
                labels.setdefault(identity, row.get('descricao', ''))
                for field in ('orgao', 'fornecedor'):
                    if row.get(field):
                        dimensions[identity, field].add(row[field])
            normalized.append(dict(row, codigo=identity))
        result = reconcile(normalized, ('audesp', 'siconfi', 'erp'), classified=True)
        for row in result:
            identity = row['codigo']
            row.update(descricao=labels.get(identity, ''), **{
                field: ' · '.join(sorted(dimensions[identity, field])) for field in ('orgao', 'fornecedor')})
        return result

    selected = [row for row in records if row['bloco'] == block and row['fonte'] in ('erp', 'audesp') and comparable(row)]
    result = []
    for erp, audesp, status in match_expenses(selected, grouped):
        ref = erp or audesp
        erp_amount = erp['centavos'] if erp else None
        tce = audesp['centavos'] if audesp else None
        result.append(dict(id=ref.get('id', 0), mes=ref['mes'], data_iso=ref.get('data_iso'), bloco=block,
                           codigo=ref['codigo'], descricao=ref['descricao'], documento=ref.get('documento'),
                           fornecedor=ref.get('fornecedor', ''), beneficiario_erp=(erp or {}).get('fornecedor'),
                           beneficiario_audesp=(audesp or {}).get('fornecedor'), erp=erp_amount, audesp=tce,
                           siconfi=None, diferenca=None, diferenca_erp_siconfi=None,
                           diferenca_erp_audesp=erp_amount - tce if erp and audesp else None, status=status))
    return result
