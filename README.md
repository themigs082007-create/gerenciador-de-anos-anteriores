<<<<<<< HEAD
# Conciliação Contábil Municipal

Aplicação local para consultar e exportar as prestações de contas do AUDESP e do SICONFI e confrontá-las com uma base ERP. O município inicial é Santos/SP, IBGE `3548500`, slug `santos`, exercício 2025. Município e exercício podem ser alterados no cabeçalho.

## Estrutura

```text
backend/
  main.py                          API FastAPI e rotas de consulta
  connectors.py                    Clientes TCE-SP e SICONFI
  ledger.py                        Importação, normalização e conciliação
  storage.py                       Cache e versões em SQLite
  reports.py                       Exportações CSV e Excel
  config/siconfi_pcasp_mapping.json Regras da MSC, RREO e DCA
  tests/                           Testes pytest
frontend/
  src/                             React, TypeScript e Tailwind CSS
  package-lock.json                Dependências do frontend
start.cmd                           Inicialização em Windows
start.sh                            Inicialização em Linux e macOS
.env.example                       Variáveis opcionais
```

O FastAPI serve o frontend compilado e a API no mesmo endereço. O SQLite guarda os payloads e lançamentos por fonte, conjunto, município, exercício e período. O banco usa `data/ledger.sqlite3` por padrão. O servidor escuta somente na interface local.

## Instalação e execução

Requisitos para uma instalação nova. Python 3.11 ou superior, Node.js 22 e npm. Execute os comandos na pasta do projeto.

### Windows · PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
npm.cmd --prefix frontend ci
.\start.cmd
```

Use `python -m venv .venv` se o seu Python estiver no PATH sem o launcher `py`. Para compilar e iniciar manualmente quando o Node está no PATH, execute estas duas linhas.

```powershell
npm.cmd --prefix frontend run build
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Na cópia preparada nesta máquina, o ambiente `.venv`, as dependências do frontend e uma distribuição portátil do Node ficaram disponíveis na pasta do projeto. O script Windows detecta o Node portátil em `.tooling`. Para iniciar pela linha de comando sem recompilar o frontend já preparado, basta executar a linha do `uvicorn`.

### Linux e macOS

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
npm --prefix frontend ci
sh start.sh
```

Abra [a aplicação local](http://127.0.0.1:8000) ou [o Swagger](http://127.0.0.1:8000/docs). Use Ctrl+C para encerrar o serviço.

Para alterar o frontend com recarga automática, inicie o backend com `--reload` e rode `npm --prefix frontend run dev` em outro terminal. Abra [o servidor Vite](http://127.0.0.1:5173).

## Fluxo de trabalho

1. **AUDESP.** Selecione o exercício e os meses para sincronizar receitas e despesas. Importe os ZIPs oficiais para obter campos que a API resumida pode omitir, como elemento, função e classificação detalhada de receita. Escolha **Restos a Pagar** para carregar o arquivo próprio. A aba **Lotes** permite consultar o payload original e alternar versões.
2. **SICONFI.** Selecione mensal (MSCC), encerramento (MSCE), bimestral (RREO) ou anual (DCA). A sincronização também consulta o extrato de entregas. No fallback, escolha a visão correspondente ao CSV antes de importar. Os CSVs federais devem conter as colunas da base tabular correspondente. A prévia mostra o layout recebido.
3. **Conciliação.** Importe um CSV ou XLSX do ERP. Associe Mês, Tipo/Bloco, Código, Descrição e Valor. Use códigos como texto para preservar zeros à esquerda. O XLSX usa a planilha ativa e valores calculados gravados no arquivo. Para reaproveitar o mapeamento, atribua um nome ao perfil. A visão de três vias cruza as bases por mês, bloco e código. A visão de duas vias compara também o bimestre e o exercício.
4. **Exportação.** Cada origem baixa o próprio XLSX de dados normalizados ou CSV de um bloco. O CSV usa UTF-8 com BOM, ponto e vírgula e vírgula decimal. O relatório de remigração inclui resumo, divergências mensais, divergências por classificação e chaves ausentes.

### Lotes, períodos e precisão

- Um único lote contribui para cada combinação de fonte, conjunto, município, exercício e período. **Substituir** ativa a nova versão. **Manter versões separadas** preserva o lote ativo e arquiva a nova versão quando já existe uma. Para recalcular com outra versão, use **Ativar** em **Lotes**. Importações são transacionais e repetir exatamente o mesmo lote não duplica seus valores.
- O TCE-SP permite até duas requisições simultâneas no aplicativo. O SICONFI é lido em páginas de até 5.000 registros, com pelo menos um segundo de pausa. Requisições transitórias têm novas tentativas e os detalhes aparecem no registro de sincronização. Respostas de API recentes são reaproveitadas por 24 horas. Marque a opção de consulta forçada para atualizar.
- A aplicação guarda valores em centavos inteiros. Na API TCE-SP, `Anulação` é registrada como anulação de empenho. As anulações ou estornos explicitamente identificados em liquidação e pagamento reduzem o respectivo bloco. Eventos desconhecidos são registrados e o lote bruto fica disponível para inspeção.
- Nos arquivos oficiais de Restos a Pagar, `Ano Balancete` identifica o exercício da carga e `Ano Empenho` identifica a origem do compromisso. A coluna **Enc.** é o período 13. A matriz e a conciliação anual usam as inscrições do exercício. A visão bimestral compara o saldo do RREO ao saldo estadual calculado desde a abertura, deduzindo pagamentos líquidos e cancelamentos. As tabelas de detalhe preservam os componentes processados e não processados, inclusive estornos.
- A comparação periódica aguarda a cobertura estadual de todo o período aplicável. Uma origem que não tem o lançamento aparece como **Ausente**, mesmo quando a outra tem valor zero. A diferença percentual usa o valor absoluto de AUDESP como base e fica em branco quando a base é zero ou ausente.
- A comparação por classificação remove espaçamento e pontuação de formatação do código, preservando zeros. Os dados mantêm a granularidade informada por cada fonte. Códigos ausentes ou com granularidades distintas precisam de uma base detalhada com códigos equivalentes para conciliação. No CSV exportado, `origem` identifica o bloco de origem (AUDESP ou SICONFI). O tipo de carga (API ou arquivo) está no cadastro do lote.
- Copie `.env.example` para `.env` se precisar mudar URL, cache, timeout ou caminho de armazenamento. O backend lê esse arquivo ao iniciar. As consultas e exportações usam o cache local e podem ser feitas offline.

## Regras do SICONFI

Edite [siconfi_pcasp_mapping.json](backend/config/siconfi_pcasp_mapping.json) para adaptar o mapeamento de um exercício. As mudanças são aplicadas às novas cargas. Sincronize novamente com **Consultar a API mesmo com cache recente** e use **Substituir lote ativo**, ou reimporte o arquivo de origem.

- Em `msc`, `prefixo` corresponde aos dígitos iniciais da conta PCASP. A regra de prefixo mais longo tem prioridade. Mais de uma regra no mesmo prefixo pode alimentar indicadores cumulativos distintos, por exemplo, despesa paga compõe empenhos, liquidações e pagamentos. `natureza` (`C` ou `D`) indica o sentido positivo. A natureza oposta inverte o sinal. Consulta e totalização usam `period_change`; saldos iniciais e finais vindos de arquivos ficam no payload bruto. A MSCE mostra os movimentos de encerramento.
- As contas de receita realizada incluem a dedução identificada na classe 6. Para despesas, empenhos somam as etapas do grupo de crédito empenhado. Liquidações incluem liquidado a pagar e liquidado pago. O detalhamento usa a natureza de receita ou despesa publicada na MSC, com a conta PCASP rastreável no registro.
- Em `rreo` e `dca`, `anexo`, `coluna` e `conta` são expressões regulares aplicadas, respectivamente, ao anexo, à coluna e a `cod_conta` normalizados. `rotulo_conta` permite selecionar um único subtotal quando a API reutiliza o mesmo código em várias linhas. As regras iniciais usam totais do demonstrativo. `sinal` pode inverter uma dedução. Os pagamentos do RREO usam a diferença entre os acumulados do bimestre atual e do anterior. Sem o acumulado anterior, o indicador fica em branco. O RREO mostra o último saldo de Restos a Pagar no total do exercício. A DCA inclui as inscrições do próprio exercício no Anexo I-D e a movimentação de inscrições anteriores no I-F.
- Consulte **Mapeamento PCASP** e abra os lançamentos para verificar a conta, o evento e o payload de origem em cada valor. Os contratos e cabeçalhos iniciais foram calibrados com as bases de Santos de 2025. Municípios e exercícios podem publicar layouts diferentes.

Contratos e bases oficiais. [API do TCE-SP](https://transparencia.tce.sp.gov.br/apis) · [Arquivos de Santos de 2025](https://transparencia.tce.sp.gov.br/municipio/santos/2025) · [Swagger do SICONFI](https://apidatalake.tesouro.gov.br/docs/siconfi/) · [Especificação Swagger](https://apidatalake.tesouro.gov.br/docs/siconfi.yaml)

## API interna

A interface [Swagger](http://127.0.0.1:8000/docs) permite inspecionar e executar as operações.

| Método e rota | Operação |
|---|---|
| `POST /api/sync` · `GET /api/sync/{job}` | Iniciar sincronização e consultar progresso |
| `POST /api/importar/preview` · `POST /api/importar` | Ler cabeçalhos e amostra, normalizar e salvar o upload |
| `GET /api/perfis` | Ler perfis de coluna salvos para o ERP |
| `GET /api/lotes` · `GET /api/lotes/{batch}/payload` · `POST /api/lotes/{batch}/ativar` | Inspecionar lote, consultar bruto e trocar versão ativa |
| `GET /api/comparar-lotes` | Comparar os totais de dois lotes do mesmo período e conjunto |
| `GET /api/resumo` · `GET /api/lancamentos` | Consultar matriz, grupos e lançamentos com filtros e paginação |
| `GET /api/entregas` · `GET /api/mapeamento` | Ler extrato federal e regras em vigor |
| `GET /api/conciliacao` · `GET /api/exportar` | Comparar origens e baixar relatórios |

## Sistema Contábil, Conciliação e BI

- **Sistema Contábil.** Importe CSV, XLS, XLSX ou ZIP com CSV/XLSX. Selecione Receitas, Empenhos, Liquidações, Pagamentos, Restos a Pagar ou Geral. Data/Mês e Valor são obrigatórios. Geral também exige Tipo/Bloco. Nas despesas, mapeie Beneficiário e, quando disponíveis, CPF/CNPJ e Empenho. Os perfis ficam separados por conjunto. Um lote dedicado tem prioridade sobre registros do mesmo bloco e mês oriundos do conjunto Geral.
- **Grid e layouts.** O modo inicial é detalhado e cronológico. Abra **Colunas** para ver os campos normalizados e os cabeçalhos brutos, escolher visibilidade e ordenar. Use os filtros abaixo dos cabeçalhos e o formato `início..fim` para faixas. Por exemplo, `100,00..500,00` para valor e `2025-01-01..2025-01-31` para data. Em Receitas, use os atalhos tributários ou procure pelo texto. Layouts favoritos preservam colunas, ordenação e filtros e podem ser definidos como padrão da aba. As exportações da visão abrangem todos os registros filtrados, em todas as páginas.
- **Conciliação.** O Resumo 3 Vias compara os totais mensais e preserva a diferença entre valores ausentes e zero. Nas despesas, escolha lançamento a lançamento ou agregação por beneficiário e mês. CPF/CNPJ, quando identificável, e o nome normalizado ajudam no cruzamento. Para divergência de beneficiário, o motor exige documento, valor e data correspondentes. Casos ambíguos podem aparecer como ausentes. O SICONFI aparece em conferência agregada de despesas. Em Receitas, o motor prioriza códigos equivalentes e usa a descrição para encontrar classificações sem código quando o vínculo é inequívoco. A visão conserva órgão e beneficiário disponíveis para conferência.
- **Gráficos & BI.** Veja a evolução de todos os exercícios carregados, o ranking de arrecadação e um construtor com métricas, filtros, dimensões originais e séries. Os painéis favoritos ficam no SQLite. Cada gráfico gera PNG e o construtor exporta o recorte em CSV.

As rotas novas estão documentadas no Swagger em `/api/layouts`, `/api/conciliacao/detalhada`, `/api/analytics` e `/api/bi-views`. Os parâmetros de filtro, ordenação e exportação também estão disponíveis em `/api/lancamentos`.

## Testes

No Windows, execute `.\.venv\Scripts\python.exe -m pytest -q`. No Linux ou macOS, use `.venv/bin/python -m pytest -q`. Execute `npm --prefix frontend run build` para verificar tipos TypeScript e compilar os arquivos estáticos.
=======
# gerenciador-de-anos-anteriores
///
>>>>>>> 9cf249156875dba055c6b0255b5c8b20eafe4d14
