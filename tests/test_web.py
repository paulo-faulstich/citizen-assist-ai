"""Integração HTTP real em loopback; não publica o protótipo na rede."""
from contextlib import contextmanager
from http.client import HTTPConnection
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from assistente import carregar_base
from servidor_web import criar_servidor


class WebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=criar_servidor(carregar_base(ROOT/'data/base.json'),porta=0)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()
        cls.porta=cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.thread.join(timeout=2)

    def pedir(self,method,path,body=None,headers=None):
        c=HTTPConnection('127.0.0.1',self.porta,timeout=3)
        h={'Content-Type':'application/json',**(headers or {})}
        c.request(method,path,body=body,headers=h)
        r=c.getresponse();data=r.read();c.close()
        return r.status,dict(r.getheaders()),data

    def post(self,value):
        code,h,raw=self.pedir('POST','/api/consulta',json.dumps(value))
        return code,json.loads(raw)

    def test_base_navegavel(self):
        code,h,raw=self.pedir('GET','/api/base')
        d=json.loads(raw)
        self.assertEqual(code,200)
        self.assertEqual(len(d['temas']),3)
        self.assertEqual(len(d['orientacoes']),15)
        self.assertEqual(h['Cache-Control'],'no-store')
        self.assertIn("default-src 'self'",h['Content-Security-Policy'])

    def test_pagina_e_recursos_acessiveis(self):
        for path,tipo in [('/', 'text/html'),('/style.css','text/css'),
                          ('/app.js','text/javascript'),('/favicon.svg','image/svg+xml'),
                          ('/en.json','application/json')]:
            with self.subTest(path=path):
                code,headers,body=self.pedir('GET',path)
                self.assertEqual(code,200)
                self.assertTrue(headers['Content-Type'].startswith(tipo))
                self.assertGreater(len(body),100)

    def test_traducao_en_cobre_base_e_mensagens(self):
        code,h,raw=self.pedir('GET','/en.json')
        en=json.loads(raw)
        base=json.loads((ROOT/'data/base.json').read_text(encoding='utf-8'))
        self.assertEqual(set(en['registros']),{r['id'] for r in base['registros']})
        for ident,texto in en['registros'].items():
            with self.subTest(id=ident):
                self.assertEqual(set(texto),{'titulo','orientacao','aviso'})
                self.assertTrue(all(isinstance(v,str) and v.strip() for v in texto.values()))
        self.assertEqual(set(en['temas']),{t['id'] for t in base['temas']})
        self.assertEqual(set(en['subtemas']),{s for t in base['temas'] for s in t['subtemas']})
        # Toda mensagem de estado que o motor emite tem tradução de exibição.
        fonte=(ROOT/'src/assistente.py').read_text(encoding='utf-8')
        for mensagem in en['mensagens']:
            self.assertIn(mensagem,fonte)
        for chave in ['invalida','privacidade','sem_resposta']:
            self.assertIn('titulo_'+chave,en['ui'])

    def test_paridade_com_os_45_casos_originais(self):
        for caso in json.loads((ROOT/'data/perguntas_teste.json').read_text()):
            with self.subTest(id=caso['id']):
                code,r=self.post({'pergunta':caso['pergunta']})
                self.assertEqual(code,200)
                self.assertEqual(r['status'],caso['status_esperado'])
                ident=r['registros'][0]['id'] if r['status']=='respondida' else None
                self.assertEqual(ident,caso['id_esperado'])

    def test_registro_e_dois_formatos(self):
        code,r=self.post({'id':'D03'})
        self.assertEqual(code,200)
        self.assertEqual(r['registros'][0]['id'],'D03')
        self.assertIn('https://www.gov.br/',r['registros'][0]['referencia'])
        self.assertIn('A',r['formatos']);self.assertIn('B',r['formatos'])
        self.assertEqual(self.post({'id':'inexistente'})[0],404)

    def test_privacidade_sem_eco(self):
        code,r=self.post({'pergunta':'Meu CPF é 123.456.789-00'})
        self.assertEqual(r['status'],'privacidade')
        self.assertNotIn('123.456.789-00',json.dumps(r))

    def test_json_e_payload_invalidos(self):
        for payload in ['{','[]','null','{}','{"pergunta":42}','{"pergunta":"cpf","id":"D03"}']:
            with self.subTest(payload=payload):
                code,h,raw=self.pedir('POST','/api/consulta',payload)
                self.assertEqual(code,400)
                self.assertIn('erro',json.loads(raw))
        self.assertEqual(self.pedir('POST','/api/consulta','x'*8193)[0],413)
        self.assertEqual(self.pedir('POST','/api/consulta','texto',{'Content-Type':'text/plain'})[0],415)

    def test_host_origin_e_arquivos_privados(self):
        self.assertEqual(self.pedir('GET','/api/base',headers={'Host':'evil.example'})[0],403)
        self.assertEqual(self.pedir('POST','/api/consulta','{"id":"D03"}',{'Origin':'https://evil.example'})[0],403)
        for path in ['/data/base.json','/.git/config','/../data/base.json','/src/assistente.py']:
            self.assertEqual(self.pedir('GET',path)[0],404)

    def test_cli_ajuda_e_porta_ocupada(self):
        ajuda=subprocess.run([sys.executable,str(ROOT/'src/sistema.py'),'--help'],text=True,capture_output=True)
        self.assertIn('--web',ajuda.stdout)
        with tempfile.TemporaryDirectory() as pasta:
            r=subprocess.run([sys.executable,str(ROOT/'src/sistema.py'),'--web','--porta',str(self.porta)],
                             text=True,capture_output=True,timeout=3,cwd=pasta)
        self.assertEqual(r.returncode,2)
        self.assertIn('porta',r.stderr.casefold())
        self.assertNotIn('Traceback',r.stderr)


if __name__=='__main__':unittest.main()
