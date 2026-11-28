import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def executar(*args, entrada='', cwd=None):
    return subprocess.run([sys.executable, str(ROOT/'src/sistema.py'), *args],
                          input=entrada, text=True, capture_output=True, timeout=5,
                          cwd=cwd or ROOT, env={**os.environ, 'PYTHONUTF8': '1'})


class CliTests(unittest.TestCase):
    def test_consulta_de_outra_pasta(self):
        with tempfile.TemporaryDirectory() as d:
            r = executar('--pergunta', 'Esqueci minha senha gov.br', cwd=d)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('[G02]', r.stdout)
        self.assertIn('https://www.gov.br/', r.stdout)

    def test_lista_hierarquia(self):
        r = executar('--listar')
        self.assertEqual(r.returncode, 0, r.stderr)
        for texto in ['Conta GOV.BR', 'Documentos', 'Trabalho', 'G01', 'D05', 'T05']:
            self.assertIn(texto, r.stdout)

    def test_navegacao_tema_e_relacionados(self):
        r = executar(entrada='1\n1\nG01\n3\n2\nT05\n0\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('[G01]', r.stdout)
        self.assertIn('[T05]', r.stdout)
        self.assertIn('Assuntos relacionados', r.stdout)
        self.assertNotIn('Traceback', r.stderr)

    def test_pergunta_ambigua_e_id(self):
        r=executar(entrada='2\nCPF\nD03\n0\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('ampla', r.stdout)
        self.assertIn('[D03]', r.stdout)

    def test_invalida_vazia_e_eof(self):
        r=executar(entrada='99\n2\n\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('Opção inválida', r.stdout)
        self.assertIn('Digite uma pergunta', r.stdout)
        self.assertIn('encerrada', r.stdout)

    def test_fonte_antiga_com_data_simulada(self):
        r=executar('--registro','G01','--hoje','2027-04-01')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('90 dias', r.stdout)

    def test_base_e_id_inexistentes(self):
        for args, mensagem in [(('--base','/nao-existe/base.json'), 'Erro na base'),
                               (('--registro','ZZZ'), 'Identificador inexistente')]:
            r=executar(*args)
            self.assertEqual(r.returncode, 2)
            self.assertIn(mensagem, r.stderr)
            self.assertNotIn('Traceback', r.stderr)

    def test_comparar_modelos(self):
        r=executar(entrada='4\nComo criar conta gov.br?\n0\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('MODELO A', r.stdout)
        self.assertIn('MODELO B', r.stdout)

    def test_sem_dado_sensivel_na_saida(self):
        r=executar(entrada='2\nMeu CPF é 123.456.789-00\n0\n')
        self.assertNotIn('123.456.789-00', r.stdout)
        self.assertIn('Não informe', r.stdout)


if __name__ == '__main__': unittest.main()
