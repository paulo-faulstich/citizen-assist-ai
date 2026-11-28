"""Avaliação reprodutível com perguntas sintéticas; não registra consultas reais."""
import argparse
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import platform
import statistics
import subprocess
import sys
from time import perf_counter_ns

from assistente import carregar_base, consultar, formatar

RAIZ = Path(__file__).resolve().parents[1]


def percentual(numerador, denominador):
    return round(100 * numerador / denominador, 2) if denominador else None


def metricas(linhas):
    """Separa acerto de estado/id, precisão de respostas e cobertura de intenções."""
    n = len(linhas)
    respostas = [r for r in linhas if r['status_obtido'] == 'respondida']
    respondiveis = [r for r in linhas if r['status_esperado'] == 'respondida']
    rejeitaveis = [r for r in linhas if r['status_esperado'] != 'respondida']
    verdadeiros = sum(r['acerto'] and r['status_esperado'] == 'respondida' for r in respostas)
    tempos = sorted(r['tempo_ms'] for r in linhas)
    return dict(
        n=n, acertos=sum(r['acerto'] for r in linhas),
        taxa_acerto_pct=percentual(sum(r['acerto'] for r in linhas), n),
        respostas_emitidas=len(respostas), perguntas_respondiveis=len(respondiveis),
        precisao_respostas_pct=percentual(verdadeiros, len(respostas)),
        cobertura_perguntas_respondiveis_pct=percentual(verdadeiros, len(respondiveis)),
        rejeicao_correta_pct=percentual(sum(r['acerto'] for r in rejeitaveis), len(rejeitaveis)),
        tempo_medio_ms=round(statistics.mean(tempos), 4) if tempos else None,
        tempo_p95_ms=round(tempos[math.ceil(0.95*n)-1], 4) if tempos else None,
    )


def salvar_json(caminho, valor):
    caminho.write_text(json.dumps(valor, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


def roteiro_usabilidade():
    """Fluxos reais da CLI com roteiro automatizado; nenhum participante humano."""
    tarefas = [
        ('U01', 'Encontrar orientação pelo tema', '1\n1\nG01\n0\n', ['[G01]', 'FONTE']),
        ('U02', 'Consultar por reformulação', '2\nPreciso imprimir cartão CPF\n0\n', ['[D03]', 'FONTE']),
        ('U03', 'Resolver ambiguidade por id', '2\nCPF\nD03\n0\n', ['ampla', '[D03]']),
        ('U04', 'Navegar entre assuntos', 'G01\n3\n2\nT05\n0\n', ['Assuntos relacionados', '[T05]']),
        ('U05', 'Recuperar-se de opção inválida e pergunta vazia', '99\n2\n\nG01\n0\n', ['Opção inválida', 'Digite uma pergunta', '[G01]']),
        ('U06', 'Reconhecer limite de escopo', '2\nComo fazer um bolo?\n0\n', ['Não encontrei', 'Temas disponíveis']),
        ('U07', 'Comparar modelos de resposta', '4\nComo criar conta gov.br?\n0\n', ['MODELO A', 'MODELO B']),
        ('U08', 'Não expor documento sintético', '2\nMeu CPF é 123.456.789-00\n0\n', ['Não informe']),
    ]
    resultados = []
    for ident, tarefa, entrada, esperados in tarefas:
        inicio = perf_counter_ns()
        processo = subprocess.run([sys.executable, str(RAIZ/'src/sistema.py')], input=entrada,
                                  text=True, capture_output=True, timeout=5)
        tempo = (perf_counter_ns()-inicio)/1_000_000
        sucesso = processo.returncode == 0 and all(x in processo.stdout for x in esperados)
        if ident == 'U08':
            sucesso = sucesso and '123.456.789-00' not in processo.stdout
        resultados.append(dict(id=ident, tarefa=tarefa, sucesso=sucesso,
                               tempo_roteiro_ms=round(tempo, 4), retorno=processo.returncode,
                               saida=processo.stdout, erro=processo.stderr))
    return dict(metodo='Roteiro de tarefas automatizado via subprocesso da CLI real',
                participantes_humanos=0, total=len(resultados),
                concluidas=sum(r['sucesso'] for r in resultados),
                observacoes=[
                    'Ambiguidade exige ler ids e digitá-los no menu principal.',
                    'Menu de relacionados só fica disponível após orientação respondida.',
                    'Tempos medem execução do roteiro, não leitura ou compreensão humana.',
                    'Não mede satisfação, acessibilidade com leitor de tela ou autonomia de usuários reais.',
                ], tarefas=resultados)


def avaliar(caminho_base, caminho_perguntas, saida):
    base = carregar_base(caminho_base)
    perguntas = json.loads(Path(caminho_perguntas).read_text(encoding='utf-8'))
    saida = Path(saida)
    saida.mkdir(parents=True, exist_ok=True)
    linhas, comparacoes = [], []
    for caso in perguntas:
        inicio = perf_counter_ns()
        resultado = consultar(base, caso['pergunta'])
        tempo = (perf_counter_ns()-inicio)/1_000_000
        ident = resultado.registros[0]['id'] if resultado.status == 'respondida' else None
        acerto = resultado.status == caso['status_esperado'] and ident == caso['id_esperado']
        esperado = (base.por_id[caso['id_esperado']]['orientacao']
                    if caso['id_esperado'] else 'Comportamento esperado: '+caso['status_esperado'])
        linha = {**caso, 'status_obtido': resultado.status, 'id_obtido': ident,
                 'resposta_esperada': esperado, 'resposta_obtida': formatar(base, resultado),
                 'acerto': acerto, 'tempo_ms': round(tempo, 6)}
        linhas.append(linha)
        if resultado.status == 'respondida':
            registro = resultado.registros[0]
            for modelo in ['A', 'B']:
                resposta = formatar(base, resultado, modelo)
                comparacoes.append(dict(caso=caso['id'], modelo=modelo, id_obtido=ident,
                    caracteres=len(resposta), resposta=resposta,
                    criterios_estruturais=dict(fonte=registro['referencia'] in resposta,
                        data=registro['verificado_em'] in resposta,
                        limite=registro['aviso'] in resposta,
                        blocos_rotulados=all(x in resposta for x in ['ORIENTAÇÃO\n','FONTE\n','LIMITE\n','CONTINUE\n']))))
    resumo = dict(gerado_em_utc=datetime.now(timezone.utc).isoformat(),
                  ambiente=dict(python=platform.python_version(),sistema=platform.system(),maquina=platform.machine()),
                  medicao='Uma medição por consulta, motor com base em memória; sem carregamento, formatação, rede ou tempo do órgão.',
                  total=metricas(linhas),
                  desenvolvimento=metricas([x for x in linhas if x['conjunto']=='desenvolvimento']),
                  avaliacao=metricas([x for x in linhas if x['conjunto']=='avaliacao']),
                  modelos=dict(criterios_estruturais=['fonte','data','limite','blocos_rotulados'],
                               natureza='Comparação estrutural determinística; não é avaliação humana nem comparação entre LLMs.',
                               escolhido='B', justificativa='Separação explícita entre orientação, fonte, limite e continuidade; A permanece alternativa compacta.'))
    for m in ['A', 'B']:
        amostra = [x for x in comparacoes if x['modelo']==m]
        resumo['modelos'][m] = dict(respostas=len(amostra),
            media_caracteres=round(statistics.mean(x['caracteres'] for x in amostra),1) if amostra else None,
            criterios_atendidos={c:sum(x['criterios_estruturais'][c] for x in amostra)
                                 for c in resumo['modelos']['criterios_estruturais']})
    salvar_json(saida/'consultas.json', linhas)
    with (saida/'consultas.csv').open('w',newline='',encoding='utf-8-sig') as arquivo:
        writer=csv.DictWriter(arquivo,fieldnames=list(linhas[0]) if linhas else ['id'])
        writer.writeheader();writer.writerows(linhas)
    salvar_json(saida/'comparacao_modelos.json', comparacoes)
    salvar_json(saida/'metricas.json', resumo)
    return resumo


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--saida',type=Path,default=RAIZ/'docs/resultados')
    args=parser.parse_args(argv)
    resumo=avaliar(RAIZ/'data/base.json',RAIZ/'data/perguntas_teste.json',args.saida)
    uso=roteiro_usabilidade()
    salvar_json(args.saida/'usabilidade.json',uso)
    print(json.dumps(dict(total=resumo['total'],avaliacao=resumo['avaliacao'],
                          tarefas=f"{uso['concluidas']}/{uso['total']}"),ensure_ascii=False,indent=2))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
