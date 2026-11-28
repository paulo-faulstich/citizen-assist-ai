"""Casos adversariais descobertos na revisão, separados dos 45 originais."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from assistente import ErroBase, carregar_base, consultar


class RevisaoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=carregar_base(ROOT/'data/base.json')

    def test_privacidade_pontuacao(self):
        for q in ['Minha senha: recuperar','Senha: segredo','Senha=segredo','Meu código: 123456']:
            with self.subTest(q=q):
                self.assertEqual(consultar(self.base,q).status,'privacidade')

    def test_acao_nao_pode_ser_descartada(self):
        for q in ['Como cancelar a assinatura eletrônica de um documento digital pelo GOV.BR?',
                  'Como invalidar assinatura eletrônica de documento digital pelo GOV.BR?']:
            with self.subTest(q=q):
                self.assertEqual(consultar(self.base,q).status,'sem_resposta')

    def test_porta_invalida_na_referencia(self):
        dados=json.loads((ROOT/'data/base.json').read_text())
        with tempfile.TemporaryDirectory() as d:
            for url in ['https://www.gov.br:abc/fonte','https://www.gov.br:999999/fonte']:
                dados['registros'][0]['referencia']=url
                p=Path(d)/'base.json';p.write_text(json.dumps(dados))
                with self.subTest(url=url),self.assertRaises(ErroBase):carregar_base(p)

    def test_opcao_numerica_enorme_sem_traceback(self):
        p=subprocess.run([sys.executable,str(ROOT/'src/sistema.py')],
                         input='1\n'+'9'*5000+'\n0\n',text=True,capture_output=True,timeout=5)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertIn('Opção inválida',p.stdout)


if __name__=='__main__':unittest.main()
