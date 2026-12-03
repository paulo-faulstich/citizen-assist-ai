"""Fila de aprovação: itens propostos, portão e aplicação na base.

Um item vem de uma pessoa (comando rechecar) ou, depois, do agente. Os dois passam
pelo mesmo portão. Só aprovar() escreve em data/base.json, web/en.json e
data/evidencias.json, e só depois que o portão passou com a cópia da página do item.
Sem rede e sem modelo.
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from assistente import ErroBase, carregar_base, consultar, contem_dado_pessoal
from evidencias import (CAMPOS_AFIRMACAO, VERSAO as VERSAO_EVIDENCIAS, carregar_evidencias,
                        frases, sha_entrada, validar)
from fontes import TRECHO_MINIMO, contem_trecho, sha_pagina, url_oficial

VERSAO = 1
VALIDADE = timedelta(days=7)
CLASSES = {'primeira_verificacao', 'sem_mudanca', 'cosmetica', 'fora_da_entrada',
           'entrada_afetada', 'pagina_movida', 'inconclusivo'}
CONFIRMACAO = {'primeira_verificacao', 'sem_mudanca', 'cosmetica', 'fora_da_entrada'}
COM_PROPOSTA = {'entrada_afetada', 'pagina_movida'}
CAMPOS_PROPOSTA = {'orientacao', 'aviso', 'referencia', 'fonte', 'en'}
SITUACOES = {'sustentada', 'contradita', 'sem_suporte'}
URL_NO_TEXTO = re.compile(r'https?://|www\.', re.I)


class Recusa(ValueError):
    """O portão recusou o item. A mensagem diz por quê; nada foi escrito."""


@dataclass
class Repositorio:
    raiz: Path

    def __post_init__(self):
        self.raiz = Path(self.raiz)

    base = property(lambda s: s.raiz/'data/base.json')
    en = property(lambda s: s.raiz/'web/en.json')
    evidencias = property(lambda s: s.raiz/'data/evidencias.json')
    perguntas = property(lambda s: s.raiz/'data/perguntas_teste.json')
    manutencao = property(lambda s: s.raiz/'data/manutencao')
    fila = property(lambda s: s.manutencao/'fila')
    decididos = property(lambda s: s.manutencao/'decididos')
    historico = property(lambda s: s.manutencao/'historico.jsonl')
    execucoes = property(lambda s: s.manutencao/'execucoes')
    aprovadas = property(lambda s: s.manutencao/'aprovadas')


def relativo_ao_repo(repo, caminho):
    try:
        return str(Path(caminho).resolve().relative_to(repo.raiz.resolve()))
    except ValueError:
        return str(caminho)


def copia_aprovada(repo, ident):
    """Texto da página da última aprovação da entrada, ou None."""
    caminho = repo.aprovadas/f'{ident}.json'
    return ler_json(caminho) if caminho.exists() else None


def ler_json(caminho):
    return json.loads(Path(caminho).read_text(encoding='utf-8'))


def texto_json(valor):
    """Mesmo formato dos arquivos do repositório: indentação 2 e quebra final."""
    return json.dumps(valor, ensure_ascii=False, indent=2) + '\n'


def sha_arquivo(caminho):
    return hashlib.sha256(Path(caminho).read_bytes()).hexdigest()


# --- montar um item ------------------------------------------------------------

def novo_item(entrada, registro, pagina, copia, classe, afirmacoes, origem, nota='',
              proposta=None, hoje=None):
    """Item de fila. `pagina` é o dicionário gravado por capturar (texto, links, sha...)."""
    hoje = hoje or date.today()
    return {
        'versao': VERSAO,
        'id_item': f'{entrada}-{hoje.isoformat()}-{origem.split(":")[0]}',
        'entrada': entrada,
        'origem': origem,
        'criado_em': hoje.isoformat(),
        'expira_em': (hoje + VALIDADE).isoformat(),
        'entrada_sha256': sha_entrada(registro),
        'pagina': {'url': pagina['url'], 'copia': str(copia), 'capturada_em': pagina['capturada_em'],
                   'texto_sha256': pagina['texto_sha256']},
        'classe': classe,
        'nota': nota,
        'afirmacoes': afirmacoes,
        'proposta': proposta,
    }


def gravar_item(repo, item):
    """Nunca sobrescreve: um id já usado, na fila ou decidido, ganha sufixo."""
    repo.fila.mkdir(parents=True, exist_ok=True)
    raiz, n = item['id_item'], 1
    while (repo.fila/f"{item['id_item']}.json").exists() or (repo.decididos/f"{item['id_item']}.json").exists():
        n += 1
        item['id_item'] = f'{raiz}-{n}'
    caminho = repo.fila/f"{item['id_item']}.json"
    caminho.write_text(texto_json(item), encoding='utf-8')
    return caminho


def itens(repo):
    return sorted(repo.fila.glob('*.json')) if repo.fila.exists() else []


# --- portão --------------------------------------------------------------------

def _copia(repo, item):
    caminho = Path(item['pagina']['copia'])
    caminho = caminho if caminho.is_absolute() else repo.raiz/caminho
    try:
        pagina = ler_json(caminho)
    except (OSError, ValueError) as exc:
        raise Recusa('A cópia da página do item não foi encontrada ou não é legível.') from exc
    if sha_pagina(pagina.get('texto', ''), [tuple(l) for l in pagina.get('links', [])]) != item['pagina']['texto_sha256']:
        raise Recusa('A cópia da página não é a mesma que gerou o item.')
    if pagina.get('url') != item['pagina']['url']:
        raise Recusa('O endereço da cópia não é o do item.')
    return pagina


def entrada_resultante(registro, item):
    """Como a entrada fica se o item for aprovado. Não escreve nada."""
    nova = dict(registro)
    proposta = item.get('proposta') or {}
    for campo in ['orientacao', 'aviso', 'referencia', 'fonte']:
        if proposta.get(campo) is not None:
            nova[campo] = proposta[campo]
    nova['verificado_em'] = item['pagina']['capturada_em']
    return nova


def conferir(repo, item, hoje=None):
    """Roda o portão inteiro. Devolve (base, registro novo, página). Levanta Recusa."""
    hoje = hoje or date.today()
    if not isinstance(item, dict) or item.get('versao') != VERSAO:
        raise Recusa('Item com formato desconhecido.')
    base = carregar_base(repo.base)
    ident = item.get('entrada')
    if ident not in base.por_id:
        raise Recusa('A entrada do item não existe na base.')
    registro = base.por_id[ident]
    classe = item.get('classe')
    if classe not in CLASSES:
        raise Recusa('Classe desconhecida.')
    if classe == 'inconclusivo':
        raise Recusa('Item inconclusivo não se aprova; só se descarta, e a data não muda.')
    if item.get('entrada_sha256') != sha_entrada(registro):
        raise Recusa('A entrada mudou depois que o item foi criado. Rode a checagem de novo.')
    try:
        criado = date.fromisoformat(item['criado_em'])
        capturada = date.fromisoformat(item['pagina']['capturada_em'])
        expira = date.fromisoformat(item['expira_em'])
    except (KeyError, TypeError, ValueError) as exc:
        raise Recusa('Datas do item inválidas.') from exc
    if expira > criado + VALIDADE or expira < hoje:
        raise Recusa('Item expirado. Rode a checagem de novo.')
    if capturada > hoje or capturada > criado:
        raise Recusa('Data de captura no futuro ou depois da criação do item.')
    if capturada < date.fromisoformat(registro['verificado_em']):
        raise Recusa('A cópia é mais antiga que a última checagem da entrada.')
    evidencias = carregar_evidencias(repo.evidencias, base)
    em_dia = ident in evidencias and evidencias[ident]['entrada_sha256'] == sha_entrada(registro)
    if classe == 'primeira_verificacao' and em_dia:
        raise Recusa('A entrada já tem evidências; primeira_verificacao não se aplica.')
    if classe in CONFIRMACAO - {'primeira_verificacao'} and ident not in evidencias:
        # Estas classes comparam com uma cópia aprovada, que ainda não existe.
        raise Recusa('A entrada ainda não tem evidências; o primeiro item precisa ser primeira_verificacao.')
    pagina = _copia(repo, item)
    if not url_oficial(item['pagina']['url']):
        raise Recusa('A página do item não é HTTPS em domínio GOV.BR.')
    if not pagina.get('texto', '').strip():
        raise Recusa('A cópia da página não tem texto.')

    proposta = item.get('proposta')
    if classe in COM_PROPOSTA:
        if not isinstance(proposta, dict) or not proposta:
            raise Recusa(f'{classe} precisa de proposta.')
    elif proposta:
        raise Recusa(f'{classe} não pode trazer proposta de mudança.')
    proposta = proposta or {}
    if set(proposta) - CAMPOS_PROPOSTA:
        raise Recusa('Proposta mexe em campo que este caminho não altera: '
                     + ', '.join(sorted(set(proposta) - CAMPOS_PROPOSTA)) + '.')
    nova = entrada_resultante(registro, item)
    if classe == 'entrada_afetada' and not any(proposta.get(c) for c in ('orientacao', 'aviso')):
        raise Recusa('entrada_afetada precisa propor orientação ou aviso.')
    if classe == 'pagina_movida':
        if not proposta.get('referencia') and not any(proposta.get(c) for c in ('orientacao', 'aviso')):
            raise Recusa('pagina_movida sem nova referência nem texto não tem o que aprovar.')
    if nova['referencia'] != item['pagina']['url']:
        raise Recusa('As evidências seriam de uma página que não é a referência da entrada.')
    for campo in ['orientacao', 'aviso', 'fonte']:
        texto = nova[campo]
        if not isinstance(texto, str) or not texto.strip():
            raise Recusa(f'{campo} proposto vazio.')
        if contem_dado_pessoal(texto) or URL_NO_TEXTO.search(texto):
            raise Recusa(f'{campo} proposto contém dado pessoal ou endereço no texto.')
    if any(proposta.get(c) for c in ('orientacao', 'aviso')):
        en = proposta.get('en')
        if not isinstance(en, dict):
            raise Recusa('Mudança de texto precisa vir com o inglês de web/en.json.')
        for campo in ('orientacao', 'aviso'):
            if proposta.get(campo) and not (isinstance(en.get(campo), str) and en[campo].strip()):
                raise Recusa(f'Falta o inglês de {campo}.')
    elif proposta.get('en'):
        raise Recusa('Inglês proposto sem mudança no texto em português.')

    afirmacoes = item.get('afirmacoes')
    if not isinstance(afirmacoes, list) or not afirmacoes:
        raise Recusa('Item sem afirmações.')
    for a in afirmacoes:
        if a.get('situacao', 'sustentada') not in SITUACOES:
            raise Recusa(f"{a.get('id')}: situação desconhecida.")
        if a.get('origem') == 'pagina':
            if a.get('situacao', 'sustentada') != 'sustentada':
                raise Recusa(f"{a['id']}: afirmação que fica na entrada precisa estar sustentada.")
            if not contem_trecho(pagina['texto'], a.get('trecho') or ''):
                raise Recusa(f"{a['id']}: o trecho não está na cópia da página, palavra por palavra "
                             f"(mínimo de {TRECHO_MINIMO} caracteres).")
    # Formato e cobertura frase por frase, com as mesmas regras do arquivo de evidências.
    ev = evidencia_do_item(item, nova, 'conferencia', hoje)
    try:
        validar({'versao': VERSAO_EVIDENCIAS, 'entradas': {ident: ev}}, _base_com(base, nova))
    except ValueError as exc:
        raise Recusa(f'Afirmações inválidas: {exc}') from exc

    # A base resultante carrega e continua respondendo aos 45 casos.
    dados = ler_json(repo.base)
    dados['registros'] = [nova if r['id'] == ident else r for r in dados['registros']]
    with tempfile.TemporaryDirectory() as pasta:
        copia = Path(pasta)/'base.json'
        copia.write_text(texto_json(dados), encoding='utf-8')
        try:
            base_nova = carregar_base(copia)
        except ErroBase as exc:
            raise Recusa(f'A base com a mudança não carrega: {exc}') from exc
    for caso in ler_json(repo.perguntas):
        r = consultar(base_nova, caso['pergunta'])
        obtido = r.registros[0]['id'] if r.status == 'respondida' else None
        if (r.status, obtido) != (caso['status_esperado'], caso['id_esperado']):
            raise Recusa(f"A base com a mudança erra o caso {caso['id']}.")
    return base, nova, pagina


def _base_com(base, nova):
    """Base em memória com a entrada nova, só para validar evidências."""
    por_id = dict(base.por_id)
    por_id[nova['id']] = nova
    return type(base)(base.temas, [por_id[r['id']] for r in base.registros], por_id, base.indice)


def evidencia_do_item(item, nova, por, hoje):
    return {
        'entrada_sha256': sha_entrada(nova),
        'pagina': {'url': item['pagina']['url'], 'capturada_em': item['pagina']['capturada_em'],
                   'texto_sha256': item['pagina']['texto_sha256']},
        'afirmacoes': [{k: a.get(k) for k in ('id', 'campo', 'texto', 'origem', 'trecho')}
                       for a in item['afirmacoes']],
        'aprovado_por': por,
        'aprovado_em': hoje.isoformat(),
    }


# --- decidir ----------------------------------------------------------------------

def _gravar_juntos(arquivos):
    """Grava tudo em temporários e só então troca. Uma falha antes da troca não muda nada."""
    temporarios = []
    try:
        for destino, conteudo in arquivos:
            destino.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=destino.parent, prefix='.' + destino.name, suffix='.tmp')
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                f.write(conteudo)
            temporarios.append((tmp, destino))
        for tmp, destino in temporarios:
            os.replace(tmp, destino)
    finally:
        for tmp, _ in temporarios:
            if os.path.exists(tmp):
                os.unlink(tmp)


def _registrar(repo, linha):
    repo.historico.parent.mkdir(parents=True, exist_ok=True)
    with repo.historico.open('a', encoding='utf-8') as f:
        f.write(json.dumps(linha, ensure_ascii=False) + '\n')


def _arquivar(repo, caminho_item):
    repo.decididos.mkdir(parents=True, exist_ok=True)
    os.replace(caminho_item, repo.decididos/Path(caminho_item).name)


def _quem(por):
    if not isinstance(por, str) or not por.strip():
        raise Recusa('Aprovar ou rejeitar exige o nome de quem decide.')
    return por.strip()


def aprovar(repo, caminho_item, por, hoje=None, agora=None):
    """Portão, depois base + inglês + evidências numa troca só, depois histórico."""
    por = _quem(por)
    hoje = hoje or date.today()
    item = ler_json(caminho_item)
    sha_item = sha_arquivo(caminho_item)
    base, nova, pagina = conferir(repo, item, hoje)
    ident = item['entrada']
    antes = base.por_id[ident]

    dados = ler_json(repo.base)
    dados['registros'] = [nova if r['id'] == ident else r for r in dados['registros']]
    arquivos = [(repo.base, texto_json(dados))]
    proposta = item.get('proposta') or {}
    if proposta.get('en'):
        en = ler_json(repo.en)
        for campo in ('orientacao', 'aviso'):
            if proposta.get(campo):
                en['registros'][ident][campo] = proposta['en'][campo]
        arquivos.append((repo.en, texto_json(en)))
    evid = ler_json(repo.evidencias) if repo.evidencias.exists() else {'versao': VERSAO_EVIDENCIAS, 'entradas': {}}
    evid['entradas'][ident] = evidencia_do_item(item, nova, por, hoje)
    evid['entradas'] = dict(sorted(evid['entradas'].items(), key=lambda kv: [r['id'] for r in base.registros].index(kv[0])))
    arquivos.append((repo.evidencias, texto_json(evid)))
    # O texto aprovado é o que a próxima checagem compara. Sem ele, não há diferença a mostrar.
    copia = {k: pagina.get(k) for k in ('url', 'capturada_em', 'titulo', 'texto', 'links', 'texto_sha256', 'extrator')}
    arquivos.append((repo.aprovadas/f'{ident}.json', texto_json(copia)))
    _gravar_juntos(arquivos)

    alterados = [c for c in ('orientacao', 'aviso', 'referencia', 'fonte', 'verificado_em') if antes[c] != nova[c]]
    _registrar(repo, {
        'quando': (agora or datetime.now(timezone.utc)).isoformat(timespec='seconds'),
        'decisao': 'aprovado', 'por': por, 'item': item['id_item'], 'item_sha256': sha_item,
        'entrada': ident, 'classe': item['classe'], 'origem': item['origem'],
        'pagina': item['pagina']['url'], 'texto_sha256': item['pagina']['texto_sha256'],
        'entrada_sha256_antes': sha_entrada(antes), 'entrada_sha256_depois': sha_entrada(nova),
        'campos_alterados': alterados,
    })
    _arquivar(repo, caminho_item)
    return nova, alterados


def rejeitar(repo, caminho_item, por, motivo, agora=None):
    """Nada muda na base. Fica o motivo no histórico."""
    por = _quem(por)
    if not isinstance(motivo, str) or not motivo.strip():
        raise Recusa('Rejeitar exige um motivo.')
    item = ler_json(caminho_item)
    _registrar(repo, {
        'quando': (agora or datetime.now(timezone.utc)).isoformat(timespec='seconds'),
        'decisao': 'rejeitado', 'por': por, 'motivo': motivo.strip(), 'item': item.get('id_item'),
        'item_sha256': sha_arquivo(caminho_item), 'entrada': item.get('entrada'),
        'classe': item.get('classe'), 'origem': item.get('origem'),
    })
    _arquivar(repo, caminho_item)


def estado_item(repo, caminho, hoje=None):
    """Para a listagem: 'pronto' ou a razão da recusa, sem escrever nada."""
    try:
        conferir(repo, ler_json(caminho), hoje)
        return 'pronto'
    except Recusa as exc:
        return str(exc)
    except (ValueError, KeyError, TypeError) as exc:
        return f'item ilegível: {exc}'


def afirmacoes_vazias(registro):
    """Esqueleto para o rechecar manual: uma afirmação por frase, sem origem e sem trecho."""
    lista = []
    for campo in CAMPOS_AFIRMACAO:
        for frase in frases(registro[campo]):
            lista.append({'id': f"{registro['id']}-{len(lista) + 1}", 'campo': campo, 'texto': frase,
                          'origem': None, 'trecho': None, 'situacao': 'sustentada'})
    return lista
