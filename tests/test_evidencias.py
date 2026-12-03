"""Arquivo de evidências e comando de captura, sem rede."""
import copy
from datetime import date, timedelta
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from assistente import carregar_base
from evidencias import (ErroEvidencias, afirmacoes_da_entrada, carregar_evidencias, frases,
                        sha_entrada, situacao, trechos_ausentes, validar)
from fontes import extrair
import manutencao

HTML=(ROOT/'tests/fixtures/servico.html').read_text(encoding='utf-8')
TRECHO='você precisa ter uma conta nível prata ou ouro'


def evidencia(base,ident,pagina=None):
    """Evidência válida para uma entrada real, com trechos de página de teste."""
    r=base.por_id[ident]
    lista=afirmacoes_da_entrada(r)
    for a in lista:
        a['origem']='pagina' if a['campo']=='orientacao' else 'projeto'
        a['trecho']=TRECHO if a['origem']=='pagina' else None
    return {'entrada_sha256':sha_entrada(r),
            'pagina':{'url':r['referencia'],'capturada_em':'2026-12-01',
                      'texto_sha256':pagina.texto_sha256 if pagina else 'a'*64},
            'afirmacoes':lista,'aprovado_por':'Pessoa de Teste','aprovado_em':'2026-12-01'}


class EvidenciasTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=carregar_base(ROOT/'data/base.json')

    def setUp(self):
        self.dados={'versao':1,'entradas':{'G05':evidencia(self.base,'G05')}}

    def recusa(self,mudar):
        dados=copy.deepcopy(self.dados)
        mudar(dados['entradas']['G05'])
        with self.assertRaises(ErroEvidencias):validar(dados,self.base)

    def test_valida(self):
        self.assertEqual(list(validar(self.dados,self.base)),['G05'])

    def test_toda_entrada_da_base_se_divide_e_se_recompoe(self):
        for r in self.base.registros:
            for campo in ['orientacao','aviso']:
                with self.subTest(id=r['id'],campo=campo):
                    self.assertEqual(' '.join(frases(r[campo])),r[campo])
            self.assertGreaterEqual(len(afirmacoes_da_entrada(r)),2)

    def test_arquivo_ausente_e_estado_inicial(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(carregar_evidencias(Path(d)/'nao_existe.json',self.base),{})
            p=Path(d)/'e.json';p.write_text('{quebrado')
            with self.assertRaises(ErroEvidencias):carregar_evidencias(p,self.base)
        self.assertEqual(set(situacao({},self.base).values()),{'sem_evidencia'})

    def test_estrutura(self):
        for dados in [[],{'versao':2,'entradas':{}},{'versao':1},{'versao':1,'entradas':{'Z99':{}}}]:
            with self.subTest(dados=dados),self.assertRaises(ErroEvidencias):validar(dados,self.base)

    def test_afirmacao_da_pagina_exige_trecho(self):
        self.recusa(lambda e:e['afirmacoes'][0].update(trecho=None))
        self.recusa(lambda e:e['afirmacoes'][0].update(trecho='prata ou ouro'))
        self.recusa(lambda e:e['afirmacoes'][0].update(origem='modelo'))

    def test_aviso_do_projeto_nao_leva_trecho(self):
        self.recusa(lambda e:e['afirmacoes'][-1].update(trecho=TRECHO))

    def test_nenhuma_frase_da_entrada_fica_de_fora(self):
        self.recusa(lambda e:e['afirmacoes'].pop(0))
        self.recusa(lambda e:e['afirmacoes'][0].update(texto='Outra frase.'))

    def test_ids_das_afirmacoes(self):
        self.recusa(lambda e:e['afirmacoes'][1].update(id=e['afirmacoes'][0]['id']))
        self.recusa(lambda e:e['afirmacoes'][0].update(id='D01-1'))

    def test_pagina_oficial_e_a_referencia_da_entrada(self):
        self.recusa(lambda e:e['pagina'].update(url='https://exemplo.com/assinatura'))
        self.recusa(lambda e:e['pagina'].update(url='https://www.gov.br/outra-pagina'))
        self.recusa(lambda e:e['pagina'].update(texto_sha256='abc'))

    def test_datas_e_aprovador(self):
        amanha=(date.today()+timedelta(days=1)).isoformat()
        self.recusa(lambda e:e['pagina'].update(capturada_em=amanha))
        self.recusa(lambda e:e.update(aprovado_em='2026-11-30'))
        self.recusa(lambda e:e.update(aprovado_em='ontem'))
        self.recusa(lambda e:e.update(aprovado_por='  '))

    def test_entrada_alterada_depois_da_aprovacao(self):
        dados=copy.deepcopy(self.dados)
        dados['entradas']['G05']['entrada_sha256']='b'*64
        entradas=validar(dados,self.base)
        estado=situacao(entradas,self.base)
        self.assertEqual((estado['G05'],estado['G01']),('entrada_mudou','sem_evidencia'))
        self.assertEqual(situacao(validar(self.dados,self.base),self.base)['G05'],'em_dia')

    def test_hash_da_entrada_segue_o_que_o_cidadao_le(self):
        r=dict(self.base.por_id['G05'])
        antes=sha_entrada(r)
        r['verificado_em']='2026-12-01';r['perguntas']=['outra']
        self.assertEqual(sha_entrada(r),antes)
        for campo in ['orientacao','aviso','fonte','referencia']:
            with self.subTest(campo=campo):self.assertNotEqual(sha_entrada({**r,campo:r[campo]+' x'}),antes)

    def test_trechos_ausentes(self):
        ev=self.dados['entradas']['G05']
        texto=extrair(HTML,'https://www.gov.br/x').texto
        self.assertEqual(trechos_ausentes(ev,texto),[])
        mudado=extrair(HTML.replace('<strong>prata</strong> ou ',''),'https://www.gov.br/x').texto
        self.assertEqual(trechos_ausentes(ev,mudado),[a['id'] for a in ev['afirmacoes'] if a['origem']=='pagina'])


class CapturaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=carregar_base(ROOT/'data/base.json')

    def rodar(self,respostas,evidencias=None,ids=None):
        pedidos=[]
        def transporte(url,timeout):
            pedidos.append(url)
            if url not in respostas:raise OSError('sem resposta')
            return respostas[url]
        with tempfile.TemporaryDirectory() as d:
            resumo=manutencao.capturar(self.base,evidencias or {},Path(d),ids,transporte,pausa=0)
            arquivos=sorted(p.name for p in Path(d).iterdir())
        return resumo,pedidos,arquivos

    def test_quinze_entradas_catorze_paginas(self):
        respostas={r['referencia']:(200,{},HTML.encode()) for r in self.base.registros}
        resumo,pedidos,arquivos=self.rodar(respostas)
        self.assertEqual(len(resumo['entradas']),15)
        self.assertEqual(len(pedidos),14)
        self.assertEqual({l['comparacao'] for l in resumo['entradas']},{'sem_copia'})
        t=[l for l in resumo['entradas'] if l['id'] in {'T02','T03'}]
        self.assertEqual(t[0]['texto_sha256'],t[1]['texto_sha256'])
        self.assertEqual(t[1]['arquivo'],'T02')
        self.assertIn('resumo.json',arquivos)
        self.assertNotIn('T03.html',arquivos)

    def test_compara_com_a_copia_aprovada(self):
        url=self.base.por_id['G05']['referencia']
        ev={'G05':evidencia(self.base,'G05',extrair(HTML,url))}
        resumo,_,_=self.rodar({url:(200,{},HTML.encode())},ev,{'G05'})
        self.assertEqual((resumo['entradas'][0]['comparacao'],resumo['entradas'][0]['trechos_ausentes']),('igual',[]))
        mudado=HTML.replace('<strong>prata</strong> ou ','')
        resumo,_,_=self.rodar({url:(200,{},mudado.encode())},ev,{'G05'})
        linha=resumo['entradas'][0]
        self.assertEqual(linha['comparacao'],'diferente')
        self.assertTrue(linha['trechos_ausentes'])

    def test_pagina_fora_do_ar_nao_vira_sem_mudanca(self):
        url=self.base.por_id['D03']['referencia']
        for resposta in [{url:(404,{},b'nao encontrado')},{},{url:(302,{'Location':'https://exemplo.com/'},b'')}]:
            resumo,_,_=self.rodar(resposta,None,{'D03'})
            with self.subTest(resposta=resposta):
                self.assertEqual(resumo['entradas'][0]['comparacao'],'sem_pagina')

    def test_capturar_nao_toca_na_base(self):
        antes=(ROOT/'data/base.json').read_bytes()
        respostas={r['referencia']:(200,{},HTML.encode()) for r in self.base.registros}
        resumo,_,_=self.rodar(respostas)
        saida=io.StringIO();manutencao.imprimir(resumo,saida)
        self.assertEqual(len(saida.getvalue().splitlines()),16)
        self.assertEqual((ROOT/'data/base.json').read_bytes(),antes)


if __name__=='__main__':unittest.main()
