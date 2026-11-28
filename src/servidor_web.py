"""Interface HTTP local. Não é um servidor para publicação na internet."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import webbrowser

from assistente import consultar, formatar, resultado_registro

WEB = Path(__file__).resolve().parents[1] / 'web'
ARQUIVOS = {
    '/': ('index.html', 'text/html; charset=utf-8'),
    '/style.css': ('style.css', 'text/css; charset=utf-8'),
    '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
    # Textos de exibição em inglês; a base verificada continua em data/base.json.
    '/en.json': ('en.json', 'application/json; charset=utf-8'),
    '/favicon.svg': ('favicon.svg', 'image/svg+xml'),
}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; "
       "connect-src 'self'; img-src 'self' data:; base-uri 'none'; "
       "frame-ancestors 'none'; form-action 'self'")


def previa(registro):
    return {c: registro[c] for c in ['id', 'tema', 'subtema', 'titulo']}


def criar_servidor(base, porta=0):
    """Porta 0 escolhe porta livre nos testes; bind nunca sai de loopback."""
    class Handler(BaseHTTPRequestHandler):
        server_version = 'CitizenAssist/1.0'

        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, *args):
            # Nem URLs, nem corpos de consultas são registrados.
            pass

        def responder(self, codigo, conteudo, tipo='application/json; charset=utf-8'):
            if isinstance(conteudo, dict):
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

        def origem_valida(self):
            porta_real = self.server.server_address[1]
            hosts = {f'127.0.0.1:{porta_real}', f'localhost:{porta_real}'}
            if self.headers.get('Host') not in hosts:
                self.erro(403, 'Acesso disponível somente pelo endereço local da aplicação.')
                return False
            origem = self.headers.get('Origin')
            if origem is not None and origem not in {f'http://{h}' for h in hosts}:
                self.erro(403, 'Origem da consulta não autorizada. Abra a aplicação pelo endereço local.')
                return False
            return True

        def do_GET(self):
            if not self.origem_valida():
                return
            if self.path == '/api/base':
                self.responder(200, {'temas': list(base.temas.values()),
                                     'orientacoes': [previa(r) for r in base.registros]})
            elif self.path in ARQUIVOS:
                nome, tipo = ARQUIVOS[self.path]
                try:
                    conteudo = (WEB / nome).read_bytes()
                except OSError:
                    self.erro(503, 'Interface indisponível. Confira a pasta web do projeto.')
                    return
                self.responder(200, conteudo, tipo)
            else:
                self.erro(404, 'Página não encontrada.')

        def do_POST(self):
            if not self.origem_valida():
                return
            if self.path != '/api/consulta':
                self.erro(404, 'Consulta não encontrada.')
                return
            if self.headers.get_content_type() != 'application/json':
                self.erro(415, 'Envie a consulta em JSON pela interface.')
                return
            try:
                tamanho = int(self.headers.get('Content-Length', '0'))
            except ValueError:
                self.erro(400, 'Tamanho de consulta inválido.')
                return
            if tamanho > 8192:
                self.erro(413, 'Consulta muito longa. Use até 1000 caracteres.')
                return
            if tamanho <= 0:
                self.erro(400, 'Envie uma pergunta ou escolha uma orientação.')
                return
            try:
                dados = json.loads(self.rfile.read(tamanho).decode('utf-8'))
            except (ValueError, UnicodeError, TimeoutError):
                self.erro(400, 'Consulta inválida. Tente novamente pela interface.')
                return
            if not isinstance(dados, dict) or set(dados) not in [{'pergunta'}, {'id'}]:
                self.erro(400, 'Informe uma pergunta ou um identificador, separadamente.')
                return
            chave = next(iter(dados))
            if not isinstance(dados[chave], str):
                self.erro(400, 'A consulta deve ser um texto.')
                return
            if chave == 'id':
                registro = base.por_id.get(dados['id'])
                if registro is None:
                    self.erro(404, 'Orientação não encontrada. Escolha uma das opções disponíveis.')
                    return
                resultado = resultado_registro(registro)
            else:
                resultado = consultar(base, dados['pergunta'])
            # Não devolver a pergunta recebida; apenas registros públicos e estados.
            registros = resultado.registros if resultado.status == 'respondida' else [previa(r) for r in resultado.registros]
            self.responder(200, {'status': resultado.status, 'mensagem': resultado.mensagem,
                                 'registros': registros, 'desatualizado': resultado.desatualizado,
                                 'formatos': {m: formatar(base, resultado, m) for m in ['A', 'B']}})

        def do_OPTIONS(self):
            self.erro(405, 'A aplicação aceita somente consultas da interface local.')

    return ThreadingHTTPServer(('127.0.0.1', porta), Handler)


def iniciar(base, porta=8765, abrir=False):
    if not 1 <= porta <= 65535:
        print('Escolha uma porta entre 1 e 65535.', file=sys.stderr)
        return 2
    try:
        servidor = criar_servidor(base, porta)
    except OSError:
        print(f'Não foi possível abrir a porta {porta}. Feche a outra instância ou use --porta com outro número.', file=sys.stderr)
        return 2
    url = f'http://127.0.0.1:{porta}/'
    print(f'Citizen Assist AI\nAbra no navegador: {url}\nUso local. Para encerrar, pressione Ctrl+C.', flush=True)
    if abrir:
        webbrowser.open(url)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print('\nAplicação encerrada.')
    finally:
        servidor.server_close()
    return 0
