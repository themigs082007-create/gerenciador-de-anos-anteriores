import asyncio
import json
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx

from .ledger import audesp, federal_entries, mapping
from .storage import database, lots, period_payload, save

TCE_BASE = 'https://transparencia.tce.sp.gov.br/api/json'
JOBS = {}
AUDESP_SLOTS = asyncio.Semaphore(2)
FEDERAL_SLOT = asyncio.Lock()


def items(payload, container='items'):
    if isinstance(payload, dict):
        payload = payload.get(container, payload.get('data'))
    if not isinstance(payload, list) or any(not isinstance(item, dict) for item in payload):
        raise ValueError(f'Resposta incompatível. Estrutura recebida: {str(payload)[:400]}')
    return payload


async def request(client, url, params=None, log=lambda _: None):
    for attempt in range(4):
        try:
            response = await client.get(url, params=params)
            response.raise_for_status()
            try:
                return json.loads(response.content, parse_float=Decimal)
            except ValueError as exc:
                raise ValueError(f'Resposta não é JSON: {response.text[:300]}') from exc
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else 0
            if attempt == 3 or status and status not in (408, 429) and status < 500:
                raise
            delay = 2 ** attempt
            retry_after = exc.response.headers.get('Retry-After', '') if status else ''
            if retry_after.isdigit():
                delay = max(delay, int(retry_after))
            log(f'{url}: nova tentativa em {delay}s ({status or type(exc).__name__})')
            await asyncio.sleep(delay)


async def pages(client, url, params, log, pause):
    records = []
    offset = 0
    limit = 5000
    while True:
        async with FEDERAL_SLOT:
            payload = await request(client, url, {**params, 'offset': offset, 'limit': limit}, log)
            await asyncio.sleep(pause)
        chunk = items(payload)
        records.extend(chunk)
        log(f'{url.rsplit("/", 1)[-1]}: {len(records):,} registros recebidos')
        has_next = isinstance(payload, dict) and any(link.get('rel') == 'next' for link in payload.get('links', []))
        if not (has_next or isinstance(payload, dict) and payload.get('hasMore')):
            return records
        if not chunk:
            raise ValueError('SICONFI indicou outra página, mas retornou uma página vazia')
        returned_offset = int(payload.get('offset', offset))
        if returned_offset != offset:
            raise ValueError('SICONFI retornou um offset diferente do solicitado')
        offset += len(chunk)


async def sync(job_id, spec):
    state = JOBS[job_id]
    source, city, year = spec.fonte, spec.municipio, spec.exercicio
    view = spec.visao
    base = os.getenv('SICONFI_BASE_URL', 'https://apidatalake.tesouro.gov.br/ords/siconfi/tt/').rstrip('/')
    pause = max(1.0, float(os.getenv('SICONFI_PAUSE', '1')))
    cache_hours = float(os.getenv('API_CACHE_HOURS', '24'))
    log = state['logs'].append
    cached = {(lot['conjunto'], lot['mes']): lot for lot in reversed(lots(city, year)) if
              lot['fonte'] == source and lot['origem'] == 'API'}
    timeout = float(os.getenv('API_TIMEOUT', '60'))
    if source == 'audesp':
        units = [(dataset, month) for month in sorted(set(spec.periodos)) for dataset in ('receitas', 'despesas')]
    else:
        periods = sorted(set(spec.periodos))
        if view == 'rreo':
            periods = sorted({(month + 1) // 2 for month in periods})
        elif view in ('dca', 'msce'):
            periods = [1] if view == 'dca' else [12]
        units = [('extrato', 0)] + [(view, month) for month in periods]
    state['total'] = len(units)
    try:
        config = mapping() if source == 'siconfi' else None
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            if source == 'audesp':
                async with AUDESP_SLOTS:
                    municipalities = items(await request(client, f'{TCE_BASE}/municipios', log=log), 'municipios')
                if not any(item.get('municipio') == spec.slug for item in municipalities):
                    raise ValueError(f'Slug inválido no cadastro do TCE-SP: {spec.slug}')

            async def unit(dataset, month):
                prefix = f'{dataset.upper()} · {month or "exercício"}'
                try:
                    cache = cached.get((dataset, month))
                    if not spec.forcar and cache and datetime.fromisoformat(cache['criado']) > (
                        datetime.now(timezone.utc) - timedelta(hours=cache_hours)
                    ):
                        log(f'{prefix}: cache local, lote {cache["id"]}')
                        return
                    if source == 'audesp':
                        async with AUDESP_SLOTS:
                            raw = items(await request(client, f'{TCE_BASE}/{dataset}/{spec.slug}/{year}/{month}', log=log), dataset)
                        if dataset == 'despesas':
                            log(f'{prefix}: eventos recebidos {sorted({str(row.get("evento", "")) for row in raw})}')
                        records = [entry for row in raw for entry in audesp(row, dataset)]
                    else:
                        params = {'id_ente': city}
                        if dataset in ('msc', 'msce'):
                            params.update(an_referencia=year, me_referencia=month, co_tipo_matriz='MSCC' if dataset == 'msc' else 'MSCE')
                            raw = []
                            for account_class in (5, 6):
                                raw.extend(await pages(client, f'{base}/msc_orcamentaria',
                                                       {**params, 'classe_conta': account_class, 'id_tv': 'period_change'}, log, pause))
                        else:
                            endpoint = 'extrato_entregas' if dataset == 'extrato' else dataset
                            params['an_referencia' if dataset == 'extrato' else 'an_exercicio'] = year
                            if dataset == 'rreo':
                                params.update(nr_periodo=month, co_tipo_demonstrativo='RREO', co_esfera='M')
                            raw = await pages(client, f'{base}/{endpoint}', params, log, pause)
                        previous = None
                        if dataset == 'rreo' and month > 1 and raw:
                            with database() as conn:
                                previous = period_payload(conn, city, year, 'rreo', month - 1)
                            if not previous:
                                previous = await pages(client, f'{base}/rreo', {**params, 'nr_periodo': month - 1}, log, pause)
                            if not previous:
                                log(f'{prefix}: pagamentos indisponíveis sem o acumulado do bimestre anterior')
                        records = [] if dataset == 'extrato' else federal_entries(raw, dataset, config, month, previous)
                        if raw and not records and dataset != 'extrato':
                            log(f'{prefix}: nenhum registro correspondeu ao mapeamento. Consulte o payload do lote.')
                    with database() as conn:
                        conn.execute('BEGIN IMMEDIATE')
                        lot = save(conn, source, dataset, city, year, month, 'API', prefix, raw, records,
                                   'replace' if dataset == 'extrato' else spec.politica)
                    log(f'{prefix}: lote {lot}, {len(records):,} lançamentos de {len(raw):,} registros')
                except (ValueError, FileExistsError, httpx.HTTPError) as exc:
                    state['falhas'] += 1
                    log(f'{prefix}: {exc}')
                    if isinstance(exc, FileExistsError):
                        state['conflito'] = True
                    elif isinstance(exc, ValueError) and 'raw' in locals() and raw:
                        sample = raw[0]
                        log(f'{prefix}: campos da amostra: {list(sample)}')
                        with database() as conn:
                            conn.execute('BEGIN IMMEDIATE')
                            audit_lot = save(conn, source, f'inspecao_{dataset}', city, year, month,
                                             'API', prefix, raw, [], 'keep')
                        log(f'{prefix}: payload preservado no lote de inspeção {audit_lot}')
                finally:
                    state['concluidos'] += 1

            if source == 'audesp':
                for index in range(0, len(units), 2):
                    await asyncio.gather(*(unit(*work) for work in units[index:index + 2]))
            else:
                for work in units:
                    await unit(*work)
    except Exception as exc:
        state['falhas'] += 1
        log(str(exc))
    finally:
        state['status'] = 'concluido_com_falhas' if state['falhas'] else 'concluido'
