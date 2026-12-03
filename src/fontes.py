"""Leitura das páginas oficiais para manutenção da base.

Este módulo acessa a rede e por isso não pode ser importado por assistente.py,
servidor_web.py ou sistema.py: a resposta ao cidadão continua sem rede.
Nenhum modelo é chamado aqui.
"""
from dataclasses import dataclass, field
import hashlib
from html.parser import HTMLParser
import re
import unicodedata
import urllib.error
import urllib.request
from urllib.parse import urldefrag, urljoin, urlsplit, urlunsplit
import posixpath

VERSAO_EXTRATOR = 2
AGENTE = 'citizen-assist-ai/0.1 (verificacao de fontes; github.com/paulo-faulstich/citizen-assist-ai)'
LIMITE_SALTOS = 5
LIMITE_BYTES = 3_000_000
TRECHO_MINIMO = 20


def url_oficial(url):
    """Mesma regra da base: HTTPS, domínio GOV.BR, sem usuário, porta padrão."""
    try:
        partes = urlsplit(url)
        porta = partes.port
    except ValueError:
        return False
    host = (partes.hostname or '').lower()
    return (partes.scheme == 'https' and (host == 'gov.br' or host.endswith('.gov.br'))
            and not partes.username and not partes.password and porta in {None, 443})


@dataclass
class Captura:
    url_pedida: str
    saltos: list            # [(url, status)], na ordem em que foram abertos
    url_final: str
    status: int             # 0 quando não houve resposta
    html: str = ''
    erro: str = ''          # '', 'url_nao_oficial', 'redirecionamento_fora_do_govbr',
                            # 'redirecionamentos_demais', 'rede', 'grande_demais'
    destino_recusado: str = ''

    @property
    def movida(self):
        return len(self.saltos) > 1 or bool(self.destino_recusado)


class _SemRedirecionar(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _transporte_http(url, timeout):
    """Uma requisição, sem seguir redirecionamento. Devolve (status, cabeçalhos, corpo)."""
    abridor = urllib.request.build_opener(_SemRedirecionar)
    pedido = urllib.request.Request(url, headers={'User-Agent': AGENTE, 'Accept': 'text/html'})
    try:
        with abridor.open(pedido, timeout=timeout) as resposta:
            return resposta.status, dict(resposta.headers), resposta.read(LIMITE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers or {}), exc.read(LIMITE_BYTES + 1)


def buscar(url, transporte=None, timeout=20):
    """Abre a página seguindo um salto por vez; cada salto obedece a url_oficial."""
    transporte = transporte or _transporte_http
    if not url_oficial(url):
        return Captura(url, [], url, 0, erro='url_nao_oficial')
    saltos, atual = [], url
    for _ in range(LIMITE_SALTOS + 1):
        try:
            status, cabecalhos, corpo = transporte(atual, timeout)
        except (OSError, ValueError) as exc:
            saltos.append((atual, 0))
            return Captura(url, saltos, atual, 0, erro='rede: ' + type(exc).__name__)
        saltos.append((atual, status))
        cabecalhos = {k.lower(): v for k, v in cabecalhos.items()}
        if status in {301, 302, 303, 307, 308} and cabecalhos.get('location'):
            destino = urljoin(atual, cabecalhos['location'])
            if not url_oficial(destino):
                return Captura(url, saltos, atual, status, erro='redirecionamento_fora_do_govbr',
                               destino_recusado=destino)
            atual = destino
            continue
        if len(corpo) > LIMITE_BYTES:
            return Captura(url, saltos, atual, status, erro='grande_demais')
        achado = re.search(r'charset=([\w-]+)', cabecalhos.get('content-type', ''))
        try:
            html = corpo.decode(achado.group(1) if achado else 'utf-8', errors='replace')
        except LookupError:
            html = corpo.decode('utf-8', errors='replace')
        return Captura(url, saltos, atual, status, html=html)
    return Captura(url, saltos, atual, saltos[-1][1], erro='redirecionamentos_demais')


# --- extração -------------------------------------------------------------

VAZIAS = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta',
          'param', 'source', 'track', 'wbr'}
BLOCO = {'address', 'article', 'aside', 'blockquote', 'br', 'dd', 'div', 'dl', 'dt',
         'fieldset', 'figcaption', 'figure', 'footer', 'form', 'h1', 'h2', 'h3', 'h4', 'h5',
         'h6', 'header', 'hr', 'li', 'main', 'ol', 'p', 'pre', 'section', 'table', 'td', 'th',
         'tr', 'ul'}
TITULOS = {'h1', 'h2', 'h3', 'h4', 'h5', 'h6'}
# Nunca viram texto: código, navegação e o que não é conteúdo da página.
IGNORAR_TAGS = {'script', 'style', 'noscript', 'svg', 'template', 'nav', 'iframe', 'button',
                'select', 'textarea'}
# Mudam todo dia ou repetem o endereço da própria página. Ficam fora do texto e do hash.
IGNORAR_CLASSES = {'avaliacao-container', 'tooltip_templates', 'tooltip_content', 'social-links',
                   'documentByLine', 'informacao-foi-util', 'erro-avaliacao', 'sr-only',
                   # "Serviços recomendados para você": muda conforme quem visita.
                   'govbr-recom-wrapper', 'govbr-recom-servico'}
RAIZES = ['content', 'main-content']
OCULTO = re.compile(r'display\s*:\s*none|visibility\s*:\s*hidden', re.I)
MODIFICADA = re.compile(r'[ÚU]ltima\s+Modifica[çc][ãa]o:?\s*(\d{2})/(\d{2})/(\d{4})', re.I)


@dataclass
class Pagina:
    url: str
    titulo: str
    texto: str               # uma linha por bloco; é contra ele que os trechos são conferidos
    secoes: list             # [{'titulo': str, 'texto': str}]
    links: list              # [(texto, endereço)] na ordem da página
    modificada_em: str       # 'AAAA-MM-DD' ou ''
    ocultos: int             # elementos escondidos que foram descartados
    raiz: str                # onde o conteúdo foi encontrado: 'content', 'main', 'body'...
    texto_sha256: str = field(default='')
    extrator: int = VERSAO_EXTRATOR


def normalizar_url(url):
    """Remove segmentos '..' e '.' e trata domínio sem caminho como '/'."""
    partes = urlsplit(url)
    if partes.scheme not in {'http', 'https'}:
        return url
    caminho = posixpath.normpath(partes.path) if partes.path else '/'
    if partes.path.endswith('/') and not caminho.endswith('/'):
        caminho += '/'
    caminho = '/' + caminho.lstrip('/') if caminho not in {'.', ''} else '/'
    while caminho.startswith('/../'):
        caminho = caminho[3:]
    return urlunsplit((partes.scheme, partes.netloc.lower(), caminho, partes.query, partes.fragment))


def _limpar(texto):
    return ' '.join(unicodedata.normalize('NFC', texto).split())


class _Extrator(HTMLParser):
    def __init__(self, url):
        super().__init__(convert_charrefs=True)
        self.url = url
        self.pilha = []          # [(tag, ignorar, raiz, titulo)]
        self.dentro = 0          # profundidade dentro da raiz escolhida
        self.ignorando = 0
        self.linhas = [[]]       # blocos de texto em construção
        self.marcas = []         # (índice do bloco, é título)
        self.links, self.link_aberto = [], None
        self.titulo_doc, self.em_title = '', False
        self.ocultos = 0
        self.modificada = ''
        self.em_assinatura = 0

    def _quebra(self, titulo=False):
        if self.linhas[-1]:
            self.linhas.append([])
        if titulo:
            self.marcas.append(len(self.linhas) - 1)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'title' and not self.titulo_doc:
            self.em_title = True
        classes = set((a.get('class') or '').split())
        oculto = 'hidden' in a or bool(OCULTO.search(a.get('style') or ''))
        assinatura = 'documentByLine' in classes
        ignorar = tag in IGNORAR_TAGS or bool(classes & IGNORAR_CLASSES) or oculto
        raiz = not self.dentro and self.alvo(tag, a)
        titulo = tag in TITULOS or (tag == 'a' and 'titulo' in classes)
        if self.dentro and not self.ignorando:
            if oculto:
                self.ocultos += 1
            if not ignorar:
                if tag in BLOCO or titulo:
                    self._quebra(titulo)
                if tag == 'img' and _limpar(a.get('alt') or ''):
                    self._quebra()
                    self.linhas[-1].append('[imagem: ' + _limpar(a['alt']) + ']')
                    self._quebra()
                if tag == 'a' and a.get('href') and not titulo:
                    self.link_aberto = [normalizar_url(urljoin(self.url, a['href'].strip())), []]
        if tag in VAZIAS:
            return
        self.pilha.append((tag, ignorar, raiz, titulo, assinatura))
        self.ignorando += ignorar
        self.dentro += bool(raiz) or (1 if self.dentro else 0)
        self.em_assinatura += assinatura

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VAZIAS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == 'title':
            self.em_title = False
        if tag in VAZIAS or not any(p[0] == tag for p in self.pilha):
            return
        while self.pilha:
            aberta, ignorar, raiz, titulo, assinatura = self.pilha.pop()
            self.ignorando -= ignorar
            self.em_assinatura -= assinatura
            if self.dentro:
                self.dentro -= 1
            if self.dentro and not self.ignorando:
                if aberta == 'a' and self.link_aberto:
                    endereco, partes = self.link_aberto
                    self.link_aberto = None
                    sem_ancora = urldefrag(endereco)[0]
                    if endereco.startswith(('http://', 'https://', 'mailto:')) and sem_ancora != urldefrag(self.url)[0]:
                        self.links.append((_limpar(''.join(partes)), endereco))
                if aberta in BLOCO or titulo:
                    self._quebra()
            if aberta == tag:
                break

    def handle_data(self, dados):
        if self.em_title:
            self.titulo_doc += dados
        if self.em_assinatura and not self.modificada:
            achado = MODIFICADA.search(dados)
            if achado:
                self.modificada = '-'.join(reversed(achado.groups()))
        if self.dentro and not self.ignorando and dados.strip():
            self.linhas[-1].append(dados)
            if self.link_aberto:
                self.link_aberto[1].append(dados)

    def alvo(self, tag, a):
        raise NotImplementedError


def _extrair_com(html, url, alvo):
    extrator = _Extrator(url)
    extrator.alvo = alvo
    extrator.feed(html)
    extrator.close()
    return extrator


def extrair(html, url):
    """Texto do conteúdo principal, sem os campos que mudam todo dia."""
    tentativas = [(i, lambda tag, a, i=i: a.get('id') == i) for i in RAIZES]
    tentativas += [('main', lambda tag, a: tag == 'main'), ('body', lambda tag, a: tag == 'body')]
    for nome, alvo in tentativas:
        e = _extrair_com(html, url, alvo)
        blocos = [_limpar(''.join(b)) for b in e.linhas]
        if any(blocos):
            break
    marcas = set(e.marcas)
    linhas, secoes = [], [{'titulo': '', 'linhas': []}]
    for i, bloco in enumerate(blocos):
        if not bloco:
            continue
        linhas.append(bloco)
        if i in marcas:
            secoes.append({'titulo': bloco, 'linhas': []})
        else:
            secoes[-1]['linhas'].append(bloco)
    secoes = [{'titulo': s['titulo'], 'texto': '\n'.join(s['linhas'])}
              for s in secoes if s['titulo'] or s['linhas']]
    texto = '\n'.join(linhas)
    pagina = Pagina(url=url, titulo=_limpar(e.titulo_doc), texto=texto, secoes=secoes,
                    links=e.links, modificada_em=e.modificada, ocultos=e.ocultos, raiz=nome)
    pagina.texto_sha256 = sha_pagina(texto, e.links)
    return pagina


def sha_pagina(texto, links):
    """O hash cobre o texto e o destino dos links: um link trocado é mudança."""
    corpo = texto + '\n--links--\n' + '\n'.join(f'{t}\t{u}' for t, u in links)
    return hashlib.sha256(corpo.encode('utf-8')).hexdigest()


def contem_trecho(texto, trecho):
    """Palavra por palavra, ignorando só diferenças de espaço e de composição Unicode."""
    alvo = _limpar(trecho)
    return len(alvo) >= TRECHO_MINIMO and alvo in _limpar(texto)
