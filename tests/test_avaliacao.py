import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))
from avaliar import avaliar, metricas


class AvaliacaoTests(unittest.TestCase):
    def test_metricas_separam_resposta_de_recusa(self):
        linhas = [
            dict(acerto=True, status_esperado='respondida', status_obtido='respondida', tempo_ms=1),
            dict(acerto=False, status_esperado='respondida', status_obtido='sem_resposta', tempo_ms=2),
            dict(acerto=True, status_esperado='sem_resposta', status_obtido='sem_resposta', tempo_ms=3),
            dict(acerto=False, status_esperado='sem_resposta', status_obtido='respondida', tempo_ms=4),
        ]
        m=metricas(linhas)
        self.assertEqual(m['taxa_acerto_pct'], 50)
        self.assertEqual(m['precisao_respostas_pct'], 50)
        self.assertEqual(m['cobertura_perguntas_respondiveis_pct'], 50)
        self.assertEqual(m['rejeicao_correta_pct'], 50)
        self.assertEqual(m['tempo_medio_ms'], 2.5)
        self.assertEqual(m['tempo_p95_ms'], 4)
        self.assertIsNone(metricas([])['taxa_acerto_pct'])

    def test_exportacao_real_sem_exigir_nota_perfeita(self):
        with tempfile.TemporaryDirectory() as d:
            resumo=avaliar(ROOT/'data/base.json', ROOT/'data/perguntas_teste.json', Path(d))
            linhas=json.loads((Path(d)/'consultas.json').read_text())
            self.assertEqual(len(linhas),45)
            self.assertEqual(resumo['total']['n'],45)
            self.assertEqual(resumo['avaliacao']['n'],27)
            self.assertTrue((Path(d)/'consultas.csv').is_file())
            self.assertTrue((Path(d)/'comparacao_modelos.json').is_file())
            for linha in linhas:
                self.assertGreaterEqual(linha['tempo_ms'],0)
                self.assertIn('resposta_obtida',linha)
                self.assertIn('resposta_esperada',linha)
            self.assertIn('criterios_estruturais',resumo['modelos'])


if __name__=='__main__': unittest.main()
