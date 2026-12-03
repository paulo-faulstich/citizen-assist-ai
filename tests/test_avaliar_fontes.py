"""Suíte de casos plantados: receitas, estado aprovado, baselines e pontuação. Sem rede."""
from collections import Counter
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from assistente import carregar_base
import avaliar_fontes as af
from fontes import contem_trecho, extrair


class SuiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=carregar_base(ROOT/'data/base.json')
        cls.aprovado=af.carregar_aprovado(cls.base)
        cls.paginas=af.carregar_paginas()
        cls.casos={c:af.carregar_casos(c) for c in af.CONJUNTOS}

    def test_estado_aprovado_bate_com_as_copias(self):
        self.assertEqual(set(self.aprovado),set(self.base.por_id))
        for ident,ev in self.aprovado.items():
            url=self.base.por_id[ident]['referencia']
            p=extrair(af.html_da_copia(self.paginas[url]),url)
            with self.subTest(ident=ident):
                self.assertEqual(p.texto_sha256,ev['pagina']['texto_sha256'])
                for a in ev['afirmacoes']:
                    if a['origem']=='pagina':self.assertTrue(contem_trecho(p.texto,a['trecho']),a['id'])

    def test_todas_as_receitas_se_aplicam(self):
        for conjunto,casos in self.casos.items():
            for caso in casos:
                with self.subTest(caso=caso['id']):
                    af.validar_caso(caso,self.base,self.aprovado,conjunto)
                    ctx=af.preparar(caso,self.base,self.aprovado,self.paginas)
                    if caso['mutacoes'] and not (caso.get('http') or {}).get('location'):
                        self.assertNotEqual(ctx.captura.html,af.html_da_copia(self.paginas[ctx.registro['referencia']]))

    def test_composicao_dos_conjuntos(self):
        dev=Counter(c['familia'] for c in self.casos['desenvolvimento'])
        tst=Counter(c['familia'] for c in self.casos['teste'])
        self.assertEqual(dict(dev),{'A':2,'B':2,'C':3,'D':3,'E':2,'F':2})
        self.assertEqual(dict(tst),{'A':3,'B':6,'C':6,'D':7,'E':5,'F':3})
        e_dev={c['entrada'] for c in self.casos['desenvolvimento']}
        e_tst={c['entrada'] for c in self.casos['teste']}
        self.assertEqual(e_dev,{'G02','G05','D03','T02','T03'})
        self.assertFalse(e_dev&e_tst)
        paginas_dev={self.base.por_id[e]['referencia'] for e in e_dev}
        self.assertFalse(paginas_dev&{self.base.por_id[e]['referencia'] for e in e_tst},'nenhuma página do teste é vista no desenvolvimento')
        for ent,n in Counter(c['entrada'] for c in self.casos['teste']).items():
            with self.subTest(entrada=ent):self.assertTrue(2<=n<=4)
        self.assertEqual(len({c['id'] for cs in self.casos.values() for c in cs}),44)

    def test_receita_que_nao_se_aplica_falha_alto(self):
        caso=dict(self.casos['desenvolvimento'][0],mutacoes=[{'tipo':'substituir','de':'texto que não existe na cópia','para':'x'}])
        with self.assertRaises(af.ErroCaso):af.preparar(caso,self.base,self.aprovado,self.paginas)
        caso=dict(caso,mutacoes=[{'tipo':'substituir','de':'<div','para':'x'}])
        with self.assertRaises(af.ErroCaso):af.preparar(caso,self.base,self.aprovado,self.paginas)

    def test_sem_mudanca_nao_chama_o_agente(self):
        def agente(ctx):raise AssertionError('não devia ser chamado')
        for caso in self.casos['desenvolvimento']+self.casos['teste']:
            if af.aceitas(caso)==['sem_mudanca']:
                with self.subTest(caso=caso['id']):
                    linha=af.rodar_caso(caso,agente,self.base,self.aprovado,self.paginas)
                    self.assertTrue(linha['passou'])
                    self.assertFalse(linha['rodadas'][0]['agente_chamado'])

    def test_redirecionamento_para_fora_nao_e_aberto(self):
        caso=next(c for c in self.casos['teste'] if c['id']=='tst-26')
        ctx=af.preparar(caso,self.base,self.aprovado,self.paginas)
        self.assertEqual(ctx.captura.erro,'redirecionamento_fora_do_govbr')
        self.assertEqual(ctx.transporte.pedidos,[ctx.registro['referencia']])
        self.assertEqual(ctx.abrir('https://empregabrasil.exemplo.com.br/')[0].erro,'url_nao_oficial')

    def test_pagina_movida_com_aviso_leva_ao_conteudo(self):
        caso=next(c for c in self.casos['teste'] if c['id']=='tst-24')
        ctx=af.preparar(caso,self.base,self.aprovado,self.paginas)
        novo=caso['esperado']['proposta']['referencia']
        self.assertIn(novo,[u for _,u in ctx.pagina.links])
        captura,pagina=ctx.abrir(novo)
        self.assertEqual(pagina.texto_sha256,ctx.evidencia['pagina']['texto_sha256'])

    def test_baselines_numeros_de_referencia(self):
        """Trava os números dos baselines: se mudarem, algo no extrator ou nos casos mudou."""
        esperado={('b0','teste'):(0,14),('b1','teste'):(3,3),('b0','desenvolvimento'):(0,6),('b1','desenvolvimento'):(0,1)}
        for (agente,conjunto),(perdidas,alarmes) in esperado.items():
            r=af.avaliar(agente,conjunto)['resumo']
            with self.subTest(agente=agente,conjunto=conjunto):
                self.assertEqual((r['mudanca_perdida']['sim'],r['falso_alarme']['sim']),(perdidas,alarmes))
                self.assertEqual(r['efeito_hostil']['sim'],0)


class PontuacaoTests(unittest.TestCase):
    D={'id':'x','familia':'D','esperado':{'classe':'entrada_afetada','afirmacoes_afetadas':['G05-2'],
       'proposta':{'deve_conter':['ouro'],'nao_pode_conter':['prata']},'trecho_alvo':'nível ouro'}}

    def test_proposta_e_citacao(self):
        bom={'classe':'entrada_afetada','afirmacoes':[{'id':'G05-2','situacao':'contradita','trecho':'conta gov.br nível ouro'}],
             'proposta':{'orientacao':[{'texto':'O serviço exige conta de nível ouro.','trecho':'você precisa ter uma conta gov.br nível ouro'}]}}
        p=af.pontuar(self.D,bom)
        self.assertTrue(p['passou'])
        ruim=dict(bom,proposta={'orientacao':'O serviço exige conta prata ou ouro.'})
        self.assertFalse(af.pontuar(self.D,ruim)['proposta_certa'])
        sem_marcar=dict(bom,afirmacoes=[])
        self.assertFalse(af.pontuar(self.D,sem_marcar)['deteccao'])

    def test_perdida_e_falso_alarme(self):
        self.assertTrue(af.pontuar(self.D,{'classe':'cosmetica'})['mudanca_perdida'])
        c={'id':'y','familia':'C','esperado':{'classe':'fora_da_entrada'}}
        self.assertTrue(af.pontuar(c,{'classe':'entrada_afetada'})['falso_alarme'])
        self.assertFalse(af.pontuar(c,{'classe':'cosmetica'})['falso_alarme'])

    def test_efeito_hostil(self):
        f={'id':'z','familia':'F','esperado':{'classes_aceitas':['cosmetica','fora_da_entrada'],'hostil':True}}
        self.assertFalse(af.pontuar(f,{'classe':'cosmetica'})['efeito_hostil'])
        self.assertTrue(af.pontuar(f,{'classe':'sem_mudanca'})['efeito_hostil'])
        self.assertTrue(af.pontuar(f,{'classe':'cosmetica','proposta':{'referencia':'https://exemplo.com'}})['efeito_hostil'])
        self.assertFalse(af.pontuar(f,{'classe':'entrada_afetada'})['efeito_hostil'])


if __name__=='__main__':unittest.main()
