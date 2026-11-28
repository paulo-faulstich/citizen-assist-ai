"""Base verificada, busca conservadora e respostas determinísticas, sem rede."""
from dataclasses import dataclass
from datetime import date
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import urlsplit


class ErroBase(ValueError):
    """Erro de configuração que a interface deve apresentar sem traceback."""


@dataclass
class Base:
    temas: dict
    registros: list
    por_id: dict
    indice: dict


@dataclass
class Resultado:
    status: str
    registros: list
    mensagem: str
    desatualizado: bool = False


def normalizar(texto):
    """Reduz variações gráficas; não pretende compreender linguagem natural."""
    texto = unicodedata.normalize('NFKD', texto.casefold())
    texto = ''.join(c for c in texto if not unicodedata.combining(c))
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', texto).split())


IGNORAR = set('a o as os de da do das dos e em no na nos nas ao aos com por para '
              'pelo pela um uma que qual quais como onde eu meu minha meus minhas '
              'me se esta estar ser gostaria preciso quero posso fazer saber ver'.split())
SINONIMOS = {
    'esqueci': 'recuperar', 'redefinir': 'recuperar', 'recuperacao': 'recuperar',
    'cadastro': 'cadastrar', 'cadastrei': 'cadastrar', 'cadastral': 'situacao',
    'tirar': 'emitir', 'obter': 'emitir', 'pedir': 'solicitar', 'requerer': 'solicitar',
    'acessar': 'acessar', 'niveis': 'nivel', 'documentos': 'documento',
    'verificar': 'consultar', 'imprimir': 'comprovante', 'cartao': 'comprovante',
    'conferir': 'consultar', 'consultas': 'consultar', 'vagas': 'vaga',
}


def tokens(texto):
    texto = normalizar(texto).replace('govbr', 'gov br')
    return {SINONIMOS.get(t, t) for t in texto.split() if t not in IGNORAR}


def carregar_base(caminho):
    """Valida toda a base antes de permitir uma consulta."""
    try:
        texto = Path(caminho).read_text(encoding='utf-8')
        dados = json.loads(texto)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ErroBase('Não foi possível ler a base JSON; confira o arquivo e sua estrutura.') from exc
    if not isinstance(dados, dict) or not isinstance(dados.get('temas'), list) or not isinstance(dados.get('registros'), list):
        raise ErroBase('A base deve conter listas de temas e registros.')
    if len(dados['temas']) < 3 or len(dados['registros']) < 15:
        raise ErroBase('A base precisa de ao menos 3 temas e 15 orientações.')
    temas = {}
    for tema in dados['temas']:
        if not isinstance(tema, dict):
            raise ErroBase('Tema inválido.')
        for chave in ['id', 'nome']:
            if not isinstance(tema.get(chave), str) or not tema[chave].strip():
                raise ErroBase('Tema sem identificador ou nome.')
        if tema['id'] in temas:
            raise ErroBase('Identificador de tema duplicado.')
        for chave in ['subtemas', 'relacionados']:
            valor = tema.get(chave)
            if not isinstance(valor, list) or not valor or not all(isinstance(x, str) and x.strip() for x in valor):
                raise ErroBase('Tema precisa de subtemas e temas relacionados válidos.')
        temas[tema['id']] = tema
    for tema in temas.values():
        if any(x not in temas or x == tema['id'] for x in tema['relacionados']):
            raise ErroBase('Relação entre temas aponta para tema inexistente ou para si próprio.')
    por_id, indice = {}, {}
    campos = ['id', 'tema', 'subtema', 'titulo', 'orientacao', 'fonte', 'referencia', 'verificado_em', 'aviso']
    for r in dados['registros']:
        if not isinstance(r, dict) or any(not isinstance(r.get(c), str) or not r[c].strip() for c in campos):
            raise ErroBase('Orientação com campos obrigatórios ausentes ou vazios.')
        if not re.fullmatch(r'[A-Z][0-9]{2,}', r['id']) or r['id'] in por_id:
            raise ErroBase('Identificador inválido ou duplicado na base.')
        if r['tema'] not in temas or r['subtema'] not in temas[r['tema']]['subtemas']:
            raise ErroBase('Orientação aponta para tema ou subtema inexistente.')
        for c in ['perguntas', 'palavras_chave']:
            if not isinstance(r.get(c), list) or not r[c] or not all(isinstance(v, str) and v.strip() for v in r[c]):
                raise ErroBase('Perguntas e palavras-chave devem ser listas de textos não vazios.')
        try:
            url = urlsplit(r['referencia'])
            # urlsplit valida a porta apenas ao acessar esta propriedade.
            porta = url.port
            oficial = url.hostname == 'gov.br' or (url.hostname or '').endswith('.gov.br')
            if url.scheme != 'https' or not oficial or url.username or url.password or porta not in {None, 443}:
                raise ValueError('Referência não oficial')
            verificado = date.fromisoformat(r['verificado_em'])
            if verificado > date.today():
                raise ValueError('Data futura')
        except ValueError as exc:
            raise ErroBase('Referência deve usar HTTPS em domínio GOV.BR e data de verificação válida, não futura.') from exc
        por_id[r['id']] = r
        # Só intenção/título entram no índice; textos de avisos não viram assunto.
        indice[r['id']] = tokens(' '.join([r['titulo'], *r['perguntas'], *r['palavras_chave']]))
    if {r['tema'] for r in dados['registros']} != set(temas):
        raise ErroBase('Todo tema precisa de ao menos uma orientação.')
    return Base(temas, dados['registros'], por_id, indice)


def contem_dado_pessoal(pergunta):
    """Barreira parcial: padrões comuns; não substitui proteção completa de dados."""
    return bool(re.search(r'\b\d{3}[. ]?\d{3}[. ]?\d{3}[- ]?\d{2}\b', pergunta)
                or re.search(r'[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}', pergunta)
                or re.search(r'\b(?:\+?\d[ ()-]*){9,}\b', pergunta)
                # Preservar a pontuação neste teste: normalizar() a removeria.
                or re.search(r'\b(?:senha|c[oó]digo(?: de acesso)?)\s*[:=]', pergunta, re.IGNORECASE)
                or re.search(r'\b(?:minha senha (?:e|eh)|codigo (?:de acesso )?(?:e|eh))\b', normalizar(pergunta)))


def resultado_registro(registro, hoje=None):
    hoje = hoje or date.today()
    antiga = (hoje - date.fromisoformat(registro['verificado_em'])).days > 90
    return Resultado('respondida', [registro], '', antiga)


def consultar(base, pergunta, hoje=None):
    """Cobertura lexical com rejeição e desambiguação; sem geração de fatos."""
    if not isinstance(pergunta, str) or len(pergunta) > 1000 or not normalizar(pergunta):
        return Resultado('invalida', [], 'Digite uma pergunta com até 1000 caracteres ou escolha um tema.')
    if contem_dado_pessoal(pergunta):
        return Resultado('privacidade', [], 'Não informe documentos, contatos, senhas ou códigos. Reformule a pergunta sem dados pessoais.')
    texto = normalizar(pergunta)
    if re.search(r'tenho direito|sou elegivel|vou receber|quanto.*receber|qual.*valor.*(?:meu|minha)|(?:meu|minha).*aprovad', texto):
        return Resultado('sem_resposta', [], 'Não posso avaliar elegibilidade, valores ou situação pessoal. Consulte o serviço oficial do benefício.')
    consulta = tokens(pergunta)
    if not consulta:
        return Resultado('invalida', [], 'Inclua o serviço e o que deseja consultar.')
    pontuacoes = []
    for r in base.registros:
        documento = base.indice[r['id']]
        comuns = consulta & documento
        cobertura = len(comuns) / len(consulta)
        # Jaccard é apenas um desempate leve; cobertura evita coincidências isoladas.
        jaccard = len(comuns) / len(consulta | documento)
        # Nenhum termo significativo pode ser descartado: uma única palavra
        # como "cancelar" pode inverter a ação pedida em uma consulta longa.
        if cobertura == 1.0:
            pontuacoes.append((0.9 * cobertura + 0.1 * jaccard, r))
    pontuacoes.sort(key=lambda x: (-x[0], x[1]['id']))
    if not pontuacoes:
        return Resultado('sem_resposta', [], 'Não encontrei orientação suficiente na base. Escolha um tema ou reformule com o serviço e a ação desejada.')
    melhores = [r for score, r in pontuacoes if pontuacoes[0][0] - score < 0.08]
    if len(melhores) > 1 or len(consulta) < 2:
        return Resultado('ambigua', melhores, 'Há mais de uma possibilidade ou a pergunta é ampla. Escolha uma orientação pelo identificador.')
    return resultado_registro(melhores[0], hoje)


AVISO_GERAL = 'Protótipo acadêmico não oficial. Confirme as informações no órgão responsável.'


def formatar(base, resultado, modelo='B'):
    """Dois modelos de instrução/formatação, não chamadas a um LLM."""
    if modelo not in {'A', 'B'}:
        raise ValueError('Modelo deve ser A ou B.')
    if resultado.status != 'respondida':
        opcoes = '\n'.join(f"  {r['id']} - {r['titulo']}" for r in resultado.registros)
        temas = ', '.join(t['nome'] for t in base.temas.values())
        return '\n'.join(x for x in [resultado.mensagem, opcoes, f'Temas disponíveis: {temas}.', AVISO_GERAL] if x)
    r = resultado.registros[0]
    antiguidade = 'ATENÇÃO: verificação há mais de 90 dias. Reabra a fonte antes de seguir a orientação.' if resultado.desatualizado else ''
    relacionados = ', '.join(base.temas[x]['nome'] for x in base.temas[r['tema']]['relacionados'])
    if modelo == 'A':
        texto = (f"{r['titulo']}: {r['orientacao']} Fonte: {r['fonte']} - {r['referencia']} "
                 f"Verificado em {r['verificado_em']}. Limite: {r['aviso']} {AVISO_GERAL}")
    else:
        texto = (f"[{r['id']}] {r['titulo']}\n\nORIENTAÇÃO\n{r['orientacao']}\n\n"
                 f"FONTE\n{r['fonte']}\n{r['referencia']}\nVerificado em: {r['verificado_em']}\n\n"
                 f"LIMITE\n{r['aviso']}\n{AVISO_GERAL}\n\nCONTINUE\nAssuntos relacionados: {relacionados}.")
    return texto + ('\n' + antiguidade if antiguidade else '')
