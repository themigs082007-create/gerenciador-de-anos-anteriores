import json
import uuid
import zipfile
from collections import defaultdict
from contextlib import asynccontextmanager
from typing import Literal

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import storage
from .connectors import JOBS, sync
from .ledger import (BLOCKS, ERP_DATASETS, FIELDS, MAX_FILE, audesp, comparable, erp, federal_entries, key, mapping,
                     period, period_total, read_file, reconcile)
from .reports import csv_report, detailed_report, grid_export, reconciliation_report, source_report
from .grid import STANDARD, parse_filters, query
from .reconciliation import reconcile_detailed
from .analytics import router as analytics_router
from .preferences import router as preferences_router

load_dotenv(storage.ROOT / '.env')
Source = Literal['audesp', 'siconfi', 'erp']
PublicSource = Literal['audesp', 'siconfi']
View = Literal['msc', 'msce', 'rreo', 'dca']
Policy = Literal['ask', 'replace', 'keep']
ERP_FIELDS = {'mes', 'bloco', 'codigo', 'descricao', 'valor', 'fornecedor', 'documento', 'evento', 'orgao', 'identificador'}


@asynccontextmanager
async def lifespan(app):
    storage.init()
    yield


app = FastAPI(title='Conciliação Contábil Municipal', version='1.0.0', lifespan=lifespan)


class SyncRequest(BaseModel):
    fonte: PublicSource
    municipio: str = Field(pattern=r'^\d{7}$')
    slug: str = Field(pattern=r'^[a-z0-9-]+$', max_length=100)
    exercicio: int = Field(ge=1900, le=2200)
    periodos: list[int] = Field(min_length=1, max_length=12)
    visao: View = 'msc'
    politica: Policy = 'ask'
    forcar: bool = False


@app.post('/api/sync', status_code=202)
async def start_sync(spec: SyncRequest, tasks: BackgroundTasks):
    if any(not 1 <= month <= 12 for month in spec.periodos):
        raise HTTPException(422, 'Selecione meses de 1 a 12')
    if any(value['status'] == 'executando' and value['escopo'] == (spec.fonte, spec.municipio, spec.exercicio)
           for value in JOBS.values()):
        raise HTTPException(409, 'Já existe uma sincronização para essa origem e exercício')
    if len(JOBS) >= 100:
        finished = next((job for job, value in JOBS.items() if value['status'] != 'executando'), None)
        if finished:
            del JOBS[finished]
    job = uuid.uuid4().hex
    JOBS[job] = dict(status='executando', total=0, concluidos=0, falhas=0, conflito=False, logs=[],
                     escopo=(spec.fonte, spec.municipio, spec.exercicio))
    tasks.add_task(sync, job, spec)
    return {'id': job}


@app.get('/api/sync/{job}')
async def sync_state(job: str):
    if job not in JOBS:
        raise HTTPException(404, 'Sincronização não encontrada')
    return JOBS[job]


@app.get('/api/lotes')
def batches(municipio: str, exercicio: int):
    return storage.lots(municipio, exercicio)


@app.get('/api/lotes/{batch}/payload')
def batch_payload(batch: int):
    try:
        return storage.lot_payload(batch)
    except KeyError as exc:
        raise HTTPException(404, 'Lote não encontrado') from exc


@app.get('/api/comparar-lotes')
def compare_versions(a: int, b: int):
    try:
        return reconcile(storage.version_records(a, b), ('a', 'b'))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post('/api/lotes/{batch}/ativar')
def activate_batch(batch: int):
    try:
        storage.activate(batch)
    except KeyError as exc:
        raise HTTPException(404, 'Lote não encontrado') from exc
    return {'id': batch}


async def uploaded(file, source):
    content = await file.read(MAX_FILE + 1)
    try:
        return read_file(file.filename or '', content, source)
    except (ValueError, OSError, zipfile.BadZipFile) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post('/api/importar/preview')
async def preview(fonte: Source = Form(), arquivo: UploadFile = File()):
    documents = await uploaded(arquivo, fonte)
    return [{'arquivo': name, 'colunas': cols, 'amostra': rows[:5], 'registros': len(rows)}
            for name, cols, rows in documents]


@app.get('/api/perfis')
def profiles(conjunto: str = 'erp'):
    conjunto = 'erp' if conjunto == 'geral' else conjunto
    with storage.database() as conn:
        return {row['nome']: json.loads(row['colunas']) for row in conn.execute(
            'SELECT * FROM perfis WHERE conjunto=? ORDER BY nome', (conjunto,))}


def resolve_period(raw, dataset, fallback):
    row = {key(k): v for k, v in raw.items()}
    fields = ('mes', 'me_referencia', 'mes_referencia', 'periodo', 'mes_balancete', 'mes_ref_extenso')
    if dataset == 'dca':
        return 1
    if dataset == 'rreo':
        fields = ('periodo', 'nr_periodo', 'bimestre')
    value = next((row[name] for name in fields if row.get(name) not in (None, '')), fallback)
    return period(value, 6 if dataset == 'rreo' else 13 if dataset == 'restos' else 12)


@app.post('/api/importar')
async def import_file(
    fonte: Source = Form(), municipio: str = Form(pattern=r'^\d{7}$'), exercicio: int = Form(ge=1900, le=2200),
    conjunto: str = Form(), mes: int | None = Form(None), politica: Policy = Form('ask'),
    colunas: str = Form('{}'), perfil: str = Form('', max_length=100), arquivo: UploadFile = File(),
):
    conjunto = 'erp' if fonte == 'erp' and conjunto == 'geral' else conjunto
    valid = {'audesp': ('receitas', 'despesas', 'restos'), 'siconfi': ('msc', 'msce', 'rreo', 'dca'),
             'erp': ('erp', *ERP_DATASETS)}
    if conjunto not in valid[fonte]:
        raise HTTPException(422, 'Conjunto incompatível com a origem')
    documents = await uploaded(arquivo, fonte)
    groups = defaultdict(lambda: ([], []))
    warnings = []
    skipped = 0
    try:
        columns = json.loads(colunas)
        required = {'mes', 'valor'} | ({'bloco'} if conjunto == 'erp' else set())
        if fonte == 'erp':
            if not isinstance(columns, dict) or set(columns) - ERP_FIELDS:
                raise ValueError('Mapeamento ERP inválido')
            columns = {field: name for field, name in columns.items() if name}
        config = mapping() if fonte == 'siconfi' else None
        for filename, headers, rows in documents:
            if fonte == 'erp' and (not required.issubset(columns)
                                   or any(not isinstance(column, str) or column not in headers for column in columns.values())):
                raise ValueError('Associe Data/Mês, Valor e, para o conjunto geral, Tipo/Bloco')
            for number, raw in enumerate(rows, 2):
                try:
                    declared = next((v for k, v in raw.items() if key(k) in
                                     ('ano_balancete', 'ano_exercicio', 'exercicio', 'ano_referencia') and v), None)
                    if declared is not None and int(declared) != exercicio:
                        skipped += 1
                        continue
                    if fonte == 'erp':
                        month, entry = erp(raw, columns, conjunto)
                        if entry['data_iso'] and int(entry['data_iso'][:4]) != exercicio:
                            skipped += 1
                            continue
                        entries = [entry]
                    else:
                        month = resolve_period(raw, conjunto, mes)
                        entries = audesp(raw, conjunto) if fonte == 'audesp' else []
                    payload, normalized = groups[month]
                    payload.append(raw)
                    normalized.extend(entries)
                except ValueError as exc:
                    raise ValueError(f'{filename}, linha {number}: {exc}') from exc
        if not groups:
            raise ValueError('O arquivo não contém lançamentos do exercício selecionado')
        if skipped:
            warnings.append(f'{skipped:,} registros pertencem a outros exercícios e ficaram fora desta carga')
        result = []
        with storage.database() as conn:
            conn.execute('BEGIN IMMEDIATE')
            for month, (payload, normalized) in sorted(groups.items()):
                if fonte == 'siconfi':
                    previous = groups.get(month - 1, ([], []))[0]
                    if conjunto == 'rreo' and month > 1 and not previous:
                        previous = storage.period_payload(conn, municipio, exercicio, 'rreo', month - 1)
                    if conjunto == 'rreo' and month > 1 and not previous:
                        warnings.append(f'Bimestre {month}: pagamentos exigem o acumulado do bimestre anterior')
                    normalized = federal_entries(payload, conjunto, config, month, previous)
                if not normalized and conjunto != 'restos':
                    warnings.append(f'Período {month}: nenhum registro corresponde ao mapeamento')
                result.append(storage.save(conn, fonte, conjunto, municipio, exercicio, month, 'ARQUIVO',
                                           arquivo.filename, payload, normalized, politica))
            if fonte == 'erp' and perfil.strip():
                conn.execute("""
                    INSERT INTO perfis(conjunto, nome, colunas) VALUES (?, ?, ?)
                    ON CONFLICT(conjunto, nome) DO UPDATE SET colunas=excluded.colunas
                """, (conjunto, perfil.strip(), json.dumps(columns)))
        return {'lotes': result, 'avisos': warnings}
    except FileExistsError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get('/api/mapeamento')
def rules():
    return mapping()


@app.get('/api/entregas')
def deliveries(municipio: str, exercicio: int):
    return storage.deliveries(municipio, exercicio)


@app.get('/api/resumo')
def summary(fonte: Source, municipio: str, exercicio: int, visao: View = 'msc'):
    totals = {block: {} for block in BLOCKS}
    for row in storage.active_rows(municipio, exercicio, fonte, visao):
        if comparable(row):
            months = totals[row['bloco']]
            month = row['mes']
            months[month] = months.get(month, 0) + row['centavos']
    return totals


app.include_router(analytics_router)
app.include_router(preferences_router)


LEDGER_COLUMNS = tuple(field for field in STANDARD if field not in (
    'ano', 'erp', 'audesp', 'siconfi', 'diferenca', 'diferenca_erp_audesp', 'diferenca_erp_siconfi',
    'status', 'ausentes', 'beneficiario_erp', 'beneficiario_audesp', 'quantidade', 'valor_bruto', 'anulacoes'))
MATCH_COLUMNS = ('mes', 'data_iso', 'bloco', 'codigo', 'descricao', 'fornecedor', 'orgao', 'documento',
                 'beneficiario_erp', 'beneficiario_audesp', 'erp', 'audesp', 'siconfi',
                 'diferenca_erp_audesp', 'diferenca_erp_siconfi', 'diferenca', 'status', 'ausentes')


def grid_response(result, offset, limit, formato, colunas):
    if formato:
        try:
            visible = json.loads(colunas)
            if not isinstance(visible, list) or not visible or any(not isinstance(field, str) for field in visible):
                raise ValueError
        except ValueError as exc:
            raise HTTPException(422, 'Selecione as colunas para exportar') from exc
        return grid_export(result, visible, formato)
    result['linhas'] = result['linhas'][offset:offset + limit]
    result['opcoes'] = result['opcoes_coluna']
    return result


@app.get('/api/lancamentos')
def ledger(
    fonte: Source, municipio: str, exercicio: int, visao: View = 'msc', bloco: str | None = None,
    mes: int | None = None, busca: str = '', filtros: str = '{}', grupo: bool = False, exato: bool = False,
    ordenar: str = 'mes', desc: bool = False, offset: int = Query(0, ge=0), limite: int = Query(50, ge=1, le=500),
    filtros_coluna: str = '{}', formato: Literal['xlsx', 'csv'] | None = None, colunas: str = '[]',
):
    try:
        result = query(storage.active_rows(municipio, exercicio, fonte, visao, bloco), parse_filters(filtros_coluna),
                       ordenar, desc, mes, busca, grupo, visao, parse_filters(filtros), exato, standard=LEDGER_COLUMNS)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return grid_response(result, offset, limite, formato, colunas)


def comparison_records(city, year, view, three):
    sources = ('audesp', 'siconfi', 'erp') if three else ('audesp', 'siconfi')
    coverage = defaultdict(set)
    if not three and view in ('rreo', 'dca'):
        for lot in storage.lots(city, year):
            if lot['fonte'] == 'audesp' and lot['ativo']:
                coverage[lot['conjunto']].add(lot['mes'])
    for source in sources:
        selected_view = 'msc' if three else view
        rp_movements = defaultdict(int)
        has_opening = False
        for row in storage.active_rows(city, year, source, selected_view):
            if source == 'audesp' and not three:
                month = row['mes']
                if view == 'rreo' and row['bloco'] == BLOCKS[4]:
                    if month <= 12:
                        event = row['evento']
                        if event == 'Saldo inicial':
                            has_opening = True
                            rp_movements[month] += row['centavos']
                        elif event in ('Pagos', 'Cancelados', 'Estorno de pagamentos'):
                            rp_movements[month] -= row['centavos']
                    continue
                if view == 'rreo' and not {
                    2 * ((month + 1) // 2) - 1, 2 * ((month + 1) // 2)
                }.issubset(coverage[row['conjunto']]):
                    continue
                if view == 'dca' and not (set(range(1, 13)).issubset(coverage[row['conjunto']]) or
                                          row['conjunto'] == 'restos' and 13 in coverage['restos']):
                    continue
                if view == 'rreo':
                    row['mes'] = (row['mes'] + 1) // 2
                elif view == 'dca':
                    row['mes'] = 1
                elif view == 'msce':
                    continue
            yield row
        if source == 'audesp' and view == 'rreo' and not three and has_opening:
            balance = 0
            for month in range(1, 13):
                if month not in coverage['restos']:
                    break
                balance += rp_movements[month]
                if month % 2 == 0:
                    yield dict(fonte=source, mes=month // 2, bloco=BLOCKS[4], codigo='',
                               centavos=balance, evento='Saldo informado')


@app.get('/api/conciliacao')
def comparison(
    municipio: str, exercicio: int, visao: View = 'msc', tres_vias: bool = False, classificacao: bool = False,
    busca: str = '', divergentes: bool = False, offset: int = Query(0, ge=0), limite: int = Query(50, ge=1, le=500),
):
    sources = ('audesp', 'siconfi', 'erp') if tres_vias else ('audesp', 'siconfi')
    rows = reconcile(comparison_records(municipio, exercicio, visao, tres_vias), sources, classificacao)
    rows = [row for row in rows if (not divergentes or row['status'] != 'OK') and
            key(busca) in key(f'{row["mes"]} {row["bloco"]} {row["codigo"]} {row["status"]}')]
    chart = defaultdict(int)
    for row in rows:
        if row['diferenca'] is not None:
            chart[row['mes']] += abs(row['diferenca'])
    return {'linhas': rows[offset:offset + limite], 'quantidade': len(rows), 'grafico': chart}


@app.get('/api/conciliacao/detalhada')
def detailed(
    municipio: str, exercicio: int, bloco: str | None = None, agregado: bool = False,
    mes: int | None = None, busca: str = '', filtros_coluna: str = '{}', ordenar: str = 'mes',
    desc: bool = False, pendencias: Literal['todos', 'ok', 'ausentes', 'divergentes'] = 'todos',
    offset: int = Query(0, ge=0), limite: int = Query(50, ge=1, le=500),
    formato: Literal['xlsx', 'csv'] | None = None, colunas: str = '[]',
):
    if bloco is not None and bloco not in BLOCKS:
        raise HTTPException(422, 'Bloco inválido')
    records = list(comparison_records(municipio, exercicio, 'msc', True))
    sources = ('audesp', 'siconfi', 'erp')
    rows = reconcile_detailed(records, bloco, agregado) if bloco else reconcile(records, sources)
    try:
        result = query(rows, parse_filters(filtros_coluna), ordenar, desc, mes, busca,
                       pending=pendencias, standard=MATCH_COLUMNS)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    result['siconfi_periodos'] = summary('siconfi', municipio, exercicio, 'msc').get(bloco, {})
    return grid_response(result, offset, limite, formato, colunas)


@app.get('/api/exportar')
def export(
    fonte: Literal['audesp', 'siconfi', 'erp', 'conciliacao'], municipio: str = Query(pattern=r'^\d{7}$'),
    exercicio: int = Query(ge=1900, le=2200), formato: Literal['xlsx', 'csv'] = 'xlsx', visao: View = 'msc',
    bloco: str | None = None, slug: str | None = Query(None, pattern=r'^[a-z0-9-]+$', max_length=100),
    detalhado: bool = True,
):
    if fonte == 'conciliacao':
        if formato != 'xlsx':
            raise HTTPException(422, 'O relatório de conciliação é exportado em XLSX')
        report = detailed_report if detalhado else reconciliation_report
        content = report(list(comparison_records(municipio, exercicio, 'msc', True)))
    elif formato == 'csv':
        if bloco not in BLOCKS:
            raise HTTPException(422, 'Escolha um bloco para exportar em CSV')
        content = csv_report(storage.active_rows(municipio, exercicio, fonte, visao, bloco), municipio, exercicio)
    else:
        content = source_report(storage.active_rows(municipio, exercicio, fonte, visao), municipio, exercicio,
                                visao if fonte == 'siconfi' else 'msc')
    mime = 'text/csv; charset=utf-8' if formato == 'csv' else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    suffix = f'_{key(bloco)}' if formato == 'csv' else ''
    return Response(content, media_type=mime, headers={
        'Content-Disposition': f'attachment; filename="{fonte}_{slug or municipio}_{exercicio}{suffix}.{formato}"'
    })


dist = storage.ROOT / 'frontend' / 'dist'
if dist.is_dir():
    app.mount('/assets', StaticFiles(directory=dist / 'assets'), name='assets')

    @app.get('/', include_in_schema=False)
    def dashboard():
        return FileResponse(dist / 'index.html')
