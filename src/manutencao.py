"""Manutenção das fontes oficiais. Execute: python3 src/manutencao.py --help

Entrada separada de sistema.py de propósito: o que atende o cidadão não acessa a
rede. Nenhum comando aqui chama modelo.

  capturar   abre as páginas oficiais e grava cópias da execução (não altera a base)
  verificar  captura e põe na fila um item por entrada; o agente só roda onde o texto mudou
  ler        mostra o texto de uma cópia, inteiro ou só as linhas com um termo
  rechecar   uma pessoa confere uma entrada contra a cópia e cria um item na fila
  fila       lista os itens e diz se cada um passa no portão
  revisar    mostra um item; aprovar escreve base, inglês, evidências e histórico
  tela       abre a tela de revisão da fila no navegador (porta 8766, só local)
"""
import argparse
from dataclasses import asdict
from datetime import date
import json
from pathlib import Path
import sys
import time

from assistente import ErroBase, carregar_base
from evidencias import ErroEvidencias, carregar_evidencias, situacao, trechos_ausentes
import fila as fila_mod
from fila import Recusa, Repositorio
from fontes import buscar, contem_trecho, extrair

RAIZ = Path(__file__).resolve().parents[1]
PAUSA = 1.0   # segundos entre páginas; são 14 endereços, sem pressa


def capturar(base, evidencias, saida, ids=None, transporte=None, pausa=PAUSA, hoje=None, capturas=None):
    """Abre a referência de cada entrada e compara com a cópia aprovada, se houver."""
    hoje = hoje or date.today()
    saida = Path(saida)
    saida.mkdir(parents=True, exist_ok=True)
    estado = situacao(evidencias, base)
    por_url, linhas = {}, []
    for registro in base.registros:
        ident = registro['id']
        if ids and ident not in ids:
            continue
        url = registro['referencia']
        if url not in por_url:
            if por_url and pausa:
                time.sleep(pausa)
            captura = buscar(url, transporte=transporte)
            pagina = extrair(captura.html, captura.url_final) if captura.status == 200 and not captura.erro else None
            por_url[url] = (captura, pagina, ident)
            if capturas is not None:
                capturas[url] = (captura, pagina, saida/f'{ident}.json' if pagina else None)
            if captura.html:
                (saida / f'{ident}.html').write_text(captura.html, encoding='utf-8')
            if pagina:
                copia = asdict(pagina)
                copia['capturada_em'] = hoje.isoformat()
                (saida / f'{ident}.json').write_text(
                    json.dumps(copia, ensure_ascii=False, indent=2), encoding='utf-8')
        captura, pagina, arquivo = por_url[url]
        linha = dict(id=ident, url=url, status=captura.status, saltos=captura.saltos,
                     url_final=captura.url_final, erro=captura.erro,
                     destino_recusado=captura.destino_recusado, arquivo=arquivo,
                     evidencia=estado[ident], comparacao='sem_copia', trechos_ausentes=[])
        if pagina:
            linha.update(titulo=pagina.titulo, caracteres=len(pagina.texto), links=len(pagina.links),
                         modificada_em=pagina.modificada_em, raiz=pagina.raiz,
                         texto_sha256=pagina.texto_sha256, ocultos=pagina.ocultos)
            ev = evidencias.get(ident)
            if ev:
                igual = (ev['pagina']['texto_sha256'] == pagina.texto_sha256
                         and captura.url_final == ev['pagina']['url'])
                linha['comparacao'] = 'igual' if igual else 'diferente'
                linha['trechos_ausentes'] = trechos_ausentes(ev, pagina.texto)
        else:
            linha['comparacao'] = 'sem_pagina'
        linhas.append(linha)
    resumo = dict(capturado_em=hoje.isoformat(), entradas=linhas)
    (saida / 'resumo.json').write_text(json.dumps(resumo, ensure_ascii=False, indent=2), encoding='utf-8')
    return resumo


def imprimir(resumo, arquivo=sys.stdout):
    print(f"{'id':4} {'http':4} {'saltos':6} {'texto':>6} {'links':>5} {'modificada':10} {'comparação':11} observação", file=arquivo)
    for l in resumo['entradas']:
        obs = l['erro'] or ''
        if l['url_final'] != l['url']:
            obs = (obs + ' -> ' + l['url_final']).strip()
        if l.get('raiz') not in {None, 'content'}:
            obs = (obs + f" conteúdo lido de <{l['raiz']}>").strip()
        if l['trechos_ausentes']:
            obs = (obs + ' trechos ausentes: ' + ', '.join(l['trechos_ausentes'])).strip()
        print(f"{l['id']:4} {l['status']:<4} {len(l['saltos']):<6} {l.get('caracteres', ''):>6} "
              f"{l.get('links', ''):>5} {l.get('modificada_em') or '-':10} {l['comparacao']:11} {obs}", file=arquivo)


# --- cópias de uma execução --------------------------------------------------------

def execucoes(repo):
    if not repo.execucoes.exists():
        return []
    return sorted((p for p in repo.execucoes.iterdir() if (p/'resumo.json').exists()), reverse=True)


def copia_da_entrada(repo, ident, pasta=None):
    """(caminho da cópia, página, linha do resumo) da execução indicada ou da mais recente."""
    for p in ([Path(pasta)] if pasta else execucoes(repo)):
        resumo = fila_mod.ler_json(p/'resumo.json')
        for linha in resumo['entradas']:
            if linha['id'] == ident and linha['comparacao'] != 'sem_pagina':
                caminho = p/f"{linha['arquivo']}.json"
                pagina = fila_mod.ler_json(caminho)
                pagina.setdefault('capturada_em', resumo['capturado_em'])
                return caminho, pagina, linha
        if pasta:
            break
    return None, None, None


def relativo(repo, caminho):
    try:
        return str(Path(caminho).resolve().relative_to(repo.raiz.resolve()))
    except ValueError:
        return str(caminho)


# --- rechecar ------------------------------------------------------------------------

class Desistiu(Exception):
    pass


def _perguntar(entrada, saida, texto):
    print(texto, end='', file=saida, flush=True)
    resposta = entrada()
    if resposta.strip().lower() == 'q':
        raise Desistiu()
    return resposta.strip()


def _mostrar_linhas(texto, termo, saida, limite=8):
    achadas = [l for l in texto.splitlines() if termo.casefold() in l.casefold()]
    for linha in achadas[:limite]:
        print('    | ' + linha, file=saida)
    if not achadas:
        print('    (nenhuma linha com esse termo)', file=saida)
    elif len(achadas) > limite:
        print(f'    ... mais {len(achadas) - limite} linhas', file=saida)


def rechecar(repo, ident, por_entrada=input, saida=sys.stdout, pasta=None, hoje=None):
    """Uma pessoa liga cada frase da entrada a um trecho da cópia. Cria um item; não aprova."""
    hoje = hoje or date.today()
    base = carregar_base(repo.base)
    registro = base.por_id[ident]
    evidencias = carregar_evidencias(repo.evidencias, base)
    caminho, pagina, linha = copia_da_entrada(repo, ident, pasta)
    if pagina is None:
        print(f'Não há cópia de {ident}. Rode: python3 src/manutencao.py capturar --id {ident}', file=saida)
        return None
    if pagina['url'] != registro['referencia']:
        print(f"A página de {ident} agora responde em outro endereço ({pagina['url']}). "
              'Mudança de endereço não se resolve no rechecar manual.', file=saida)
        return None
    anterior = evidencias.get(ident)
    if anterior and anterior['entrada_sha256'] != fila_mod.sha_entrada(registro):
        anterior = None
    print(f"\n{ident} — {registro['titulo']}\nPágina: {pagina['url']}\n"
          f"Cópia de {pagina['capturada_em']} ({relativo(repo, caminho)})\n", file=saida)
    try:
        nota = ''
        if ident not in evidencias:
            classe = 'primeira_verificacao'
            print('Primeira verificação: cada frase da entrada vai ser ligada a um trecho da página.', file=saida)
        elif anterior and anterior['pagina']['texto_sha256'] == pagina['texto_sha256']:
            classe = 'sem_mudanca'
            print('O texto da página é igual ao da última cópia aprovada.', file=saida)
        else:
            print('O texto da página mudou desde a última cópia aprovada.', file=saida)
            while True:
                r = _perguntar(por_entrada, saida, 'c = só redação ou ordem | f = mudou, mas não o que a entrada diz | '
                                                   'e = a entrada ficou errada | q = sair: ').lower()
                if r == 'e':
                    print('Entrada errada não se corrige pelo rechecar manual. Nenhum item criado.', file=saida)
                    return None
                if r in {'c', 'f'}:
                    classe = 'cosmetica' if r == 'c' else 'fora_da_entrada'
                    break
            if classe == 'fora_da_entrada':
                while not nota:
                    nota = _perguntar(por_entrada, saida, 'O que mudou na página (uma frase): ')
        afirmacoes = fila_mod.afirmacoes_vazias(registro)
        antigos = {a['texto']: a for a in (anterior or {}).get('afirmacoes', [])}
        print('\nPara cada frase: cole o trecho da página que a sustenta, palavra por palavra.\n'
              'p = aviso do próprio projeto (sem trecho) | ? termo = ver linhas da página | '
              'Enter = manter o trecho anterior | q = sair\n', file=saida)
        for a in afirmacoes:
            velho = antigos.get(a['texto'])
            print(f"[{a['id']}] ({a['campo']}) {a['texto']}", file=saida)
            if velho:
                marca = 'aviso do projeto' if velho['origem'] == 'projeto' else velho['trecho']
                print(f'    anterior: {marca}', file=saida)
            while True:
                r = _perguntar(por_entrada, saida, '  trecho: ')
                if r.startswith('?'):
                    _mostrar_linhas(pagina['texto'], r[1:].strip(), saida)
                    continue
                if r.lower() == 'p':
                    a.update(origem='projeto', trecho=None)
                    break
                if not r and velho:
                    if velho['origem'] == 'projeto':
                        a.update(origem='projeto', trecho=None)
                        break
                    r = velho['trecho']
                if r and contem_trecho(pagina['texto'], r):
                    a.update(origem='pagina', trecho=' '.join(r.split()))
                    break
                print('    não está na cópia palavra por palavra (ou tem menos de 20 caracteres).', file=saida)
    except (Desistiu, EOFError):
        print('\nNenhum item criado.', file=saida)
        return None
    item = fila_mod.novo_item(ident, registro, {**pagina, 'url': pagina['url']}, relativo(repo, caminho),
                              classe, afirmacoes, 'pessoa', nota=nota, hoje=hoje)
    destino = fila_mod.gravar_item(repo, item)
    estado = fila_mod.estado_item(repo, destino, hoje)
    print(f"\nItem criado: {item['id_item']} ({classe}). Portão: {estado}", file=saida)
    print(f"Para decidir: python3 {RAIZ/'src/manutencao.py'} revisar {item['id_item']}", file=saida)
    return destino


# --- fila e revisão -------------------------------------------------------------------

def localizar_item(repo, nome):
    for caminho in fila_mod.itens(repo):
        if caminho.stem == nome:
            return caminho
    return None


def mostrar_item(repo, item, saida=sys.stdout):
    base = carregar_base(repo.base)
    registro = base.por_id.get(item['entrada'], {})
    print(f"\n{item['id_item']}  —  {item['entrada']} {registro.get('titulo', '')}", file=saida)
    print(f"Classe: {item['classe']}   Origem: {item['origem']}   Criado: {item['criado_em']}   Expira: {item['expira_em']}", file=saida)
    print(f"Página: {item['pagina']['url']} (cópia de {item['pagina']['capturada_em']})", file=saida)
    if item.get('nota'):
        print(f"Nota: {item['nota']}", file=saida)
    print('\nFrases e trechos:', file=saida)
    for a in item['afirmacoes']:
        print(f"  [{a['id']}] {a['texto']}", file=saida)
        print('      ' + ('aviso do projeto' if a['origem'] == 'projeto' else f"página: “{a['trecho']}”"), file=saida)
    proposta = item.get('proposta') or {}
    mudancas = [(c, registro.get(c), proposta[c]) for c in ('orientacao', 'aviso', 'referencia', 'fonte')
                if proposta.get(c) is not None and proposta[c] != registro.get(c)]
    if mudancas:
        print('\nMudanças propostas:', file=saida)
        for campo, antes, depois in mudancas:
            print(f'  {campo}\n    antes:  {antes}\n    depois: {depois}', file=saida)
        for campo, texto in (proposta.get('en') or {}).items():
            print(f'  {campo} (inglês): {texto}', file=saida)
    print(f"\nAo aprovar, verificado_em passa de {registro.get('verificado_em')} para {item['pagina']['capturada_em']}.", file=saida)


def revisar(repo, nome, por, por_entrada=input, saida=sys.stdout, hoje=None):
    caminho = localizar_item(repo, nome)
    if caminho is None:
        print(f'Item {nome} não está na fila.', file=saida)
        return 2
    item = fila_mod.ler_json(caminho)
    mostrar_item(repo, item, saida)
    estado = fila_mod.estado_item(repo, caminho, hoje)
    print(f'Portão: {estado}', file=saida)
    opcoes = 'a = aprovar | r = rejeitar | Enter = sair: ' if estado == 'pronto' else 'r = rejeitar ou descartar | Enter = sair: '
    try:
        r = _perguntar(por_entrada, saida, opcoes).lower()
        if r == 'a' and estado == 'pronto':
            nova, alterados = fila_mod.aprovar(repo, caminho, por, hoje)
            print(f"Aprovado por {por}. Campos alterados em {item['entrada']}: {', '.join(alterados) or 'nenhum'}.", file=saida)
            return 0
        if r == 'r':
            motivo = ''
            while not motivo:
                motivo = _perguntar(por_entrada, saida, 'Motivo: ')
            fila_mod.rejeitar(repo, caminho, por, motivo)
            print('Rejeitado. Nada mudou na base.', file=saida)
            return 0
    except (Desistiu, EOFError):
        pass
    except Recusa as exc:
        print(f'Recusado pelo portão: {exc}', file=saida)
        return 1
    print('Nada decidido.', file=saida)
    return 0


def quem_decide(repo):
    """Nome de quem aprova: o user.name do git do repositório."""
    import subprocess
    try:
        r = subprocess.run(['git', '-C', str(repo.raiz), 'config', 'user.name'], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ''
    return r.stdout.strip()


def main(argv=None):
    parser = argparse.ArgumentParser(description='Manutenção das fontes oficiais. Só revisar com aprovação altera a base.')
    parser.add_argument('--raiz', type=Path, default=RAIZ, help=argparse.SUPPRESS)
    comandos = parser.add_subparsers(dest='comando', required=True)
    c = comandos.add_parser('capturar', help='Abrir as páginas oficiais e gravar cópias da execução.')
    c.add_argument('--id', action='append', help='Só esta entrada (pode repetir).')
    c.add_argument('--saida', type=Path, help='Pasta da execução (padrão: data/manutencao/execucoes/<hoje>).')
    c = comandos.add_parser('ler', help='Mostrar o texto da cópia de uma entrada.')
    c.add_argument('id')
    c.add_argument('termo', nargs='?', help='Só as linhas que contêm este termo.')
    c.add_argument('--execucao', type=Path)
    c = comandos.add_parser('rechecar', help='Conferir uma entrada contra a cópia e criar um item na fila.')
    c.add_argument('id')
    c.add_argument('--execucao', type=Path)
    c = comandos.add_parser('verificar', help='Capturar e pôr na fila um item por entrada (chama o modelo onde o texto mudou).')
    c.add_argument('--id', action='append', help='Só esta entrada (pode repetir).')
    comandos.add_parser('fila', help='Listar os itens e o estado no portão.')
    c = comandos.add_parser('tela', help='Tela de revisão da fila no navegador (só local, não chama modelo).')
    c.add_argument('--porta', type=int, default=8766)
    c.add_argument('--abrir', action='store_true', help='Abrir no navegador.')
    c.add_argument('--por', help='Nome de quem decide (padrão: user.name do git).')
    c = comandos.add_parser('revisar', help='Mostrar um item e aprovar ou rejeitar.')
    c.add_argument('item')
    c.add_argument('--por', help='Nome de quem decide; vai para o histórico (padrão: user.name do git).')
    args = parser.parse_args(argv)
    repo = Repositorio(args.raiz)
    try:
        base = carregar_base(repo.base)
        evidencias = carregar_evidencias(repo.evidencias, base)
    except (ErroBase, ErroEvidencias) as exc:
        print(f'Erro: {exc}', file=sys.stderr)
        return 2
    ident = getattr(args, 'id', None)
    if isinstance(ident, str):
        ident = ident.upper()
        if ident not in base.por_id:
            print(f'Identificador inexistente: {ident}', file=sys.stderr)
            return 2
    if args.comando == 'capturar':
        ids = {i.upper() for i in args.id} if args.id else None
        if ids and ids - set(base.por_id):
            print('Identificador inexistente: ' + ', '.join(sorted(ids - set(base.por_id))), file=sys.stderr)
            return 2
        saida = args.saida or repo.execucoes/date.today().isoformat()
        resumo = capturar(base, evidencias, saida, ids)
        imprimir(resumo)
        print(f'\nCópias em {saida}. Nada foi alterado na base.')
        return 0 if all(l['status'] == 200 and not l['erro'] for l in resumo['entradas']) else 1
    if args.comando == 'ler':
        caminho, pagina, _ = copia_da_entrada(repo, ident, args.execucao)
        if pagina is None:
            print(f'Não há cópia de {ident}.', file=sys.stderr)
            return 2
        print(f"{pagina['url']} (cópia de {pagina['capturada_em']})")
        if args.termo:
            _mostrar_linhas(pagina['texto'], args.termo, sys.stdout, limite=50)
        else:
            print(pagina['texto'])
        return 0
    if args.comando == 'verificar':
        from verificacao import verificar
        ids = {i.upper() for i in args.id} if args.id else None
        if ids and ids - set(base.por_id):
            print('Identificador inexistente: ' + ', '.join(sorted(ids - set(base.por_id))), file=sys.stderr)
            return 2
        try:
            linhas = verificar(repo, ids)
        except RuntimeError as exc:
            print(f'Erro: {exc}', file=sys.stderr)
            return 2
        prontos = sum(e == 'pronto' for *_, e in linhas)
        print(f'\n{len(linhas)} itens na fila, {prontos} prontos para aprovar. Nada foi alterado na base.')
        print(f"Para ver: python3 {RAIZ/'src/manutencao.py'} fila")
        for ident, classe, caminho, estado in linhas:
            print(f"Para decidir {ident}: python3 {RAIZ/'src/manutencao.py'} revisar {caminho.stem}")
        return 0
    if args.comando == 'rechecar':
        return 0 if rechecar(repo, ident, pasta=args.execucao) else 1
    if args.comando == 'fila':
        caminhos = fila_mod.itens(repo)
        if not caminhos:
            print('Fila vazia.')
        for caminho in caminhos:
            item = fila_mod.ler_json(caminho)
            print(f"{caminho.stem:32} {item.get('classe', '?'):20} {fila_mod.estado_item(repo, caminho)}")
        return 0
    if args.comando == 'tela':
        from servidor_revisao import iniciar
        por = args.por or quem_decide(repo)
        if not por:
            print('Informe quem decide com --por, ou configure user.name no git.', file=sys.stderr)
            return 2
        return iniciar(repo, por, args.porta, args.abrir)
    por = args.por or quem_decide(repo)
    if not por:
        print('Informe quem decide com --por, ou configure user.name no git.', file=sys.stderr)
        return 2
    return revisar(repo, args.item, por)


if __name__ == '__main__':
    raise SystemExit(main())
