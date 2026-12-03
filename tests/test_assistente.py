"""Contratos do protótipo: acertos não podem custar respostas inventadas."""
import copy
import json
from datetime import date
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from assistente import ErroBase, carregar_base, consultar, formatar, normalizar


class MotorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = carregar_base(ROOT / 'data/base.json')

    def consulta(self, texto, hoje=date(2026, 11, 8)):
        return consultar(self.base, texto, hoje=hoje)

    def test_normalizacao(self):
        self.assertEqual(normalizar('  SITUAÇÃO do CPF?! '), 'situacao do cpf')

    def test_perguntas_resolvidas(self):
        for q, ident in [('Esqueci minha senha gov.br', 'G02'),
                         ('Como emitir comprovante do CPF?', 'D03')]:
            with self.subTest(q=q):
                r = self.consulta(q)
                self.assertEqual(r.status, 'respondida')
                self.assertEqual(r.registros[0]['id'], ident)

    def test_ambiguidade_nao_vira_resposta_arbitraria(self):
        for q in ['CPF', 'gov.br', 'seguro desemprego']:
            with self.subTest(q=q):
                r = self.consulta(q)
                self.assertEqual(r.status, 'ambigua')
                self.assertGreaterEqual(len(r.registros), 2)

    def test_fora_de_escopo_e_coincidencia_superficial(self):
        for q in ['Como assar um bolo?', 'Como vender carteira de bitcoin?',
                  'Qual o valor do meu seguro desemprego?',
                  'Tenho direito ao abono salarial?', 'Como cancelar minha conta gov.br?',
                  'Como tirar passaporte com meu CPF?']:
            with self.subTest(q=q):
                self.assertEqual(self.consulta(q).status, 'sem_resposta')

    def test_vazia_e_limite(self):
        for q in ['', '  ', '?!']:
            self.assertEqual(self.consulta(q).status, 'invalida')
        self.assertEqual(self.consulta('a' * 1001).status, 'invalida')

    def test_privacidade_sem_repetir_dados(self):
        for q, valor in [('Meu CPF é 123.456.789-00', '123.456.789-00'),
                         ('Minha senha é testeSegredo', 'testeSegredo'),
                         ('E-mail teste@example.com', 'teste@example.com')]:
            with self.subTest(q=q):
                r = self.consulta(q)
                self.assertEqual(r.status, 'privacidade')
                self.assertNotIn(valor, formatar(self.base, r))

    def test_dois_formatos_preservam_evidencia(self):
        r = self.consulta('Como criar conta gov.br?')
        self.assertEqual(r.status, 'respondida')
        outputs = [formatar(self.base, r, modelo=m) for m in ['A', 'B']]
        self.assertNotEqual(*outputs)
        for texto in outputs:
            self.assertIn(r.registros[0]['referencia'], texto)
            self.assertIn(r.registros[0]['verificado_em'], texto)
            self.assertIn('não oficial', texto)

    def test_base_antiga_avisa_e_data_nao_pode_ser_futura(self):
        r = self.consulta('Como criar conta gov.br?', hoje=date(2027, 4, 1))
        self.assertTrue(r.desatualizado)
        self.assertIn('90 dias', formatar(self.base, r))

    def test_base_dados_minimos_e_relacoes(self):
        self.assertGreaterEqual(len(self.base.registros), 15)
        self.assertGreaterEqual(len(self.base.temas), 3)
        for tema in self.base.temas.values():
            self.assertTrue(tema['relacionados'])
            self.assertTrue(tema['subtemas'])

    def test_novo_registro_sem_mudar_motor(self):
        dados = json.loads((ROOT / 'data/base.json').read_text())
        novo = copy.deepcopy(dados['registros'][0])
        novo.update(id='G99', titulo='Orientação de teste', perguntas=['Como testar serviço fictício?'],
                    palavras_chave=['testar', 'serviço fictício'])
        dados['registros'].append(novo)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'base.json'; p.write_text(json.dumps(dados))
            base = carregar_base(p)
            self.assertEqual(consultar(base, 'Como testar serviço fictício?').registros[0]['id'], 'G99')


class ValidacaoTests(unittest.TestCase):
    def test_arquivos_ausente_vazio_malformado(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'base.json'
            with self.assertRaises(ErroBase): carregar_base(p)
            for value in ['', '  ', '{', '[]', '{}']:
                p.write_text(value)
                with self.subTest(value=value), self.assertRaises(ErroBase): carregar_base(p)

    def test_conteudo_inconsistente(self):
        original = json.loads((ROOT / 'data/base.json').read_text())
        def campo(d, key, val): d['registros'][0][key] = val
        alteracoes = [
            lambda d: campo(d, 'orientacao', ''),
            lambda d: campo(d, 'perguntas', 'texto'),
            lambda d: campo(d, 'verificado_em', '2999-01-01'),
            lambda d: campo(d, 'verificado_em', '2026-99-12'),
            lambda d: campo(d, 'referencia', 'https://gov.br.exemplo.com/falso'),
            lambda d: campo(d, 'tema', 'inexistente'),
            lambda d: campo(d, 'subtema', 'inexistente'),
            lambda d: d['registros'].append(copy.deepcopy(d['registros'][0])),
            lambda d: d['temas'][0].update(relacionados=['inexistente']),
        ]
        with tempfile.TemporaryDirectory() as path:
            for i, alterar in enumerate(alteracoes):
                dados=copy.deepcopy(original); alterar(dados)
                p=Path(path)/'base.json';p.write_text(json.dumps(dados))
                with self.subTest(caso=i), self.assertRaises(ErroBase): carregar_base(p)


class BuscaInglesTests(unittest.TestCase):
    """Inglês só entra quando o português não casa, com a mesma regra de cobertura."""
    @classmethod
    def setUpClass(cls):
        cls.base = carregar_base(ROOT / 'data/base.json')

    def status(self, texto):
        r = consultar(self.base, texto, hoje=date(2026, 12, 2))
        return r.status, [x['id'] for x in r.registros]

    def test_perguntas_em_ingles(self):
        casos = {'How do I get proof of CPF?': 'D03', 'Where do I get the national ID card?': 'D05',
                 'I forgot my gov.br password': 'G02', 'How do I turn on two-factor authentication?': 'G04',
                 'Is my CPF valid?': 'D01', 'Track my unemployment claim': 'T03',
                 'How do I look for jobs?': 'T05', 'first cpf for my baby': 'D04',
                 'salary bonus calendar': 'T04', 'digital work card': 'T01'}
        for pergunta, ident in casos.items():
            with self.subTest(pergunta=pergunta):
                self.assertEqual(self.status(pergunta), ('respondida', [ident]))

    def test_ingles_tambem_rejeita_e_desambigua(self):
        self.assertEqual(self.status('How do I renew my passport?')[0], 'sem_resposta')
        self.assertEqual(self.status('Am I eligible for the salary bonus?'), ('sem_resposta', []))
        self.assertEqual(self.status('How much will I receive?'), ('sem_resposta', []))
        status, ids = self.status('unemployment insurance')
        self.assertEqual((status, set(ids)), ('ambigua', {'T02', 'T03'}))
        self.assertEqual(self.status('My CPF is 123.456.789-09, is it valid?')[0], 'privacidade')

    def test_portugues_tem_precedencia(self):
        self.assertEqual(self.status('Como emitir comprovante do CPF?'), ('respondida', ['D03']))

    def test_vocabulario_cobre_a_base_ou_falha(self):
        original = json.loads((ROOT / 'data/busca_en.json').read_text())
        with tempfile.TemporaryDirectory() as d:
            (Path(d)/'base.json').write_text((ROOT / 'data/base.json').read_text())
            # Sem o arquivo, a busca fica só em português.
            self.assertIsNone(carregar_base(Path(d)/'base.json').indice_en)
            ruins = ['{', '[]', json.dumps({k: v for k, v in original.items() if k != 'D01'}),
                     json.dumps({**original, 'D01': []}), json.dumps({**original, 'X99': ['x']})]
            for texto in ruins:
                (Path(d)/'busca_en.json').write_text(texto)
                with self.subTest(texto=texto[:20]), self.assertRaises(ErroBase):
                    carregar_base(Path(d)/'base.json')


if __name__ == '__main__': unittest.main()
