from pathlib import Path
from html import escape
from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor
from reportlab.platypus import Paragraph
from reportlab.lib.styles import ParagraphStyle
from textwrap import wrap
import pymupdf
from PIL import Image

out=Path('output/pdf'); out.mkdir(parents=True,exist_ok=True)
tmp=Path('tmp/pdfs'); tmp.mkdir(parents=True,exist_ok=True)
pdf=out/'Guia-de-estudo-Conciliacao-Municipal-V2.pdf'
c=canvas.Canvas(str(pdf),pagesize=(595,842))
c.setTitle('Conciliação Contábil Municipal V2 | Guia de estudo')
navy='#122D42'; teal='#086C62'; gray='#405667'; pale='#EDF5F5'
n=0
def page(title, subtitle):
    global n,y
    n+=1
    c.setFillColor(HexColor(navy)); c.rect(0,697,595,145,fill=1,stroke=0)
    c.setFillColor(HexColor('#A5DED2')); c.setFont('Helvetica-Bold',10); c.drawString(47,802,'CONCILIAÇÃO CONTÁBIL MUNICIPAL  /  VERSÃO 2')
    c.setFillColor(HexColor('#FFFFFF')); c.setFont('Helvetica-Bold',28); c.drawString(47,758,title)
    c.setFont('Helvetica',12); c.drawString(47,730,subtitle)
    c.setStrokeColor(HexColor('#DAE4EA')); c.line(47,53,548,53)
    c.setFont('Helvetica',9); c.setFillColor(HexColor(gray)); c.drawString(47,35,'Guia de estudo  |  Trechos selecionados do projeto'); c.drawRightString(548,35,f'{n:02d} / 05')
    y=668
def para(s,bold=False):
    global y
    p=Paragraph(s,ParagraphStyle('body',fontName='Helvetica-Bold' if bold else 'Helvetica',fontSize=11,leading=16,textColor=HexColor(teal if bold else gray)))
    _,h=p.wrap(501,600); y-=h; p.drawOn(c,47,y); y-=9
def code(path,marker,notes):
    global y
    lines=Path(path).read_text(encoding='utf-8').splitlines()
    i=next(i for i,line in enumerate(lines) if marker in line)
    para(f'{path} · linhas {i+1} a {i+len(notes)}',True)
    body=[]
    for j,line in enumerate(lines[i:i+len(notes)],i+1):
        pieces=wrap(line,width=87,replace_whitespace=False,drop_whitespace=False) or ['']
        body.extend([(str(j) if k==0 else '',piece) for k,piece in enumerate(pieces)])
    h=len(body)*12+18
    c.setFillColor(HexColor(pale)); c.roundRect(47,y-h,501,h,7,fill=1,stroke=0)
    c.setFont('Courier',8.8); c.setFillColor(HexColor(navy))
    for k,(number,line) in enumerate(body):
        c.drawRightString(73,y-15-k*12,number); c.drawString(83,y-15-k*12,line)
    y-=h+13
    for j,note in enumerate(notes,i+1):
        if note: para(f'<b>Linha {j}.</b> {note}')
def end():
    assert y>68,(n,y)
    c.showPage()

page('Do dado à conferência','Um guia para entender o sistema e começar a ler o código.')
para('O que a versão 2 faz',True)
para('Reúne os dados do AUDESP (Tribunal de Contas de São Paulo), do SICONFI (Tesouro Nacional) e do ERP (sistema contábil interno). Você consulta os registros, compara os valores e exporta o que precisa verificar.')
para('O caminho de um lançamento',True)
for s in ['<b>1. Entrada.</b> Você importa uma planilha ou sincroniza uma fonte oficial.', '<b>2. Padronização.</b> O Python identifica data, mês, bloco e valor, conservando as colunas originais.', '<b>3. Armazenamento.</b> O SQLite guarda os lotes e os registros no computador.', '<b>4. Consulta.</b> O FastAPI recebe os pedidos da interface e devolve os dados para a tabela ou o gráfico.']:
    para(s)
para('Onde estudar no projeto',True)
para('<b>frontend/src</b> reúne as telas escritas em TypeScript com React. <b>backend</b> reúne as regras em Python. O <b>FastAPI</b> faz a ponte entre as duas partes. O <b>SQLite</b> é o banco local. O <b>ECharts</b> desenha os gráficos.')
para('Como ler os exemplos',True)
para('Abra o arquivo indicado e procure a primeira linha do trecho. Os números ao lado do código apontam para a versão analisada. Cada página comenta um trecho escolhido. Leia primeiro o que ele faz, depois acompanhe as linhas.')
end()

page('A tela e os valores','Como a tabela abre e como os centavos viram reais na tela.')
code('frontend/src/tables.tsx','const [group, setGroup]',[
    '<b>group</b> guarda a escolha atual. <b>false</b> faz a tabela abrir com cada lançamento em uma linha. <b>setGroup</b> muda a escolha quando você marca Agrupar.',
    'O símbolo <b>===</b> verifica se o bloco selecionado é Receitas. A resposta é verdadeira ou falsa.',
    'A lista <b>keys</b> começa com mês e data. Para despesas, a condição também inclui documento e fornecedor.',
    'A lista acrescenta conta PCASP para SICONFI e quantidade quando o agrupamento está ativo.'
])
code('frontend/src/api.ts','export function money',[
    '<b>function</b> cria uma tarefa com nome. Esta recebe um valor chamado <b>cents</b>.',
    'Se for número, divide por 100 para exibir em reais e aplica a formatação de moeda. Para um valor ausente, exibe um traço.',
    'A chave fecha a função.'
])
para('<b>Exemplo.</b> A tela recebe 125050 centavos e escreve R$ 1.250,50. O cálculo contábil no backend usa centavos inteiros. Um zero informado aparece como R$ 0,00.')
end()

page('Planilhas e perfis','Como a importação encontra as colunas certas de cada conjunto.')
para('Se a planilha chama o fornecedor de <b>Credor</b>, você associa essa coluna ao campo <b>Beneficiário</b>. O perfil salvo guarda essa associação. Em um conjunto dedicado, como Empenhos, o próprio conjunto define o bloco. Uma planilha Geral precisa informar o bloco de cada linha.')
code('backend/main.py','def profiles(',[
    '<b>def</b> declara uma função Python. Ela recebe o conjunto escolhido e usa <b>erp</b> como valor padrão.',
    'A condição traduz o nome Geral para a chave interna <b>erp</b>.',
    '<b>with</b> abre a conexão com o banco para esta operação.',
    '<b>return</b> devolve os perfis, organizados pelo nome. <b>json.loads</b> lê o mapeamento que foi salvo como texto.',
    'O comando <b>SELECT</b> busca os perfis do conjunto solicitado e os ordena pelo nome. O <b>?</b> recebe o valor de <b>conjunto</b>.'
])
para('O que acontece com as colunas extras',True)
para('O backend conserva a linha original no campo <b>bruto</b>. Se a planilha vier com “Unidade extra”, você poderá encontrar essa coluna no seletor do grid, mesmo que ela tenha ficado sem mapeamento na importação.')
end()

page('A regra da conciliação','Como o sistema compara despesas, receitas e diferenças.')
code('backend/ledger.py','def key(value)',[
    'A função recebe um valor a ser usado em buscas e comparações.',
    'Transforma o valor em texto e chama a normalização. A função chamada uniformiza maiúsculas, acentos e pontuação.'
])
para('Despesas, na prática',True)
para('O pareamento consulta <b>backend/reconciliation.py</b>. Ele compara beneficiário, mês e valor. Usa CPF/CNPJ quando identificável e aproveita o documento quando disponível. Também é possível comparar o total do beneficiário no mês.')
para('<b>Exemplo.</b> “Água Ltda.” e “AGUA S.A.” podem ser tratados como o mesmo nome após a normalização. Se as duas bases têm o mesmo empenho e valor compatível, o resultado pode ser OK. Se o ERP registra R$ 250,00 e o AUDESP R$ 240,00 para o lançamento identificado, a diferença ERP menos AUDESP é R$ 10,00.')
para('Quando o documento, o valor e a data coincidem, mas o beneficiário é diferente, a aplicação pode indicar <b>Divergência de Beneficiário</b>. Casos sem correspondência segura aparecem de um só lado. O SICONFI participa da conferência agregada das despesas.')
para('Nas receitas, a conciliação prioriza mês e código contábil. A descrição ajuda a vincular itens sem código quando a associação é inequívoca. No grid, procurar por IPTU também encontra a denominação por extenso.')
end()

page('Gráficos e prática','Entenda a evolução anual e experimente com dados fictícios.')
code('backend/analytics.py','def annual(',[
    'A função recebe o município e a fonte que você selecionou.',
    '<b>{}</b> cria um dicionário vazio, uma estrutura que pode guardar resultados por ano.',
    '<b>for</b> percorre os totais que o SQLite calculou para o município e a fonte.',
    'Se o ano ainda não existe no resultado, cria uma entrada para ele. Depois, preenche o valor do bloco daquela linha.',
    'Devolve os totais e os anos com receita. A interface usa esses dados na evolução anual e no seletor do ranking.'
])
para('Exercício de cinco minutos',True)
para('1. Em uma base de teste, importe uma planilha de Receitas com as colunas Data, Descrição e Valor. Use 02/01/2025, IPTU e 100,00 em uma linha e 04/01/2025, ISS e 50,00 em outra.')
para('2. Abra Receitas no Sistema Contábil. Clique em IPTU e exporte o CSV da visão. O resultado esperado é um lançamento de R$ 100,00.')
para('3. Abra Gráficos &amp; BI, escolha Sistema Contábil e consulte 2025. O total esperado é R$ 150,00 se essa base de teste contiver apenas as duas linhas.')
end()

c.save()
doc=pymupdf.open(pdf)
assert len(doc)==5 and all(len(p.get_text())>700 for p in doc)
sheet=Image.new('RGB',(990,940),'#dbe4e9')
for i,p in enumerate(doc):
    pix=p.get_pixmap(matrix=pymupdf.Matrix(.54,.54),alpha=False)
    data=Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
    sheet.paste(data,((i%3)*330+4,(i//3)*470+4))
sheet.save(tmp/'guia-revisao.png')
print(pdf.resolve())
