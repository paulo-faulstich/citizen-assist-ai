"""Tela de revisão em loopback: leitura, decisão pelo mesmo portão e proteções de origem."""
from http.client import HTTPConnection
import json
from pathlib import Path
import sys
import threading
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
sys.path.insert(0,str(ROOT/'tests'))
import fila
from servidor_revisao import criar_servidor
import servidor_web
from test_fila import Base


class TelaTests(Base):
    def setUp(self):
        super().setUp()
        self.server=criar_servidor(self.repo,'Revisor da Tela',porta=0)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.porta=self.server.server_address[1]
        self.origem=f'http://127.0.0.1:{self.porta}'

    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join(timeout=2)
        super().tearDown()

    def pedir(self,method,path,body=None,headers=None):
        c=HTTPConnection('127.0.0.1',self.porta,timeout=3)
        c.request(method,path,body=json.dumps(body) if body is not None else None,
                  headers={'Content-Type':'application/json',**(headers or {})})
        r=c.getresponse();dados=r.read();c.close()
        return r.status,dados

    def decidir(self,corpo,origem=True):
        return self.pedir('POST','/api/decisao',corpo,{'Origin':self.origem} if origem else {})

    def test_pagina_e_recursos(self):
        for caminho in ['/','/revisao.css','/revisao.js','/favicon.svg']:
            with self.subTest(caminho=caminho):
                codigo,corpo=self.pedir('GET',caminho)
                self.assertEqual(codigo,200);self.assertGreater(len(corpo),100)
        self.assertEqual(self.pedir('GET','/style.css')[0],404)

    def test_estado_e_detalhe(self):
        caminho=self.item()
        codigo,corpo=self.pedir('GET','/api/estado');e=json.loads(corpo)
        self.assertEqual((codigo,e['revisor'],len(e['entradas'])),(200,'Revisor da Tela',15))
        self.assertEqual([i['id_item'] for i in e['fila']],[caminho.stem])
        self.assertEqual(e['fila'][0]['estado'],'pronto')
        codigo,corpo=self.pedir('GET','/api/item?id='+caminho.stem);d=json.loads(corpo)
        self.assertEqual((codigo,d['entrada'],d['classe']),(200,'G05','primeira_verificacao'))
        self.assertEqual([a['origem'] for a in d['afirmacoes']],['pagina','pagina','projeto'])
        for ruim in ['G05','../data/base','x'*80,caminho.stem+'-9']:
            with self.subTest(ruim=ruim):self.assertEqual(self.pedir('GET','/api/item?id='+ruim)[0],404)

    def test_ingles_de_exibicao(self):
        caminho=self.item()
        e=json.loads(self.pedir('GET','/api/estado')[1])
        d=json.loads(self.pedir('GET','/api/item?id='+caminho.stem)[1])
        self.assertEqual(e['fila'][0]['titulo_en'],'Sign a document with GOV.BR')
        self.assertEqual(d['titulo_en'],'Sign a document with GOV.BR')
        codigo,corpo=self.pedir('GET','/traducoes.json')
        textos=json.loads(corpo)['textos']
        self.assertEqual(codigo,200)
        # Toda frase da base tem tradução de exibição; o português segue sendo o verificado.
        from evidencias import frases
        base=json.loads((ROOT/'data/base.json').read_text(encoding='utf-8'))
        for r in base['registros']:
            for campo in ('orientacao','aviso'):
                for f in frases(r[campo]):
                    with self.subTest(frase=f[:40]):self.assertIn(f,textos)

    def test_aprovar_pelo_mesmo_portao_e_com_o_revisor_do_servidor(self):
        caminho=self.item()
        codigo,corpo=self.decidir({'id_item':caminho.stem,'decisao':'aprovar','por':'Outra Pessoa'})
        self.assertEqual(codigo,200,corpo)
        self.assertEqual(json.loads(corpo)['por'],'Revisor da Tela')
        self.assertFalse(caminho.exists())
        linha=json.loads(self.repo.historico.read_text().splitlines()[-1])
        self.assertEqual((linha['decisao'],linha['por']),('aprovado','Revisor da Tela'))
        self.assertTrue(self.repo.evidencias.exists())

    def test_portao_recusa_pela_tela_tambem(self):
        lista=self.afirmacoes();lista[1]['trecho']='um trecho que não existe na página de jeito nenhum'
        caminho=self.item(afirmacoes=lista)
        antes=self.fotografia()
        codigo,corpo=self.decidir({'id_item':caminho.stem,'decisao':'aprovar'})
        self.assertEqual(codigo,409);self.assertIn('não está na cópia',json.loads(corpo)['erro'])
        self.assertEqual(self.fotografia(),antes);self.assertTrue(caminho.exists())

    def test_rejeitar_exige_motivo(self):
        caminho=self.item()
        self.assertEqual(self.decidir({'id_item':caminho.stem,'decisao':'rejeitar'})[0],409)
        self.assertTrue(caminho.exists())
        self.assertEqual(self.decidir({'id_item':caminho.stem,'decisao':'rejeitar','motivo':'trecho fraco'})[0],200)
        self.assertEqual(json.loads(self.repo.historico.read_text())['motivo'],'trecho fraco')

    def test_escrita_exige_origem_local_e_json(self):
        caminho=self.item()
        corpo={'id_item':caminho.stem,'decisao':'aprovar'}
        self.assertEqual(self.decidir(corpo,origem=False)[0],403)
        self.assertEqual(self.pedir('POST','/api/decisao',corpo,{'Origin':'http://exemplo.com'})[0],403)
        self.assertEqual(self.pedir('POST','/api/decisao',corpo,{'Origin':self.origem,'Content-Type':'text/plain'})[0],415)
        self.assertEqual(self.pedir('GET','/api/estado',headers={'Host':'exemplo.com'})[0],403)
        self.assertEqual(self.decidir({'id_item':caminho.stem,'decisao':'apagar'})[0],400)
        self.assertEqual(self.decidir({'id_item':'../../data/base','decisao':'aprovar'})[0],400)
        self.assertTrue(caminho.exists())

    def test_servidor_do_cidadao_nao_tem_rota_de_decisao(self):
        self.assertNotIn('/api/decisao',open(ROOT/'src/servidor_web.py',encoding='utf-8').read())
        self.assertFalse(any('revisao' in v[0] for v in servidor_web.ARQUIVOS.values()))

    def test_sem_revisor_nao_sobe(self):
        with self.assertRaises(ValueError):criar_servidor(self.repo,'  ')


if __name__=='__main__':unittest.main()
