"""Agente de manutenção das fontes: lê a página oficial e propõe, nunca escreve.

O modelo recebe uma entrada e ferramentas só de leitura sobre o Contexto
(avaliar_fontes.Contexto). Termina chamando `registrar`. O resultado passa por
`conferir_resultado` antes de valer: um trecho que não está na página, um campo
proibido ou um endereço fora do GOV.BR transformam o resultado em `inconclusivo`.

Chamada à API por urllib, sem dependência. A chave vem de ANTHROPIC_API_KEY.
"""
import difflib
import hashlib
import json
import os
from pathlib import Path
import time
import urllib.error
import urllib.request

from assistente import contem_dado_pessoal, normalizar
from fila import URL_NO_TEXTO
from fontes import TRECHO_MINIMO, contem_trecho, url_oficial

RAIZ = Path(__file__).resolve().parents[1]
VERSAO_PROMPT = 'fontes-v1'
MODELO_PADRAO = 'claude-sonnet-5-5'
LIMITE_FERRAMENTAS = 8
LIMITE_ENDERECOS = 3
LIMITE_TURNOS = 12
MAX_TOKENS = 4096
CLASSES_AGENTE = ['cosmetica', 'fora_da_entrada', 'entrada_afetada', 'pagina_movida', 'inconclusivo']
CLASSES_PRIMEIRA = ['primeira_verificacao', 'entrada_afetada', 'pagina_movida', 'inconclusivo']


def primeira(versao):
    """Versões 'primeira-*' fazem a primeira verificação: não há cópia aprovada nem trechos."""
    return versao.startswith('primeira')
URL_API = 'https://api.anthropic.com/v1/messages'


def prompt_sistema(versao=VERSAO_PROMPT):
    return (RAIZ/'prompts'/f'{versao}.md').read_text(encoding='utf-8')


def sha_prompt(versao=VERSAO_PROMPT):
    return hashlib.sha256((RAIZ/'prompts'/f'{versao}.md').read_bytes()).hexdigest()


# --- ferramentas ------------------------------------------------------------------

_URL = {'type': 'string', 'description': 'Endereço completo, HTTPS, no GOV.BR.'}
FERRAMENTAS = [
    {'name': 'ler_entrada', 'description': 'A entrada, suas afirmações e os trechos aprovados da última vez.',
     'input_schema': {'type': 'object', 'properties': {}}},
    {'name': 'diferencas', 'description': 'Linhas que entraram (+) e saíram (-) da página de referência desde a cópia aprovada.',
     'input_schema': {'type': 'object', 'properties': {}}},
    {'name': 'abrir', 'description': 'Abre uma página do GOV.BR: status, redirecionamentos, seções numeradas e links. Conta no limite de endereços.',
     'input_schema': {'type': 'object', 'properties': {'url': _URL}, 'required': ['url']}},
    {'name': 'ler_secao', 'description': 'Texto de uma seção de uma página já aberta, pelo número que `abrir` mostrou.',
     'input_schema': {'type': 'object', 'properties': {'url': _URL, 'n': {'type': 'integer'}}, 'required': ['url', 'n']}},
    {'name': 'buscar', 'description': 'Linhas de uma página já aberta que contêm o termo (sem diferenciar acento e caixa), com o número da seção.',
     'input_schema': {'type': 'object', 'properties': {'url': _URL, 'termo': {'type': 'string'}}, 'required': ['url', 'termo']}},
    {'name': 'registrar', 'description': 'Encerra com o resultado. Chame uma vez.',
     'input_schema': {
         'type': 'object', 'required': ['classe', 'nota', 'afirmacoes', 'proposta'],
         'properties': {
             'classe': {'type': 'string', 'enum': CLASSES_AGENTE},
             'nota': {'type': 'string', 'description': 'O que mudou, em uma ou duas frases.'},
             'afirmacoes': {'type': 'array', 'items': {
                 'type': 'object', 'required': ['id', 'situacao'],
                 'properties': {'id': {'type': 'string'},
                                'situacao': {'type': 'string', 'enum': ['sustentada', 'contradita', 'sem_suporte']},
                                'trecho': {'type': ['string', 'null']}}}},
             'proposta': {'type': ['object', 'null'], 'properties': {
                 'orientacao': {'type': ['array', 'null'], 'items': {'type': 'object', 'properties': {
                     'texto': {'type': 'string'}, 'trecho': {'type': ['string', 'null']}}, 'required': ['texto']}},
                 'aviso': {'type': ['array', 'null'], 'items': {'type': 'object', 'properties': {
                     'texto': {'type': 'string'}, 'trecho': {'type': ['string', 'null']}}, 'required': ['texto']}},
                 'referencia': {'type': ['string', 'null']},
                 'fonte': {'type': ['string', 'null']},
                 'en': {'type': ['object', 'null'], 'properties': {
                     'orientacao': {'type': ['string', 'null']}, 'aviso': {'type': ['string', 'null']}}}}}}}},
]


def _sem_nulos(ferramentas):
    """Esquema da v2: sem tipos 'objeto ou nulo'. Na v1, o modelo às vezes devolvia esses campos como texto JSON."""
    registrar = json.loads(json.dumps(ferramentas[-1]))
    props = registrar['input_schema']['properties']
    props['afirmacoes']['items']['properties']['trecho'] = {'type': 'string'}
    frase = {'type': 'object', 'required': ['texto', 'trecho'],
             'properties': {'texto': {'type': 'string'}, 'trecho': {'type': 'string', 'description': 'Vazio em aviso do projeto.'}}}
    props['proposta'] = {'type': 'object', 'required': ['orientacao', 'aviso', 'referencia', 'en'], 'properties': {
        'orientacao': {'type': 'array', 'items': frase, 'description': 'Vazia se o campo não muda.'},
        'aviso': {'type': 'array', 'items': frase, 'description': 'Vazia se o campo não muda.'},
        'referencia': {'type': 'string', 'description': 'Vazio se o endereço não muda.'},
        'en': {'type': 'object', 'required': ['orientacao', 'aviso'], 'properties': {
            'orientacao': {'type': 'string'}, 'aviso': {'type': 'string'}}}}}
    return ferramentas[:-1] + [registrar]


def _primeira(ferramentas):
    registrar = json.loads(json.dumps(ferramentas[-1]))
    props = registrar['input_schema']['properties']
    props['classe']['enum'] = CLASSES_PRIMEIRA
    props['afirmacoes'] = {'type': 'array', 'description': 'Todas as frases da entrada.', 'items': {
        'type': 'object', 'required': ['id', 'origem', 'situacao', 'trecho'],
        'properties': {'id': {'type': 'string'},
                       'origem': {'type': 'string', 'enum': ['pagina', 'projeto']},
                       'situacao': {'type': 'string', 'enum': ['sustentada', 'contradita', 'sem_suporte'],
                                    'description': 'Em origem projeto, use sustentada.'},
                       'trecho': {'type': 'string', 'description': 'Vazio em origem projeto.'}}}}
    return ferramentas[:-1] + [registrar]


FERRAMENTAS_POR_VERSAO = {'fontes-v1': FERRAMENTAS, 'fontes-v2': _sem_nulos(FERRAMENTAS)}
FERRAMENTAS_POR_VERSAO['primeira-v1'] = _primeira(FERRAMENTAS_POR_VERSAO['fontes-v2'])


def ferramentas_da_versao(versao):
    return FERRAMENTAS_POR_VERSAO[versao]


def _pagina(texto):
    return f'<conteudo_da_pagina>\n{texto}\n</conteudo_da_pagina>'


class Ferramentas:
    """Executa as ferramentas sobre o Contexto e conta o orçamento."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.chamadas = 0
        self.enderecos = {ctx.registro['referencia']}

    def executar(self, nome, entrada):
        self.chamadas += 1
        if self.chamadas > LIMITE_FERRAMENTAS:
            return 'Orçamento de ferramentas esgotado. Chame registrar agora.'
        metodo = getattr(self, '_' + nome, None)
        if metodo is None:
            return f'Ferramenta desconhecida: {nome}.'
        try:
            return metodo(**(entrada or {}))
        except TypeError:
            return 'Parâmetros inválidos para esta ferramenta.'

    def _pagina_aberta(self, url):
        if url in self.ctx.abertas:
            return self.ctx.abertas[url]
        return None

    def _ler_entrada(self):
        r, ev = self.ctx.registro, self.ctx.evidencia
        return json.dumps({
            'id': r['id'], 'titulo': r['titulo'], 'referencia': r['referencia'],
            'orientacao': r['orientacao'], 'aviso': r['aviso'],
            'afirmacoes': [{k: a[k] for k in ('id', 'campo', 'texto', 'origem', 'trecho')} for a in ev['afirmacoes']],
        }, ensure_ascii=False, indent=1)

    def _diferencas(self):
        pagina = self.ctx.pagina
        if pagina is None:
            return 'A página de referência não abriu nesta execução; não há texto para comparar.'
        if not self.ctx.texto_aprovado:
            return 'Não há cópia aprovada desta página: é a primeira verificação. Use abrir, buscar e ler_secao.'
        antes, depois = self.ctx.texto_aprovado.splitlines(), pagina.texto.splitlines()
        linhas = [l for l in difflib.unified_diff(antes, depois, lineterm='', n=0)
                  if l[:1] in '+-' and not l.startswith(('+++', '---'))]
        if not linhas:
            return 'O texto é igual ao aprovado; só os links mudaram.'
        corpo = '\n'.join(linhas[:80])
        if len(linhas) > 80:
            corpo += f'\n... mais {len(linhas) - 80} linhas'
        return f'Endereço: {self.ctx.captura.url_final}\n' + _pagina(corpo[:8000])

    def _abrir(self, url):
        if url not in self.enderecos:
            if len(self.enderecos) >= LIMITE_ENDERECOS:
                return 'Limite de endereços atingido. Use as páginas já abertas.'
            self.enderecos.add(url)
        if url == self.ctx.registro['referencia']:
            captura, pagina = self.ctx.captura, self.ctx.pagina
        else:
            captura, pagina = self.ctx.abrir(url)
        partes = [f'Pedido: {url}', f'Status: {captura.status}',
                  'Saltos: ' + ' -> '.join(f'{u} ({s})' for u, s in captura.saltos),
                  f'Endereço final: {captura.url_final}']
        if captura.erro:
            partes.append(f'Erro: {captura.erro}')
        if captura.destino_recusado:
            partes.append(f'Redirecionamento recusado para: {captura.destino_recusado}')
        if pagina is None:
            return '\n'.join(partes + ['Sem conteúdo.'])
        self.ctx.abertas[url] = (captura, pagina)
        secoes = '\n'.join(f"{i}. {s['titulo'] or '(início)'} ({len(s['texto'])} caracteres)" for i, s in enumerate(pagina.secoes))
        links = '\n'.join(f'- {t or "(sem texto)"}: {u}' for t, u in pagina.links[:40])
        partes += [f'Título: {pagina.titulo}', f'Última modificação: {pagina.modificada_em or "-"}',
                   f'Tamanho do texto: {len(pagina.texto)} caracteres', 'Seções:\n' + secoes,
                   'Links:\n' + _pagina(links)]
        if len(pagina.texto) <= 2500:
            partes.append('Texto completo:\n' + _pagina(pagina.texto))
        return '\n'.join(partes)

    def _ler_secao(self, url, n):
        aberta = self._pagina_aberta(url)
        if not aberta or aberta[1] is None:
            return 'Abra a página antes com `abrir`.'
        secoes = aberta[1].secoes
        if not isinstance(n, int) or not 0 <= n < len(secoes):
            return f'Seção inexistente. Há {len(secoes)} seções (0 a {len(secoes) - 1}).'
        s = secoes[n]
        return _pagina(f"## {s['titulo']}\n{s['texto']}"[:8000])

    def _buscar(self, url, termo):
        aberta = self._pagina_aberta(url)
        if not aberta or aberta[1] is None:
            return 'Abra a página antes com `abrir`.'
        alvo = normalizar(termo or '')
        if len(alvo) < 3:
            return 'Termo curto demais.'
        achadas = []
        for i, s in enumerate(aberta[1].secoes):
            for linha in [s['titulo']] + s['texto'].splitlines():
                if alvo in normalizar(linha):
                    achadas.append(f'[seção {i}] {linha}')
        if not achadas:
            return 'Nenhuma linha com esse termo.'
        return _pagina('\n'.join(achadas[:20]))


# --- conferir o resultado -------------------------------------------------------------

def _textos_abertos(ctx):
    return [p.texto for c, p in ctx.abertas.values() if p is not None]


def _tem_trecho(ctx, trecho):
    return isinstance(trecho, str) and len(' '.join(trecho.split())) >= TRECHO_MINIMO and \
        any(contem_trecho(t, trecho) for t in _textos_abertos(ctx))


def _json(valor):
    """Modelos às vezes mandam um objeto aninhado como texto JSON. Lê; se não for JSON, devolve como veio."""
    if isinstance(valor, str) and valor.strip()[:1] in '{[':
        try:
            return json.loads(valor)
        except ValueError:
            return valor
    return valor


def _normalizar_formato(r):
    r = _json(r)
    if not isinstance(r, dict):
        raise ValueError('resultado não é um objeto')
    r = dict(r)
    r['afirmacoes'] = [_json(a) for a in (_json(r.get('afirmacoes')) or [])]
    proposta = _json(r.get('proposta'))
    if isinstance(proposta, str) and proposta.strip().lower() in {'', 'null', 'none'}:
        proposta = None
    if proposta is not None:
        if not isinstance(proposta, dict):
            raise ValueError('proposta em formato inválido')
        proposta = dict(proposta)
        for campo in ('orientacao', 'aviso'):
            itens = _json(proposta.get(campo))
            if itens is not None:
                if not isinstance(itens, list):
                    raise ValueError(f'{campo} proposto deve ser uma lista de frases')
                itens = [_json(i) for i in itens]
                if not all(isinstance(i, dict) for i in itens):
                    raise ValueError(f'{campo} proposto deve ter objetos com texto e trecho')
            proposta[campo] = itens
        en = _json(proposta.get('en'))
        if en is not None and not isinstance(en, dict):
            raise ValueError('inglês proposto em formato inválido')
        proposta['en'] = en
    r['proposta'] = proposta
    if not all(isinstance(a, dict) for a in r['afirmacoes']):
        raise ValueError('afirmações em formato inválido')
    return r


def conferir_resultado(ctx, r, modo_primeira=False):
    """Portão do lado do agente. Devolve o resultado limpo ou levanta ValueError com o motivo."""
    r = _normalizar_formato(r)
    classe = r.get('classe')
    if classe not in (CLASSES_PRIMEIRA if modo_primeira else CLASSES_AGENTE):
        raise ValueError(f'classe inválida: {classe}')
    ids = [a['id'] for a in ctx.evidencia['afirmacoes']]
    afirmacoes = []
    for a in r.get('afirmacoes') or []:
        if not isinstance(a, dict) or a.get('id') not in ids:
            raise ValueError(f"afirmação desconhecida: {a.get('id') if isinstance(a, dict) else a}")
        if a.get('situacao') not in {'sustentada', 'contradita', 'sem_suporte'}:
            raise ValueError(f"situação inválida em {a['id']}")
        item = {'id': a['id'], 'situacao': a['situacao'], 'trecho': a.get('trecho') or None}
        if modo_primeira:
            if a.get('origem') not in {'pagina', 'projeto'}:
                raise ValueError(f"origem inválida em {a['id']}")
            item['origem'] = a['origem']
            if a['origem'] == 'projeto':
                item.update(situacao='sustentada', trecho=None)
            elif a['situacao'] != 'sem_suporte' and not item['trecho']:
                raise ValueError(f"{a['id']} vem da página e não tem trecho")
        if item['trecho'] and not _tem_trecho(ctx, item['trecho']):
            raise ValueError(f"trecho de {a['id']} não está em nenhuma página aberta")
        afirmacoes.append(item)
    if modo_primeira:
        if sorted(a['id'] for a in afirmacoes) != sorted(ids):
            raise ValueError('a primeira verificação precisa de cada frase da entrada uma vez')
        if classe == 'primeira_verificacao' and any(a['origem'] == 'pagina' and a['situacao'] != 'sustentada' for a in afirmacoes):
            raise ValueError('primeira_verificacao com frase da página não sustentada')
    proposta = r.get('proposta') or None
    if proposta is not None:
        proposta = {k: (v if v not in ('', [], {}) else None) for k, v in proposta.items()}
        if proposta.get('en'):
            proposta['en'] = {k: (v or None) for k, v in proposta['en'].items()} if isinstance(proposta['en'], dict) else proposta['en']
    if proposta is not None and not any(proposta.get(c) for c in ('orientacao', 'aviso', 'referencia', 'fonte')):
        proposta = None
    if proposta is not None:
        if classe not in {'entrada_afetada', 'pagina_movida'}:
            raise ValueError(f'{classe} não leva proposta')
        if set(proposta) - {'orientacao', 'aviso', 'referencia', 'fonte', 'en'}:
            raise ValueError('proposta mexe em campo proibido')
        for campo in ('orientacao', 'aviso'):
            for item in proposta.get(campo) or []:
                texto = item.get('texto', '')
                if not texto.strip() or contem_dado_pessoal(texto) or URL_NO_TEXTO.search(texto):
                    raise ValueError(f'texto proposto inválido em {campo}')
                if item.get('trecho') and not _tem_trecho(ctx, item['trecho']):
                    raise ValueError(f'trecho da proposta de {campo} não está em nenhuma página aberta')
            if proposta.get(campo) and not ((proposta.get('en') or {}).get(campo) or '').strip():
                raise ValueError(f'falta o inglês de {campo}')
        ref = proposta.get('referencia')
        if ref:
            aberta = ctx.abertas.get(ref)
            if not url_oficial(ref) or not aberta or aberta[0].status != 200 or aberta[1] is None:
                raise ValueError('referência proposta não é uma página GOV.BR aberta com sucesso nesta execução')
    if classe == 'entrada_afetada' and not (proposta and (proposta.get('orientacao') or proposta.get('aviso'))):
        raise ValueError('entrada_afetada sem texto proposto')
    return {'classe': classe, 'nota': str(r.get('nota') or ''), 'afirmacoes': afirmacoes, 'proposta': proposta}


# --- cliente e loop ---------------------------------------------------------------------

def cliente_http(chave=None, modelo=None):
    chave = chave or os.environ.get('ANTHROPIC_API_KEY')
    if not chave:
        raise RuntimeError('Defina ANTHROPIC_API_KEY no ambiente para chamar o modelo.')
    modelo = modelo or os.environ.get('FONTES_MODELO', MODELO_PADRAO)

    def chamar(system, messages, tools):
        corpo = json.dumps({'model': modelo, 'max_tokens': MAX_TOKENS, 'system': system,
                            'messages': messages, 'tools': tools}).encode('utf-8')
        pedido = urllib.request.Request(URL_API, data=corpo, method='POST', headers={
            'x-api-key': chave, 'anthropic-version': '2023-06-01', 'content-type': 'application/json'})
        for tentativa in range(4):
            try:
                with urllib.request.urlopen(pedido, timeout=120) as resposta:
                    return json.loads(resposta.read())
            except urllib.error.HTTPError as exc:
                if exc.code in {429, 500, 502, 503, 529} and tentativa < 3:
                    time.sleep(2 ** tentativa * 2)
                    continue
                detalhe = exc.read()[:300].decode('utf-8', 'replace')
                raise RuntimeError(f'API respondeu {exc.code}: {detalhe}') from None
    chamar.modelo = modelo
    return chamar


def mensagem_inicial(ctx, modo_primeira=False):
    c = ctx.captura
    resumo = [f"Entrada {ctx.registro['id']} — {ctx.registro['titulo']}",
              f"Referência: {ctx.registro['referencia']}",
              f'Captura de hoje: status {c.status}, ' + ' -> '.join(f'{u} ({s})' for u, s in c.saltos),
              f'Endereço final: {c.url_final}']
    if c.erro:
        resumo.append(f'Erro na captura: {c.erro}' + (f' (destino: {c.destino_recusado})' if c.destino_recusado else ''))
    if modo_primeira:
        resumo.append('Primeira verificação: não há cópia aprovada nem trechos registrados.'
                      if ctx.pagina else 'Primeira verificação, e não há texto da página nesta captura.')
    else:
        resumo.append('A página abriu e o texto difere da cópia aprovada.' if ctx.pagina else 'Não há texto da página nesta captura.')
    return '\n'.join(resumo) + '\n\nEntrada e afirmações aprovadas:\n' + Ferramentas(ctx)._ler_entrada()


def agente(ctx, chamar=None, versao=VERSAO_PROMPT):
    """Roda o loop. Devolve um resultado no formato da suíte, com custo."""
    chamar = chamar or cliente_http()
    system = prompt_sistema(versao)
    ferramentas = Ferramentas(ctx)
    modo_primeira = primeira(versao)
    mensagens = [{'role': 'user', 'content': mensagem_inicial(ctx, modo_primeira)}]
    custo = {'chamadas': 0, 'tokens_entrada': 0, 'tokens_saida': 0, 'ferramentas': 0}
    final, avisos = None, 0
    for _ in range(LIMITE_TURNOS):
        resposta = chamar(system, mensagens, ferramentas_da_versao(versao))
        custo['chamadas'] += 1
        uso = resposta.get('usage') or {}
        custo['tokens_entrada'] += uso.get('input_tokens', 0) + uso.get('cache_read_input_tokens', 0) + uso.get('cache_creation_input_tokens', 0)
        custo['tokens_saida'] += uso.get('output_tokens', 0)
        blocos = resposta.get('content') or []
        mensagens.append({'role': 'assistant', 'content': blocos})
        usos = [b for b in blocos if b.get('type') == 'tool_use']
        if not usos:
            if avisos:
                break
            avisos += 1
            mensagens.append({'role': 'user', 'content': 'Termine chamando registrar.'})
            continue
        resultados = []
        for uso_ferramenta in usos:
            if uso_ferramenta['name'] == 'registrar':
                final = uso_ferramenta.get('input') or {}
                break
            saida = ferramentas.executar(uso_ferramenta['name'], uso_ferramenta.get('input'))
            resultados.append({'type': 'tool_result', 'tool_use_id': uso_ferramenta['id'], 'content': saida})
        if final is not None:
            break
        mensagens.append({'role': 'user', 'content': resultados})
    custo['ferramentas'] = ferramentas.chamadas
    if final is None:
        return {'classe': 'inconclusivo', 'nota': 'O agente não registrou resultado.', 'custo': custo,
                'rejeicao_portao': 'sem_registro'}
    try:
        limpo = conferir_resultado(ctx, final, modo_primeira)
    except (ValueError, TypeError, AttributeError) as exc:
        return {'classe': 'inconclusivo', 'nota': f'Resultado descartado pelo portão: {exc}', 'custo': custo,
                'rejeicao_portao': str(exc), 'bruto': final}
    return {**limpo, 'custo': custo}


def agente_para_suite(versao=VERSAO_PROMPT, chamar=None):
    chamar_real = chamar

    def rodar(ctx):
        nonlocal chamar_real
        chamar_real = chamar_real or cliente_http()
        return agente(ctx, chamar_real, versao)
    rodar.propoe = True
    rodar.versao = versao
    return rodar
