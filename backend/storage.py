import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from .ledger import ERP_DATASETS, record_identity

ROOT = Path(__file__).resolve().parent.parent


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


@contextmanager
def database():
    path = Path(os.getenv('DATABASE_PATH', str(ROOT / 'data' / 'ledger.sqlite3')))
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init():
    with database() as conn:
        conn.execute('PRAGMA journal_mode=WAL')
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS lotes (
            id INTEGER PRIMARY KEY, fonte TEXT NOT NULL, conjunto TEXT NOT NULL,
            municipio TEXT NOT NULL, exercicio INTEGER NOT NULL, mes INTEGER NOT NULL,
            origem TEXT NOT NULL, rotulo TEXT NOT NULL, criado TEXT NOT NULL,
            digest TEXT NOT NULL, ativo INTEGER NOT NULL, payload TEXT NOT NULL,
            UNIQUE(fonte, conjunto, municipio, exercicio, mes, origem, digest)
        );
        CREATE INDEX IF NOT EXISTS lotes_scope ON lotes(municipio, exercicio, fonte, conjunto, mes);
        CREATE TABLE IF NOT EXISTS lancamentos (
            id INTEGER PRIMARY KEY, lote INTEGER NOT NULL REFERENCES lotes(id),
            bloco TEXT NOT NULL, centavos INTEGER NOT NULL, dados TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS lancamentos_lote ON lancamentos(lote);
        CREATE TABLE IF NOT EXISTS perfis (
            nome TEXT PRIMARY KEY, colunas TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS layouts_grid (
            id INTEGER PRIMARY KEY, nome TEXT NOT NULL, escopo TEXT NOT NULL, colunas TEXT NOT NULL,
            filtros TEXT NOT NULL, ordenacao TEXT NOT NULL, padrao INTEGER NOT NULL DEFAULT 0,
            criado TEXT NOT NULL, UNIQUE(escopo, nome)
        );
        CREATE UNIQUE INDEX IF NOT EXISTS layout_padrao ON layouts_grid(escopo) WHERE padrao=1;
        CREATE TABLE IF NOT EXISTS bi_views (
            id INTEGER PRIMARY KEY, nome TEXT UNIQUE NOT NULL, configuracao TEXT NOT NULL, criado TEXT NOT NULL
        );
        """)
        conn.execute('BEGIN IMMEDIATE')
        fields = {row['name'] for row in conn.execute('PRAGMA table_info(perfis)')}
        if 'conjunto' not in fields:
            conn.execute('ALTER TABLE perfis RENAME TO perfis_legado')
            conn.execute('CREATE TABLE perfis (conjunto TEXT NOT NULL, nome TEXT NOT NULL, colunas TEXT NOT NULL, PRIMARY KEY(conjunto, nome))')
            conn.execute("INSERT INTO perfis SELECT 'erp', nome, colunas FROM perfis_legado")
            conn.execute('DROP TABLE perfis_legado')


def save(conn, source, dataset, city, year, month, origin, label, raw, records, policy):
    payload = json.dumps(raw, ensure_ascii=False, default=str, separators=(',', ':'))
    encoded = [(row['bloco'], row['centavos'], json.dumps(row, ensure_ascii=False, default=str)) for row in records]
    checksum = hashlib.sha256(payload.encode())
    for _, _, normalized in encoded:
        checksum.update(normalized.encode())
    digest = checksum.hexdigest()
    scope = source, dataset, city, year, month
    existing = conn.execute("""
        SELECT id, origem FROM lotes WHERE fonte=? AND conjunto=? AND municipio=?
        AND exercicio=? AND mes=? AND ativo=1
    """, scope).fetchone()
    if existing and policy == 'ask':
        concurrent = conn.execute("""
            SELECT id FROM lotes WHERE fonte=? AND conjunto=? AND municipio=? AND exercicio=?
            AND mes=? AND origem=? AND digest=?
        """, (*scope, origin, digest)).fetchone()
        if concurrent and concurrent['id'] == existing['id']:
            return existing['id']
        raise FileExistsError(f'{dataset}, período {month}: lote {existing["id"]} ({existing["origem"]}) existente')
    active = not existing or policy == 'replace'
    if active:
        conn.execute("""
            UPDATE lotes SET ativo=0 WHERE fonte=? AND conjunto=? AND municipio=? AND exercicio=? AND mes=?
        """, scope)
    conn.execute("""
        INSERT INTO lotes(fonte, conjunto, municipio, exercicio, mes, origem, rotulo, criado, digest, ativo, payload)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(fonte, conjunto, municipio, exercicio, mes, origem, digest)
        DO UPDATE SET ativo=MAX(ativo, excluded.ativo)
    """, (*scope, origin, label, now(), digest, int(active), payload))
    lot = conn.execute("""
        SELECT id FROM lotes WHERE fonte=? AND conjunto=? AND municipio=? AND exercicio=?
        AND mes=? AND origem=? AND digest=?
    """, (*scope, origin, digest)).fetchone()['id']
    if not conn.execute('SELECT 1 FROM lancamentos WHERE lote=? LIMIT 1', (lot,)).fetchone():
        conn.executemany('INSERT INTO lancamentos(lote, bloco, centavos, dados) VALUES (?, ?, ?, ?)',
                         ((lot, *row) for row in encoded))
    return lot


def lots(city, year):
    with database() as conn:
        return [dict(row) for row in conn.execute("""
            SELECT id, fonte, conjunto, mes, origem, rotulo, criado, ativo
            FROM lotes WHERE municipio=? AND exercicio=? ORDER BY id DESC
        """, (city, year))]


def activate(lot):
    with database() as conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT * FROM lotes WHERE id=?', (lot,)).fetchone()
        if not row:
            raise KeyError(lot)
        conn.execute("""
            UPDATE lotes SET ativo=(id=?) WHERE fonte=? AND conjunto=? AND municipio=? AND exercicio=? AND mes=?
        """, (lot, *(row[field] for field in ('fonte', 'conjunto', 'municipio', 'exercicio', 'mes'))))


def version_records(first, second):
    with database() as conn:
        ids = (first, second)
        matching = conn.execute("""
            SELECT id, fonte, conjunto, municipio, exercicio, mes FROM lotes WHERE id IN (?, ?)
        """, ids).fetchall()
        if len(matching) != 2:
            raise ValueError('Selecione dois lotes distintos')
        if tuple(matching[0])[1:] != tuple(matching[1])[1:]:
            raise ValueError('Selecione dois lotes da mesma origem, conjunto e período')
        for row in conn.execute('SELECT lote, dados FROM lancamentos WHERE lote IN (?, ?)', ids):
            yield dict(json.loads(row['dados']), mes=matching[0]['mes'], fonte='a' if row['lote'] == first else 'b')


def active_rows(city, year, source, view='msc', block=None):
    dataset_filter = 'AND b.conjunto=?' if source == 'siconfi' else ''
    block_filter = 'AND l.bloco=?' if block else ''
    params = (city, year, source) + ((view,) if dataset_filter else ()) + ((block,) if block else ())
    with database() as conn:
        dedicated = {(row['mes'], ERP_DATASETS[row['conjunto']]) for row in conn.execute("""
            SELECT mes, conjunto FROM lotes WHERE municipio=? AND exercicio=? AND fonte='erp' AND ativo=1
        """, (city, year)) if row['conjunto'] in ERP_DATASETS} if source == 'erp' else set()
        for row in conn.execute(f"""
            SELECT l.id, b.id AS lote, b.fonte, b.mes, b.origem, b.conjunto, l.dados FROM lotes b
            JOIN lancamentos l ON b.id=l.lote
            WHERE b.municipio=? AND b.exercicio=? AND b.fonte=? AND b.ativo=1
            {dataset_filter} {block_filter} ORDER BY b.mes, l.id
        """, params):
            data = {'tipo_rp': '', **json.loads(row['dados'])}
            if row['conjunto'] == 'erp' and (row['mes'], data['bloco']) in dedicated:
                continue
            if 'data_iso' not in data:
                data.update(record_identity(data['bruto']))
            yield dict(data, **{field: row[field] for field in ('id', 'lote', 'fonte', 'mes', 'origem', 'conjunto')})


def years(city, source, view='msc', block=None):
    with database() as conn:
        return [row[0] for row in conn.execute("""
            SELECT DISTINCT b.exercicio FROM lotes b JOIN lancamentos l ON l.lote=b.id
            WHERE b.municipio=? AND b.fonte=? AND b.ativo=1 AND (? != 'siconfi' OR b.conjunto=?)
            AND (? IS NULL OR l.bloco=?) ORDER BY b.exercicio
        """, (city, source, source, view, block, block))]


def annual_totals(city, source):
    with database() as conn:
        return [dict(row) for row in conn.execute("""
            WITH federal AS (
                SELECT exercicio, MIN(CASE conjunto WHEN 'msc' THEN 1 WHEN 'dca' THEN 2 ELSE 3 END) AS ordem,
                       MAX(CASE WHEN conjunto='rreo' THEN mes END) AS ultimo_rreo
                FROM lotes WHERE municipio=? AND fonte='siconfi' AND ativo=1 AND conjunto IN ('msc','dca','rreo')
                  AND EXISTS (SELECT 1 FROM lancamentos WHERE lote=lotes.id)
                GROUP BY exercicio
            )
            SELECT b.exercicio AS ano, l.bloco, SUM(l.centavos) AS valor, b.conjunto AS conjunto
            FROM lotes b JOIN lancamentos l ON l.lote=b.id
            LEFT JOIN federal f ON b.fonte='siconfi' AND f.exercicio=b.exercicio
            WHERE b.municipio=? AND b.fonte=? AND b.ativo=1
              AND (b.fonte!='siconfi' OR b.conjunto=CASE f.ordem WHEN 1 THEN 'msc' WHEN 2 THEN 'dca' WHEN 3 THEN 'rreo' END)
              AND (b.conjunto!='rreo' OR l.bloco!='Restos a Pagar' OR b.mes=f.ultimo_rreo)
              AND (l.bloco!='Restos a Pagar' OR b.fonte='erp' OR json_extract(l.dados,'$.evento') IN
                   ('Inscritos','Saldo informado','ERP'))
              AND (b.fonte!='erp' OR b.conjunto!='erp' OR NOT EXISTS (
                SELECT 1 FROM lotes d WHERE d.fonte=b.fonte AND d.municipio=b.municipio
                  AND d.exercicio=b.exercicio AND d.mes=b.mes AND d.ativo=1
                  AND d.conjunto=CASE l.bloco WHEN 'Receitas' THEN 'receitas' WHEN 'Empenhos' THEN 'empenhos'
                    WHEN 'Liquidações' THEN 'liquidacoes' WHEN 'Pagamentos' THEN 'pagamentos' ELSE 'restos' END
              ))
            GROUP BY b.exercicio,l.bloco ORDER BY b.exercicio
        """, (city, city, source))]


def lot_payload(lot):
    with database() as conn:
        row = conn.execute('SELECT payload FROM lotes WHERE id=?', (lot,)).fetchone()
        if row is None:
            raise KeyError(lot)
        return json.loads(row['payload'])


def deliveries(city, year):
    with database() as conn:
        row = conn.execute("""
            SELECT payload FROM lotes WHERE municipio=? AND exercicio=? AND fonte='siconfi'
            AND conjunto='extrato' AND ativo=1
        """, (city, year)).fetchone()
        return json.loads(row['payload']) if row else []


def period_payload(conn, city, year, dataset, month):
    row = conn.execute("""
        SELECT payload FROM lotes WHERE municipio=? AND exercicio=? AND fonte='siconfi'
        AND conjunto=? AND mes=? AND ativo=1
    """, (city, year, dataset, month)).fetchone()
    return json.loads(row['payload']) if row else []
