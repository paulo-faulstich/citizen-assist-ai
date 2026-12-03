"""Verificação do dia: captura, agente onde o texto mudou, itens na fila. Nunca aprova.

Por entrada:
- texto igual à cópia aprovada e entrada sem mudança: item `sem_mudanca` montado pelo código, sem modelo;
- entrada sem evidência (ou editada à mão desde a última aprovação): agente no modo de primeira
  verificação, que liga cada frase a um trecho;
- o resto: agente no modo normal, contra a cópia aprovada.
O item vai para a fila no mesmo formato do `rechecar` manual e passa pelo mesmo portão.
"""
from dataclasses import asdict
from datetime import date
import json
import re

from assistente import carregar_base
from avaliar_fontes import Contexto
from evidencias import carregar_evidencias, situacao
import fila
from fontes import url_oficial

VERSAO_NORMAL = 'fontes-v2'
VERSAO_PRIMEIRA = 'primeira-v1'


def _frase(texto):
    texto = ' '.join((texto or '').split())
    return texto if re.search(r'[.!?]$', texto) else texto + '.'


def contexto_real(repo, registro, evidencia, captura, pagina, em_dia):
    """Contexto do agente sobre a página de hoje. Sem transporte falso: abrir() vai à rede."""
    if em_dia:
        aprovada = fila.copia_aprovada(repo, registro['id']) or {}
        texto = aprovada.get('texto', '')
        ev = evidencia
    else:
        texto = ''
        ev = {'afirmacoes': fila.afirmacoes_vazias(registro)}
    ctx = Contexto(registro['id'], registro, ev, captura, pagina, None, texto_aprovado=texto)
    if pagina is not None:
        ctx.abertas[captura.url_final] = (captura, pagina)
    return ctx


def _gravar_copia(pasta, nome, pagina, hoje):
    copia = asdict(pagina)
    copia['capturada_em'] = hoje.isoformat()
    caminho = pasta/f'{nome}.json'
    caminho.write_text(json.dumps(copia, ensure_ascii=False, indent=2), encoding='utf-8')
    return caminho, copia


def item_sem_mudanca(repo, registro, evidencia, caminho_copia, copia, hoje):
    afirmacoes = [{**{k: a[k] for k in ('id', 'campo', 'texto', 'origem', 'trecho')}, 'situacao': 'sustentada'}
                  for a in evidencia['afirmacoes']]
    return fila.novo_item(registro['id'], registro, copia, fila.relativo_ao_repo(repo, caminho_copia), 'sem_mudanca',
                          afirmacoes, 'codigo', nota='Texto igual à cópia aprovada. O modelo não foi chamado.', hoje=hoje)


def item_do_resultado(repo, ctx, resultado, pasta, versao, hoje):
    """Converte o resultado do agente num item de fila. O portão da fila decide se dá para aprovar."""
    registro = ctx.registro
    classe = resultado['classe']
    proposta = resultado.get('proposta') or {}
    ref_nova = proposta.get('referencia')
    if ref_nova and ref_nova in ctx.abertas:
        captura, pagina = ctx.abertas[ref_nova]
    else:
        captura, pagina = ctx.captura, ctx.pagina
    if pagina is not None:
        caminho, copia = _gravar_copia(pasta, f"{registro['id']}-{versao}", pagina, hoje)
        rel = fila.relativo_ao_repo(repo, caminho)
    else:
        rel, copia = '', {'url': captura.url_final, 'capturada_em': hoje.isoformat(), 'texto_sha256': ''}

    por_id = {a['id']: a for a in resultado.get('afirmacoes') or []}
    afirmacoes, texto_novo = [], {}
    for campo in ('orientacao', 'aviso'):
        itens = proposta.get(campo) if classe in fila.COM_PROPOSTA else None
        if itens:
            frases = [_frase(i.get('texto')) for i in itens]
            texto_novo[campo] = ' '.join(frases)
            for frase, i in zip(frases, itens):
                trecho = i.get('trecho') or None
                afirmacoes.append({'campo': campo, 'texto': frase, 'origem': 'pagina' if trecho else 'projeto',
                                   'trecho': trecho, 'situacao': 'sustentada'})
            continue
        for antiga in ctx.evidencia['afirmacoes']:
            if antiga['campo'] != campo:
                continue
            r = por_id.get(antiga['id'], {})
            origem = r.get('origem') or antiga.get('origem')
            trecho = None if origem == 'projeto' else (r.get('trecho') or antiga.get('trecho'))
            afirmacoes.append({'campo': campo, 'texto': antiga['texto'], 'origem': origem, 'trecho': trecho,
                               'situacao': r.get('situacao', 'sustentada')})
    for n, a in enumerate(afirmacoes, 1):
        a['id'] = f"{registro['id']}-{n}"

    proposta_fila = None
    if classe in fila.COM_PROPOSTA and (texto_novo or ref_nova):
        en = proposta.get('en') or {}
        proposta_fila = {**{c: texto_novo[c] for c in texto_novo}}
        if ref_nova:
            proposta_fila['referencia'] = ref_nova
        if texto_novo:
            proposta_fila['en'] = {c: en.get(c) for c in texto_novo}
    nota = resultado.get('nota', '')
    if resultado.get('rejeicao_portao'):
        nota = f"{nota} (Portão do agente: {resultado['rejeicao_portao']})".strip()
    item = fila.novo_item(registro['id'], registro, copia, rel, classe, afirmacoes, f'agente:{versao}',
                          nota=nota, proposta=proposta_fila, hoje=hoje)
    item['agente'] = {'versao': versao, 'custo': resultado.get('custo'),
                      'afirmacoes_marcadas': [a for a in resultado.get('afirmacoes') or [] if a.get('situacao') != 'sustentada']}
    if resultado.get('bruto'):
        item['agente']['descartado'] = resultado['bruto']
    return item


def verificar(repo, ids=None, chamar=None, transporte=None, hoje=None, saida=print, pausa=None,
              versao_normal=VERSAO_NORMAL, versao_primeira=VERSAO_PRIMEIRA):
    """Captura, decide e grava itens. Devolve [(id, classe, caminho do item, estado no portão)]."""
    from agente_fontes import agente as rodar_agente, cliente_http
    from manutencao import PAUSA, capturar
    hoje = hoje or date.today()
    base = carregar_base(repo.base)
    evidencias = carregar_evidencias(repo.evidencias, base)
    estados = situacao(evidencias, base)
    pasta = repo.execucoes/hoje.isoformat()
    capturas = {}
    capturar(base, evidencias, pasta, ids, transporte, PAUSA if pausa is None else pausa, hoje, capturas)
    linhas = []
    for registro in base.registros:
        ident = registro['id']
        if ids and ident not in ids:
            continue
        captura, pagina, caminho_copia = capturas[registro['referencia']]
        em_dia = estados[ident] == 'em_dia'
        ev = evidencias.get(ident)
        if (em_dia and pagina is not None and captura.url_final == registro['referencia']
                and pagina.texto_sha256 == ev['pagina']['texto_sha256']):
            copia = json.loads(caminho_copia.read_text(encoding='utf-8'))
            item = item_sem_mudanca(repo, registro, ev, caminho_copia, copia, hoje)
        else:
            versao = versao_normal if em_dia else versao_primeira
            ctx = contexto_real(repo, registro, ev, captura, pagina, em_dia)
            ctx.transporte = transporte
            chamar = chamar or cliente_http()
            resultado = rodar_agente(ctx, chamar, versao)
            item = item_do_resultado(repo, ctx, resultado, pasta, versao, hoje)
        caminho = fila.gravar_item(repo, item)
        estado = fila.estado_item(repo, caminho, hoje)
        linhas.append((ident, item['classe'], caminho, estado))
        saida(f"{ident:4} {item['classe']:21} {item['origem']:20} {estado}")
    return linhas
