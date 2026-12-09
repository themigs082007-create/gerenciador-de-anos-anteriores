import asyncio
import io
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from backend import connectors
from backend.ledger import BLOCKS, audesp, cents, federal_entries, mapping, read_file, reconcile
from backend.main import app


@pytest.mark.parametrize(('original', 'expected'), [
    ('1.234,56', 123456), ('R$ 1.234.567,89', 123456789), ('(0,05)', -5),
    ('0.005', 1), ('1234.56', 123456), ('0', 0),
])
def test_brazilian_money(original, expected):
    assert cents(original) == expected


def test_invalid_money():
    with pytest.raises(ValueError):
        cents('10,34,27')


def test_zip_csv_variants():
    zipped = io.BytesIO()
    with zipfile.ZipFile(zipped, 'w') as file:
        file.writestr('sobre.txt', 'Ignorar')
        file.writestr('lote.csv', 'Órgão;Valor\nPrefeitura;1.234,56\n'.encode('cp1252'))
        file.writestr('outro.csv', 'Órgão,Valor\nCâmara,"10,00"\n'.encode('utf-8-sig'))
    docs = read_file('santos.zip', zipped.getvalue(), 'audesp')
    assert [doc[2][0]['Valor'] for doc in docs] == ['1.234,56', '10,00']


def test_tce_events():
    rows = [audesp(dict(evento=event, vl_despesa=value), 'despesas')[0] for event, value in (
        ('Empenhado', '300,10'), ('Reforço', '100,00'), ('Anulação', '-30,00'),
    )]
    assert {row['bloco'] for row in rows} == {'Empenhos'}
    assert sum(row['centavos'] for row in rows) == 37010
    with pytest.raises(ValueError, match='sem regra de sinal'):
        audesp(dict(evento='Evento novo', vl_despesa='1,00'), 'despesas')


def test_siconfi_pagination(monkeypatch):
    offsets = []
    monkeypatch.setattr(connectors, 'FEDERAL_SLOT', asyncio.Lock())

    def fake(request):
        offset = int(request.url.params['offset'])
        assert request.url.params['limit'] == '5000'
        offsets.append(offset)
        return httpx.Response(200, json={
            'items': [{'value': offset + 1}, {'value': offset + 2}], 'offset': offset,
            'hasMore': offset == 0, 'links': [{'rel': 'next', 'href': 'https://internal.example'}] if not offset else [],
        })

    async def fetch():
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as client:
            return await connectors.pages(client, 'https://example.org/msc', {}, lambda _: None, 0)

    assert asyncio.run(fetch()) == [{'value': n} for n in range(1, 5)]
    assert offsets == [0, 2]


def test_msc_cumulative_execution_accounts():
    raw = [
        dict(conta_contabil=account, tipo_valor='period_change', natureza_conta=nature,
             valor=value, natureza_despesa='31901100', poder_orgao='10131')
        for account, nature, value in [
            ('622130100', 'C', '100'), ('622130100', 'D', '40'), ('622130300', 'C', '40'),
            ('622130300', 'D', '30'), ('622130400', 'C', '30'),
        ]
    ]
    rows = federal_entries(raw, 'msc', mapping(), 1)
    assert {block: sum(row['centavos'] for row in rows if row['bloco'] == block)
            for block in BLOCKS[1:4]} == {'Empenhos': 10000, 'Liquidações': 4000, 'Pagamentos': 3000}
    assert rows[0]['orgao'] == '10131'


def test_rreo_paid_deaccumulates():
    def paid(amount):
        return dict(anexo='RREO-Anexo 01', coluna='DESPESAS PAGAS ATÉ O BIMESTRE (j)',
                    cod_conta='TotalDespesas', conta='TOTAL DAS DESPESAS', valor=amount)

    rows = federal_entries([paid('720,00')], 'rreo', mapping(), 2, [paid('600,00')])
    assert sum(row['centavos'] for row in rows) == 12000
    assert federal_entries([paid('720,00')], 'rreo', mapping(), 2) == []


def test_rreo_rp_uses_total_without_repeating_subtotals():
    rows = [
        dict(anexo='RREO-Anexo 07', coluna='Saldo Total L = (e + k)', cod_conta='SaldoTotal',
             conta=account, valor=value)
        for account, value in [('PODER EXECUTIVO', '100'), ('TOTAL (III) = (I + II)', '120')]
    ]
    entries = federal_entries(rows, 'rreo', mapping(), 1)
    assert [row['centavos'] for row in entries] == [12000]


def test_official_rp_csv_headers_and_period_13(tmp_path, monkeypatch):
    monkeypatch.setenv('DATABASE_PATH', str(tmp_path / 'restos.sqlite'))
    scope = dict(municipio='3548500', exercicio=2025, fonte='audesp')
    csv = ('Ano Balancete;Mes Balancete;Ano Empenho;Nome do Credor;Vl. Inscrito - RP Proc;'
           'Vl. Pago - RP Não Proc;Vl. Estorno Pago - RP Não Proc\n'
           '2024;13;2024;Fornecedor;500,00;0,00;0,00\n'
           '2025;1;2024;Fornecedor;0,00;500,00;-100,00\n'
           '2025;13;2025;Fornecedor;200,00;0,00;0,00\n').encode('cp1252')
    with TestClient(app) as client:
        upload = client.post('/api/importar', data={**scope, 'conjunto': 'restos'},
                             files={'arquivo': ('restos.csv', csv)})
        assert upload.status_code == 200
        assert len(upload.json()['lotes']) == 2
        assert client.get('/api/resumo', params=scope).json()['Restos a Pagar'] == {'13': 20000}
        result = client.get('/api/lancamentos', params={**scope, 'mes': 1, 'grupo': False}).json()
        assert [row['centavos'] for row in result['linhas']] == [50000, -10000]
        assert {row['tipo_rp'] for row in result['linhas']} == {'Não processados'}


def test_erp_xlsx_mapping_and_profile(tmp_path, monkeypatch):
    monkeypatch.setenv('DATABASE_PATH', str(tmp_path / 'erp.sqlite'))
    workbook = Workbook()
    workbook.active.append(['Competência', 'Grupo', 'Chave', 'Histórico', 'Saldo'])
    workbook.active.append([1, 'Receitas', '001234', 'IPTU', 150.25])
    binary = io.BytesIO()
    workbook.save(binary)
    columns = ('{"mes":"Competência","bloco":"Grupo","codigo":"Chave",'
               '"descricao":"Histórico","valor":"Saldo"}')
    scope = dict(municipio='3548500', exercicio=2025)
    with TestClient(app) as client:
        upload = client.post('/api/importar', data={**scope, 'fonte': 'erp', 'conjunto': 'erp',
                             'colunas': columns, 'perfil': 'ERP mensal'},
                             files={'arquivo': ('erp.xlsx', binary.getvalue())})
        assert upload.status_code == 200
        assert client.get('/api/perfis').json()['ERP mensal']['codigo'] == 'Chave'
        row, = client.get('/api/conciliacao', params={**scope, 'tres_vias': True, 'classificacao': True}).json()['linhas']
        assert (row['codigo'], row['erp'], row['status']) == ('001234', 15025, 'Ausente')


def test_three_sources_keep_missing_distinct_from_zero():
    def row(source, code, amount):
        return dict(fonte=source, codigo=code, mes=1, bloco='Receitas', centavos=amount, evento='')

    rows = reconcile([
        row('audesp', '1.2', 100), row('siconfi', '12', 90), row('erp', '12', 0),
        row('siconfi', '56', 0), row('erp', '56', 0), row('audesp', '', 10), row('siconfi', '', 10),
    ], ('audesp', 'siconfi', 'erp'), True)
    result = {row['codigo']: row for row in rows}
    assert result['12']['status'] == 'Divergente'
    assert result['12']['percentual'] == '-10.00'
    assert result['12']['diferenca_erp_siconfi'] == -90
    assert result['56']['audesp'] is None
    assert result['56']['ausentes'] == ['audesp']
    assert result['[audesp: sem código]']['status'] == 'Ausente'


def test_import_versions_queries_and_exports(tmp_path, monkeypatch):
    monkeypatch.setenv('DATABASE_PATH', str(tmp_path / 'audit.sqlite'))
    scope = dict(municipio='3548500', exercicio=2025)
    with TestClient(app) as client:
        def upload(value, policy='ask'):
            return client.post('/api/importar', data={**scope, 'fonte': 'audesp', 'conjunto': 'receitas', 'politica': policy},
                               files={'arquivo': ('receitas.csv', f'mes;ds_subalinea;vl_arrecadacao\n1;123 - IPTU;{value}\n'.encode())})

        first = upload('100,00')
        assert first.status_code == 200
        assert upload('100,00').status_code == 200
        assert upload('200,00').status_code == 409
        parked = upload('200,00', 'keep').json()['lotes'][0]
        comparison, = client.get('/api/comparar-lotes', params={'a': first.json()['lotes'][0], 'b': parked}).json()
        assert comparison['diferenca'] == 10000
        assert client.get('/api/resumo', params={**scope, 'fonte': 'audesp'}).json()['Receitas'] == {'1': 10000}
        assert client.post(f'/api/lotes/{parked}/ativar').status_code == 200
        assert client.get('/api/resumo', params={**scope, 'fonte': 'audesp'}).json()['Receitas'] == {'1': 20000}
        assert client.get(f'/api/lotes/{parked}/payload').json()[0]['vl_arrecadacao'] == '200,00'
        csv = client.get('/api/exportar', params={**scope, 'fonte': 'audesp', 'formato': 'csv', 'bloco': 'Receitas'})
        assert csv.content.startswith(b'\xef\xbb\xbf')
        assert 'AUDESP;3548500;2025;1;Receitas;123;IPTU;' in csv.content.decode('utf-8-sig')
        response = client.get('/api/exportar', params={**scope, 'fonte': 'audesp'})
        workbook = load_workbook(io.BytesIO(response.content))
        assert workbook.sheetnames == ['Resumo_Mensal', 'Receitas', 'Empenhos', 'Liquidacoes', 'Pagamentos', 'Restos_a_Pagar']
        assert workbook['Receitas']['K2'].value == 200
        assert workbook['Receitas'].freeze_panes == 'B2'
        report = client.get('/api/exportar', params={**scope, 'fonte': 'conciliacao'})
        workbook = load_workbook(io.BytesIO(report.content))
        assert workbook.sheetnames == ['Resumo 3 Vias', 'Conciliacao_Receitas', 'Conciliacao_Empenhos',
                                       'Conciliacao_Liquidacoes', 'Conciliacao_Pagamentos', 'Conciliacao_Restos']


def test_erp_block_grid_chronology_tax_filters_and_analytics(tmp_path, monkeypatch):
    monkeypatch.setenv('DATABASE_PATH', str(tmp_path / 'evolucao.sqlite'))
    scope = dict(municipio='3548500', fonte='erp', exercicio=2025)
    with TestClient(app) as client:
        def upload(year, dataset, csv):
            return client.post('/api/importar', data={**scope, 'exercicio': year, 'conjunto': dataset,
                               'colunas': '{"mes":"Data","valor":"Total","fornecedor":"Credor","descricao":"Histórico"}',
                               'perfil': 'Planilha'}, files={'arquivo': ('dados.csv', csv.encode())})

        result = upload(2025, 'receitas', 'Data;Total;Credor;Histórico;Unidade extra\n'
                        '24/01/2025;12,00;Prefeitura;Imposto sobre a Propriedade Predial e Territorial Urbana;Saúde\n'
                        '2025-01-02;22,00;Prefeitura;Imposto sobre Serviços de Qualquer Natureza;Educação\n'
                        '2025-01-02;32,00;Prefeitura;IPTU;Saúde\n')
        assert result.status_code == 200, result.text
        assert upload(2024, 'receitas', 'Data;Total;Credor;Histórico;Unidade extra\nAbril;10;Prefeitura;IPTU;Saúde\n').status_code == 200
        assert upload(2025, 'empenhos', 'Data;Total;Credor;Histórico\n2025-01-02;1300;Credor Ltda;Compra\n').status_code == 200
        assert client.get('/api/perfis?conjunto=empenhos').json()['Planilha']['fornecedor'] == 'Credor'
        grid = client.get('/api/lancamentos', params={**scope, 'bloco': 'Receitas'}).json()
        assert [row['data_iso'] for row in grid['linhas']] == ['2025-01-02', '2025-01-02', '2025-01-24']
        assert [row['centavos'] for row in grid['linhas']] == [2200, 3200, 1200]
        assert any(col['chave'] == 'raw__Unidade extra' for col in grid['colunas'])
        query = {**scope, 'bloco': 'Receitas', 'filtros_coluna': '{"descricao":"IPTU","raw__Unidade extra":["saude"]}'}
        assert client.get('/api/lancamentos', params=query).json()['quantidade'] == 2
        assert client.get('/api/lancamentos', params={**scope, 'busca': 'ISSQN'}).json()['quantidade'] == 1
        grid_export = client.get('/api/lancamentos', params={**query, 'formato': 'csv', 'colunas': '["centavos","raw__Unidade extra"]'})
        assert grid_export.content.decode('utf-8-sig').splitlines() == ['Valor líquido;Unidade extra', '32,00;Saúde', '12,00;Saúde']
        annual = client.get('/api/analytics/evolucao-anual', params=scope).json()
        assert annual['anos_receitas'] == [2024, 2025]
        assert annual['linhas'][1]['Empenhos'] == 130000
        top = client.get('/api/analytics/top-receitas', params={**scope, 'limite': 1}).json()
        assert top['linhas'][0]['nome'] == 'IPTU'
        assert top['demais']['centavos'] == 2200
        bi = client.post('/api/analytics/bi', json={**scope, 'dimensao': 'raw__Unidade extra', 'serie': 'ano',
                         'filtros_coluna': {'descricao': 'IPTU'}}).json()
        assert bi['total'] == 5400
        assert {row['serie'] for row in bi['linhas']} == {'2024', '2025'}


def test_layouts_and_bi_preferences(tmp_path, monkeypatch):
    monkeypatch.setenv('DATABASE_PATH', str(tmp_path / 'preferencias.sqlite'))
    with TestClient(app) as client:
        payload = dict(escopo='erp:Empenhos', colunas=['codigo'], filtros={'codigo': '10'},
                       ordenacao={'campo': 'codigo', 'desc': True}, padrao=True)
        one = client.post('/api/layouts', json=dict(payload, nome='Primeiro')).json()['id']
        two = client.post('/api/layouts', json=dict(payload, nome='Segundo')).json()['id']
        assert client.post('/api/layouts', json=dict(payload, nome='Segundo')).json()['id'] == two
        layouts = client.get('/api/layouts', params={'escopo': payload['escopo']}).json()
        assert [item['id'] for item in layouts if item['padrao']] == [two]
        assert layouts[0]['filtros'] == {'codigo': '10'}
        assert client.delete(f'/api/layouts/{one}').status_code == 200
        panel = client.post('/api/bi-views', json={'nome': 'Painel', 'configuracao': {'dimensao': 'ano'}}).json()['id']
        assert client.get('/api/bi-views').json()[0]['configuracao'] == {'dimensao': 'ano'}
        assert client.delete(f'/api/bi-views/{panel}').status_code == 200


def test_detailed_expense_statuses():
    from backend.reconciliation import reconcile_detailed

    def row(source, name, value, doc):
        return dict(fonte=source, fornecedor=name, centavos=value, documento=doc, mes=1, data_iso='2025-01-02',
                    codigo='01', descricao='Despesa', evento='Empenhado', bloco='Empenhos')

    records = [
        row('erp', 'Água Ltda.', 100, '1'), row('audesp', 'AGUA S.A.', 100, '1'),
        row('erp', 'Credor', 200, '2'), row('audesp', 'Credor Ltda', 250, '2'),
        row('erp', 'Nome A', 300, '3'), row('audesp', 'Nome B', 300, '3'),
        row('erp', 'Somente ERP', 400, '4'), row('audesp', 'Somente TCE', 500, '5'),
    ]
    result = {row['status']: row for row in reconcile_detailed(records, 'Empenhos')}
    assert set(result) == {'OK', 'Divergência de Valor', 'Divergência de Beneficiário', 'Só no Sistema Contábil', 'Só no AUDESP'}
    assert result['Divergência de Valor']['diferenca_erp_audesp'] == -50
