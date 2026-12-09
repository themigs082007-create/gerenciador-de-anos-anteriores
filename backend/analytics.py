from collections import defaultdict
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from . import storage
from .grid import STANDARD, TAXES, column, display, filter_row, flatten, matches
from .ledger import BLOCKS, comparable, key

router = APIRouter(prefix='/api/analytics')
Source = Literal['audesp', 'siconfi', 'erp']
Block = Literal['Receitas', 'Empenhos', 'Liquidações', 'Pagamentos', 'Restos a Pagar']
View = Literal['msc', 'rreo', 'dca']


@router.get('/evolucao-anual')
def annual(municipio: str, fonte: Source):
    result = {}
    for row in storage.annual_totals(municipio, fonte):
        result.setdefault(row['ano'], dict(ano=row['ano'], **dict.fromkeys(BLOCKS)))[row['bloco']] = row['valor']
    return {'linhas': list(result.values()), 'anos_receitas': [year for year, row in result.items() if row['Receitas'] is not None]}


@router.get('/top-receitas')
def top(municipio: str, exercicio: int, fonte: Source, limite: int = Query(10, ge=1, le=100)):
    categories, labels = defaultdict(int), {}
    view = 'msc'
    if fonte == 'siconfi':
        view = next((row['conjunto'] for row in storage.annual_totals(municipio, fonte)
                     if row['ano'] == exercicio and row['bloco'] == 'Receitas'), view)
    for row in storage.active_rows(municipio, exercicio, fonte, view, block='Receitas'):
        raw = row['bruto']
        description = row['descricao'] if fonte != 'siconfi' else (
            raw.get('descricao_classificacao') or raw.get('descricao_natureza_receita') or
            (row['descricao'] if view != 'msc' else ''))
        tax = next((tax for tax in TAXES if matches(description, tax, True)), None)
        label = tax or description or row['codigo'] or 'Sem classificação'
        identity = key(tax) if tax else row['codigo'] or key(label)
        categories[identity] += row['centavos']
        labels.setdefault(identity, label)
    ranked = sorted(categories.items(), key=lambda pair: (-pair[1], pair[0]))
    total = sum(categories.values())
    def item(label, value):
        return dict(nome=label, centavos=value, percentual=str((Decimal(value) * 100 / total).quantize(Decimal('.01'))) if total else None)
    return dict(linhas=[item(labels[k], v) for k, v in ranked[:limite]], total=total,
                demais=item('Demais receitas', sum(v for _, v in ranked[limite:])))


class BI(BaseModel):
    municipio: str
    fonte: Source
    visao: View = 'msc'
    bloco: Block = 'Receitas'
    exercicios: list[int] | Literal['todos'] = 'todos'
    dimensao: str = 'mes'
    serie: str = ''
    metrica: Literal['liquido', 'bruto', 'anulacoes', 'quantidade'] = 'liquido'
    limite: int | Literal['todos'] = 'todos'
    filtros_coluna: dict[str, str | list[str]] = Field(default_factory=dict)


@router.post('/bi')
def bi(spec: BI):
    years = storage.years(spec.municipio, spec.fonte, spec.visao, spec.bloco)
    selected = years if spec.exercicios == 'todos' else sorted(set(years) & set(spec.exercicios))
    metadata = {field: column(field) for field in STANDARD if field not in
                ('erp','audesp','siconfi','status','ausentes','beneficiario_erp','beneficiario_audesp')}
    values, weight = defaultdict(int), defaultdict(int)
    total = count = 0
    for year in selected:
        for original in storage.active_rows(spec.municipio, year, spec.fonte, spec.visao, spec.bloco):
            row = flatten(dict(original, ano=year))
            for field, value in row.items():
                if field.startswith('raw__') and field not in metadata:
                    metadata[field] = column(field, value)
            if not filter_row(row, spec.filtros_coluna, metadata):
                continue
            value = row['centavos']
            if spec.metrica == 'quantidade':
                value = 1
            elif not comparable(row) or spec.metrica == 'bruto' and value < 0 or spec.metrica == 'anulacoes' and value >= 0:
                continue
            category = display(row.get(spec.dimensao)) or 'Sem informação'
            series = (display(row.get(spec.serie)) or 'Sem informação') if spec.serie else ''
            values[category, series] += value
            weight[category] += abs(value)
            total += value
            count += 1
    ordered = sorted(weight, key=lambda v: (-weight[v], key(v)))
    if isinstance(spec.limite, int):
        ordered = ordered[:max(1, min(500, spec.limite))]
    if spec.dimensao in ('ano', 'mes'):
        ordered.sort(key=lambda value: (not value.isdecimal(), int(value) if value.isdecimal() else value))
    by_category = defaultdict(list)
    for (category, series), value in values.items():
        by_category[category].append(dict(categoria=category, serie=series, valor=value))
    return dict(anos=years, colunas=list(metadata.values()), total=total, quantidade=count,
                linhas=[item for category in ordered for item in sorted(by_category[category], key=lambda r: r['serie'])])
