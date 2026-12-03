"""Evidências da base: qual trecho da página oficial sustenta cada frase de cada entrada.

Fica em data/evidencias.json, separado de data/base.json. Só o passo de aprovação
escreve neste arquivo. Sem rede e sem modelo.
"""
from datetime import date
import hashlib
import json
from pathlib import Path
import re

from fontes import TRECHO_MINIMO, contem_trecho, url_oficial

VERSAO = 1
CAMPOS_AFIRMACAO = ('orientacao', 'aviso')
CAMPOS_ENTRADA = ('orientacao', 'aviso', 'fonte', 'referencia')
HEX64 = re.compile(r'[0-9a-f]{64}')


class ErroEvidencias(ValueError):
    """Arquivo de evidências inválido; a manutenção não continua com ele."""


def sha_entrada(registro):
    """Muda quando muda algo que o cidadão lê ou o link que ele segue."""
    corpo = json.dumps([registro[c] for c in CAMPOS_ENTRADA], ensure_ascii=False)
    return hashlib.sha256(corpo.encode('utf-8')).hexdigest()


def frases(texto):
    """Divide o campo em frases. Cada frase vira uma afirmação a sustentar."""
    return [f for f in re.split(r'(?<=[.!?])\s+', texto.strip()) if f]


def afirmacoes_da_entrada(registro):
    """Esqueleto das afirmações de uma entrada, ainda sem origem e sem trecho."""
    lista = []
    for campo in CAMPOS_AFIRMACAO:
        for frase in frases(registro[campo]):
            lista.append({'id': f"{registro['id']}-{len(lista) + 1}", 'campo': campo,
                          'texto': frase, 'origem': None, 'trecho': None})
    return lista


def _junto(texto):
    return ' '.join(texto.split())


def _data(valor, nome):
    try:
        dia = date.fromisoformat(valor)
    except (TypeError, ValueError) as exc:
        raise ErroEvidencias(f'{nome} deve ser uma data ISO.') from exc
    if dia > date.today():
        raise ErroEvidencias(f'{nome} não pode estar no futuro.')
    return dia


def validar(dados, base):
    """Confere a estrutura inteira. Devolve o dicionário de entradas."""
    if not isinstance(dados, dict) or dados.get('versao') != VERSAO or not isinstance(dados.get('entradas'), dict):
        raise ErroEvidencias('Evidências devem ter versao 1 e um objeto de entradas.')
    for ident, ev in dados['entradas'].items():
        if ident not in base.por_id:
            raise ErroEvidencias(f'{ident}: entrada não existe na base.')
        if not isinstance(ev, dict):
            raise ErroEvidencias(f'{ident}: evidência inválida.')
        pagina = ev.get('pagina')
        if not isinstance(pagina, dict) or not isinstance(pagina.get('url'), str) or not url_oficial(pagina['url']):
            raise ErroEvidencias(f'{ident}: página deve ter endereço HTTPS em domínio GOV.BR.')
        for chave in ['entrada_sha256']:
            if not isinstance(ev.get(chave), str) or not HEX64.fullmatch(ev[chave]):
                raise ErroEvidencias(f'{ident}: {chave} inválido.')
        if not isinstance(pagina.get('texto_sha256'), str) or not HEX64.fullmatch(pagina['texto_sha256']):
            raise ErroEvidencias(f'{ident}: texto_sha256 inválido.')
        capturada = _data(pagina.get('capturada_em'), f'{ident}: capturada_em')
        aprovada = _data(ev.get('aprovado_em'), f'{ident}: aprovado_em')
        if aprovada < capturada:
            raise ErroEvidencias(f'{ident}: aprovação anterior à captura da página.')
        if not isinstance(ev.get('aprovado_por'), str) or not ev['aprovado_por'].strip():
            raise ErroEvidencias(f'{ident}: falta quem aprovou.')
        lista = ev.get('afirmacoes')
        if not isinstance(lista, list) or not lista:
            raise ErroEvidencias(f'{ident}: sem afirmações.')
        vistos = set()
        for a in lista:
            if not isinstance(a, dict) or not isinstance(a.get('id'), str) or not isinstance(a.get('texto'), str) or not a['texto'].strip():
                raise ErroEvidencias(f'{ident}: afirmação sem id ou texto.')
            if not re.fullmatch(re.escape(ident) + r'-[0-9]+', a['id']) or a['id'] in vistos:
                raise ErroEvidencias(f"{ident}: id de afirmação inválido ou duplicado ({a['id']}).")
            vistos.add(a['id'])
            if a.get('campo') not in CAMPOS_AFIRMACAO:
                raise ErroEvidencias(f"{a['id']}: campo deve ser orientacao ou aviso.")
            if a.get('origem') == 'pagina':
                if not isinstance(a.get('trecho'), str) or len(_junto(a['trecho'])) < TRECHO_MINIMO:
                    raise ErroEvidencias(f"{a['id']}: afirmação tirada da página precisa de um trecho de pelo menos {TRECHO_MINIMO} caracteres.")
            elif a.get('origem') == 'projeto':
                if a.get('trecho') is not None:
                    raise ErroEvidencias(f"{a['id']}: aviso do próprio projeto não leva trecho.")
            else:
                raise ErroEvidencias(f"{a['id']}: origem deve ser pagina ou projeto.")
        # Enquanto a entrada for a mesma, nenhuma frase dela pode ficar sem afirmação.
        registro = base.por_id[ident]
        if ev['entrada_sha256'] == sha_entrada(registro):
            for campo in CAMPOS_AFIRMACAO:
                juntas = _junto(' '.join(a['texto'] for a in lista if a['campo'] == campo))
                if juntas != _junto(registro[campo]):
                    raise ErroEvidencias(f'{ident}: as afirmações não cobrem o campo {campo} da entrada, frase por frase.')
            if pagina['url'] != registro['referencia']:
                raise ErroEvidencias(f'{ident}: a página das evidências não é a referência da entrada.')
    return dados['entradas']


def carregar_evidencias(caminho, base):
    """Arquivo ausente é o estado inicial: nenhuma entrada tem evidência ainda."""
    caminho = Path(caminho)
    if not caminho.exists():
        return {}
    try:
        dados = json.loads(caminho.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ErroEvidencias('Não foi possível ler o arquivo de evidências.') from exc
    return validar(dados, base)


def situacao(evidencias, base):
    """Por entrada: 'sem_evidencia', 'entrada_mudou' ou 'em_dia'."""
    estado = {}
    for registro in base.registros:
        ev = evidencias.get(registro['id'])
        if ev is None:
            estado[registro['id']] = 'sem_evidencia'
        elif ev['entrada_sha256'] != sha_entrada(registro):
            estado[registro['id']] = 'entrada_mudou'
        else:
            estado[registro['id']] = 'em_dia'
    return estado


def trechos_ausentes(evidencia, texto_da_pagina):
    """Afirmações cujo trecho aprovado não está mais na página, palavra por palavra."""
    return [a['id'] for a in evidencia['afirmacoes']
            if a['origem'] == 'pagina' and not contem_trecho(texto_da_pagina, a['trecho'])]
