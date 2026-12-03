"""Tela de revisão da fila. Execute: python3 src/manutencao.py tela

Servidor separado do servidor do cidadão (servidor_web.py): outra porta, outras rotas,
e só ele tem rotas que escrevem. Lê a fila e decide pelos mesmos fila.aprovar e
fila.rejeitar do terminal, com o mesmo portão. Não chama modelo e não acessa a rede:
a captura e o agente continuam no comando `verificar`.

Uso local, em 127.0.0.1. Quem aprova é definido ao iniciar o servidor, não pelo navegador.
"""
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sys
import webbrowser

from assistente import carregar_base
from evidencias import carregar_evidencias, frases, situacao
import fila
from fila import Recusa

WEB = Path(__file__).resolve().parents[1] / 'web'
ARQUIVOS = {
    '/': ('revisao/index.html', 'text/html; charset=utf-8'),
    '/revisao.css': ('revisao/revisao.css', 'text/css; charset=utf-8'),
    '/revisao.js': ('revisao/revisao.js', 'text/javascript; charset=utf-8'),
    '/favicon.svg': ('favicon.svg', 'image/svg+xml'),
    # Tradução de exibição; as evidências continuam comparadas em português.
    '/traducoes.json': ('revisao/traducoes.json', 'application/json; charset=utf-8'),
}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; "
       "img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
ID_ITEM = re.compile(r'[A-Z][0-9]{2,}-\d{4}-\d{2}-\d{2}-[a-z]+(-\d+)?')
CAMPOS = ('orientacao', 'aviso', 'referencia', 'fonte')


def _historico(repo, limite=30):
    if not repo.historico.exists():
        return []
    linhas = [json.loads(l) for l in repo.historico.read_text(encoding='utf-8').splitlines() if l.strip()]
    return [{k: l.get(k) for k in ('quando', 'decisao', 'por', 'item', 'entrada', 'classe', 'origem', 'motivo', 'campos_alterados')}
            for l in reversed(linhas[-limite:])]


def _titulos_en(repo):
    """Títulos em inglês de web/en.json; sem o arquivo, a tela mostra o português."""
    try:
        return {k: v.get('titulo', '') for k, v in json.loads(repo.en.read_text(encoding='utf-8'))['registros'].items()}
    except (OSError, ValueError, KeyError, AttributeError):
        return {}


def estado_geral(repo, hoje=None):
    base = carregar_base(repo.base)
    evidencias = carregar_evidencias(repo.evidencias, base)
    estados = situacao(evidencias, base)
    titulos_en = _titulos_en(repo)
    itens = []
    for caminho in fila.itens(repo):
        item = fila.ler_json(caminho)
        registro = base.por_id.get(item.get('entrada'), {})
        itens.append({'id_item': caminho.stem, 'entrada': item.get('entrada'), 'titulo': registro.get('titulo', ''),
                      'titulo_en': titulos_en.get(item.get('entrada'), ''),
                      'classe': item.get('classe'), 'origem': item.get('origem'), 'criado_em': item.get('criado_em'),
                      'estado': fila.estado_item(repo, caminho, hoje)})
    return {
        'hoje': (hoje or date.today()).isoformat(),
        'entradas': [{'id': r['id'], 'titulo': r['titulo'], 'verificado_em': r['verificado_em'],
                      'situacao': estados[r['id']]} for r in base.registros],
        'fila': itens,
        'historico': _historico(repo),
    }


def detalhe_item(repo, id_item, hoje=None):
    caminho = repo.fila/f'{id_item}.json'
    if not ID_ITEM.fullmatch(id_item or '') or not caminho.exists():
        return None
    item = fila.ler_json(caminho)
    base = carregar_base(repo.base)
    registro = base.por_id.get(item['entrada'])
    proposta = item.get('proposta') or {}
    mudancas = [{'campo': c, 'antes': registro.get(c), 'depois': proposta[c],
                 'ingles': (proposta.get('en') or {}).get(c)}
                for c in CAMPOS if proposta.get(c) is not None and proposta[c] != registro.get(c)]
    # As marcadas usam os ids das frases da entrada como estava quando o agente leu.
    textos = {a['id']: a['texto'] for a in fila.afirmacoes_vazias(registro)}
    antigas = [{'id': a.get('id'), 'texto': textos.get(a.get('id'), ''), 'situacao': a.get('situacao'),
                'trecho': a.get('trecho')}
               for a in (item.get('agente') or {}).get('afirmacoes_marcadas', [])]
    return {
        'id_item': id_item, 'entrada': item['entrada'], 'titulo': registro['titulo'],
        'titulo_en': _titulos_en(repo).get(item['entrada'], ''), 'classe': item['classe'],
        'origem': item['origem'], 'nota': item.get('nota', ''), 'criado_em': item['criado_em'],
        'expira_em': item['expira_em'], 'pagina': item['pagina']['url'],
        'capturada_em': item['pagina']['capturada_em'], 'verificado_em': registro['verificado_em'],
        'afirmacoes': [{k: a.get(k) for k in ('id', 'campo', 'texto', 'origem', 'trecho')} for a in item['afirmacoes']],
        'marcadas': antigas,
        'mudancas': mudancas,
        'frases_atuais': {c: frases(registro[c]) for c in ('orientacao', 'aviso')},
        'estado': fila.estado_item(repo, caminho, hoje),
        'custo': (item.get('agente') or {}).get('custo'),
    }


def criar_servidor(repo, por, porta=0, hoje=None):
    """Porta 0 escolhe porta livre nos testes. `por` é quem assina as decisões."""
    if not isinstance(por, str) or not por.strip():
        raise ValueError('A tela de revisão precisa saber quem decide.')

    class Handler(BaseHTTPRequestHandler):
        server_version = 'CitizenAssistRevisao/1.0'

        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, *args):
            pass

        def responder(self, codigo, conteudo, tipo='application/json; charset=utf-8'):
            if isinstance(conteudo, (dict, list)):
                conteudo = json.dumps(conteudo, ensure_ascii=False).encode('utf-8')
            self.send_response(codigo)
            self.send_header('Content-Type', tipo)
            self.send_header('Content-Length', str(len(conteudo)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Security-Policy', CSP)
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.end_headers()
            self.wfile.write(conteudo)

        def erro(self, codigo, mensagem):
            self.responder(codigo, {'erro': mensagem})

        def hosts(self):
            porta_real = self.server.server_address[1]
            return {f'127.0.0.1:{porta_real}', f'localhost:{porta_real}'}

        def origem_valida(self, exigir_origem=False):
            if self.headers.get('Host') not in self.hosts():
                self.erro(403, 'Acesso disponível somente pelo endereço local.')
                return False
            origem = self.headers.get('Origin')
            if (origem is None and exigir_origem) or (origem is not None and origem not in {f'http://{h}' for h in self.hosts()}):
                self.erro(403, 'Origem não autorizada.')
                return False
            return True

        def do_GET(self):
            try:
                self._get()
            except Exception:   # nunca uma resposta vazia; o detalhe fica fora da página
                self.erro(500, 'Erro ao ler a fila.')

        def _get(self):
            if not self.origem_valida():
                return
            caminho, _, consulta = self.path.partition('?')
            if caminho == '/api/estado':
                self.responder(200, {**estado_geral(repo, hoje), 'revisor': por})
            elif caminho == '/api/item':
                id_item = consulta[3:] if consulta.startswith('id=') else ''
                detalhe = detalhe_item(repo, id_item, hoje)
                if detalhe is None:
                    self.erro(404, 'Item não está na fila.')
                else:
                    self.responder(200, detalhe)
            elif caminho in ARQUIVOS:
                nome, tipo = ARQUIVOS[caminho]
                try:
                    self.responder(200, (WEB / nome).read_bytes(), tipo)
                except OSError:
                    self.erro(503, 'Interface indisponível.')
            else:
                self.erro(404, 'Página não encontrada.')

        def do_POST(self):
            # Escrita exige Origin do próprio servidor: outra página aberta no navegador não decide nada.
            if not self.origem_valida(exigir_origem=True):
                return
            if self.path != '/api/decisao':
                self.erro(404, 'Rota não encontrada.')
                return
            if self.headers.get_content_type() != 'application/json':
                self.erro(415, 'Envie JSON.')
                return
            try:
                tamanho = int(self.headers.get('Content-Length', '0'))
            except ValueError:
                tamanho = -1
            if not 0 < tamanho <= 4096:
                self.erro(400, 'Pedido inválido.')
                return
            try:
                dados = json.loads(self.rfile.read(tamanho).decode('utf-8'))
            except (ValueError, UnicodeError, TimeoutError):
                self.erro(400, 'Pedido inválido.')
                return
            if not isinstance(dados, dict) or dados.get('decisao') not in {'aprovar', 'rejeitar'} \
                    or not isinstance(dados.get('id_item'), str) or not ID_ITEM.fullmatch(dados['id_item']):
                self.erro(400, 'Informe o item e a decisão.')
                return
            caminho = repo.fila/f"{dados['id_item']}.json"
            if not caminho.exists():
                self.erro(404, 'Item não está na fila.')
                return
            try:
                if dados['decisao'] == 'aprovar':
                    nova, alterados = fila.aprovar(repo, caminho, por, hoje)
                    self.responder(200, {'decisao': 'aprovado', 'por': por, 'campos_alterados': alterados,
                                         'verificado_em': nova['verificado_em']})
                else:
                    motivo = dados.get('motivo')
                    fila.rejeitar(repo, caminho, por, motivo if isinstance(motivo, str) else '')
                    self.responder(200, {'decisao': 'rejeitado', 'por': por})
            except Recusa as exc:
                self.erro(409, str(exc))

        def do_OPTIONS(self):
            self.erro(405, 'Método não aceito.')

    return ThreadingHTTPServer(('127.0.0.1', porta), Handler)


def iniciar(repo, por, porta=8766, abrir=False):
    try:
        servidor = criar_servidor(repo, por, porta)
    except (OSError, ValueError) as exc:
        print(f'Não foi possível abrir a tela de revisão na porta {porta}: {exc}', file=sys.stderr)
        return 2
    url = f'http://127.0.0.1:{porta}/'
    print(f'Revisão das fontes\nAbra no navegador: {url}\nDecisões assinadas por: {por}\nPara encerrar, pressione Ctrl+C.', flush=True)
    if abrir:
        webbrowser.open(url)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print('\nTela de revisão encerrada.')
    finally:
        servidor.server_close()
    return 0
