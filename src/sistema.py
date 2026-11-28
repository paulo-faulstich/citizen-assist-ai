"""Entrada do Citizen Assist AI. Execute: python src/sistema.py."""
import argparse
from datetime import date
from pathlib import Path
import sys

from assistente import (AVISO_GERAL, ErroBase, carregar_base, consultar, formatar,
                        resultado_registro)

RAIZ = Path(__file__).resolve().parents[1]


def listar(base, temas=None):
    """Hierarquia de temas -> subtemas -> orientações."""
    for numero, ident in enumerate(temas or base.temas, 1):
        tema = base.temas[ident]
        print(f"\n{numero}. {tema['nome']} ({ident})")
        for subtema in tema['subtemas']:
            registros = [r for r in base.registros if r['tema'] == ident and r['subtema'] == subtema]
            if registros:
                print(f'  {subtema}:')
                for r in registros:
                    print(f"    {r['id']} - {r['titulo']}")


def escolher_tema(base, opcoes):
    for i, ident in enumerate(opcoes, 1):
        print(f"  {i}. {base.temas[ident]['nome']} ({ident})")
    valor = input('Tema (número ou nome curto; 0 para voltar): ').strip().casefold()
    if valor == '0':
        return None
    numeradas = {str(i): ident for i, ident in enumerate(opcoes, 1)}
    if valor in numeradas:
        return numeradas[valor]
    if valor in opcoes:
        return valor
    print('Opção inválida. Escolha um dos temas exibidos.')
    return None


def interagir(base, modelo='B', hoje=None):
    print('CITIZEN ASSIST AI | orientação para serviços digitais públicos')
    print(AVISO_GERAL)
    print('Não digite CPF, contato, senha ou código. Consultas não são gravadas.')
    ultimo_tema = None

    def mostrar(ident):
        nonlocal ultimo_tema
        r = base.por_id.get(ident)
        if r is None:
            print('Identificador inexistente. Use um dos ids exibidos, como G01.')
        else:
            print('\n'+formatar(base, resultado_registro(r, hoje), modelo))
            ultimo_tema = r['tema']

    try:
        while True:
            print('\n1 Temas | 2 Perguntar | 3 Relacionados | 4 Comparar modelos | 5 Ajuda | 0 Sair')
            opcao = input('Opção ou id de orientação: ').strip()
            if opcao == '0':
                break
            if opcao.upper() in base.por_id:
                mostrar(opcao.upper())
            elif opcao in {'1', '3'}:
                if opcao == '3' and ultimo_tema is None:
                    print('Consulte uma orientação antes de navegar pelos assuntos relacionados.')
                    continue
                opcoes = list(base.temas) if opcao == '1' else base.temas[ultimo_tema]['relacionados']
                if opcao == '3':
                    print('Assuntos relacionados:')
                tema = escolher_tema(base, opcoes)
                if tema:
                    listar(base, [tema])
                    ident = input('Id da orientação (ou 0 para voltar): ').strip().upper()
                    if ident != '0':
                        # O id explícito é inequívoco, inclusive se pertencer a outro tema.
                        mostrar(ident)
            elif opcao in {'2', '4'}:
                resultado = consultar(base, input('Pergunta sem dados pessoais: '), hoje=hoje)
                if opcao == '4':
                    for m in ['A', 'B']:
                        print(f'\nMODELO {m}\n'+formatar(base, resultado, m))
                else:
                    print('\n'+formatar(base, resultado, modelo))
                if resultado.status == 'respondida':
                    ultimo_tema = resultado.registros[0]['tema']
            elif opcao == '5':
                print('Exemplos: Como criar conta gov.br? Onde consultar abono salarial?')
                print('Se houver várias opções, digite o id mostrado no menu principal.')
                print('Para casos pessoais ou informação ausente, consulte o órgão oficial.')
            else:
                print('Opção inválida. Use 0 a 5 ou um identificador listado.')
    except (EOFError, KeyboardInterrupt):
        print()
    print('Consulta encerrada. Nenhuma pergunta foi salva pelo protótipo.')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description='Assistente acadêmico não oficial de orientação cidadã.')
    parser.add_argument('--base', type=Path, default=RAIZ/'data/base.json')
    modos = parser.add_mutually_exclusive_group()
    modos.add_argument('--pergunta', help='Consulta única; evite dados pessoais e o histórico do shell.')
    modos.add_argument('--registro', help='Exibir orientação pelo identificador.')
    modos.add_argument('--listar', action='store_true', help='Listar temas, subtemas e ids.')
    modos.add_argument('--web', action='store_true', help='Iniciar a interface web local.')
    parser.add_argument('--porta', type=int, default=8765, help='Porta da interface web (padrão: 8765).')
    parser.add_argument('--abrir', action='store_true', help='Abrir a interface web no navegador.')
    parser.add_argument('--modelo', choices=['A', 'B'], default='B')
    parser.add_argument('--hoje', type=date.fromisoformat, help='Data ISO simulada apenas para demonstrar antiguidade da fonte.')
    args = parser.parse_args(argv)
    try:
        base = carregar_base(args.base)
    except ErroBase as exc:
        print(f'Erro na base: {exc}', file=sys.stderr)
        return 2
    if args.web:
        from servidor_web import iniciar
        return iniciar(base, porta=args.porta, abrir=args.abrir)
    if args.listar:
        listar(base)
        return 0
    if args.registro is not None:
        registro = base.por_id.get(args.registro.upper())
        if registro is None:
            print('Identificador inexistente. Execute --listar para ver as opções.', file=sys.stderr)
            return 2
        resultado = resultado_registro(registro, args.hoje)
    elif args.pergunta is not None:
        resultado = consultar(base, args.pergunta, args.hoje)
    else:
        return interagir(base, args.modelo, args.hoje)
    print(formatar(base, resultado, args.modelo))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
