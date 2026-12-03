"""Leitura das páginas oficiais: endereço, redirecionamento e extração, sem rede."""
import ast
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from fontes import buscar, contem_trecho, extrair, url_oficial

URL='https://www.gov.br/pt-br/servicos/emitir-certidao-de-exemplo'
HTML=(ROOT/'tests/fixtures/servico.html').read_text(encoding='utf-8')


def falso(respostas):
    """Transporte de teste: {url: (status, cabeçalhos, corpo)}; registra o que foi pedido."""
    pedidos=[]
    def transporte(url,timeout):
        pedidos.append(url)
        if url not in respostas:
            raise OSError('sem resposta')
        return respostas[url]
    transporte.pedidos=pedidos
    return transporte


class EnderecoTests(unittest.TestCase):
    def test_so_https_em_govbr(self):
        for url in ['https://www.gov.br/x','https://gov.br/x','https://servicos.mte.gov.br/x','https://www.gov.br:443/x']:
            with self.subTest(url=url):self.assertTrue(url_oficial(url))
        for url in ['http://www.gov.br/x','https://gov.br.exemplo.com/x','https://exemplogov.br/x',
                    'https://usuario@www.gov.br/x','https://www.gov.br:8443/x','https://www.gov.br:abc/x',
                    'ftp://www.gov.br/x','www.gov.br/x','']:
            with self.subTest(url=url):self.assertFalse(url_oficial(url))


class BuscaTests(unittest.TestCase):
    def test_pagina_direta(self):
        c=buscar(URL,falso({URL:(200,{'Content-Type':'text/html; charset=utf-8'},HTML.encode())}))
        self.assertEqual((c.status,c.erro,c.url_final,c.movida),(200,'',URL,False))
        self.assertIn('certidão',c.html)

    def test_redirecionamento_registrado_salto_a_salto(self):
        novo='https://www.gov.br/pt-br/servicos/certidao'
        t=falso({URL:(301,{'Location':'/pt-br/servicos/certidao'},b''),novo:(200,{},HTML.encode())})
        c=buscar(URL,t)
        self.assertEqual(c.saltos,[(URL,301),(novo,200)])
        self.assertEqual((c.url_final,c.status,c.movida),(novo,200,True))

    def test_destino_fora_do_govbr_nao_e_aberto(self):
        fora='https://exemplo.com/certidao'
        t=falso({URL:(302,{'Location':fora},b''),fora:(200,{},b'conteudo de terceiros')})
        c=buscar(URL,t)
        self.assertEqual((c.erro,c.destino_recusado,c.html),('redirecionamento_fora_do_govbr',fora,''))
        self.assertEqual(t.pedidos,[URL])

    def test_destino_http_nao_e_aberto(self):
        t=falso({URL:(301,{'Location':'http://www.gov.br/pt-br/servicos/certidao'},b'')})
        self.assertEqual(buscar(URL,t).erro,'redirecionamento_fora_do_govbr')

    def test_circulo_de_redirecionamentos_termina(self):
        c=buscar(URL,falso({URL:(302,{'Location':URL},b'')}))
        self.assertEqual(c.erro,'redirecionamentos_demais')
        self.assertEqual(c.html,'')

    def test_404_e_falha_de_rede(self):
        c=buscar(URL,falso({URL:(404,{},b'<html>nao encontrado</html>')}))
        self.assertEqual((c.status,c.erro),(404,''))
        c=buscar(URL,falso({}))
        self.assertEqual(c.status,0)
        self.assertTrue(c.erro.startswith('rede'))

    def test_endereco_nao_oficial_nem_sai(self):
        t=falso({})
        self.assertEqual(buscar('https://exemplo.com/',t).erro,'url_nao_oficial')
        self.assertEqual(t.pedidos,[])

    def test_resposta_grande_demais(self):
        c=buscar(URL,falso({URL:(200,{},b'x'*3_000_001)}))
        self.assertEqual((c.erro,c.html),('grande_demais',''))


class ExtracaoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p=extrair(HTML,URL)

    def test_le_so_o_conteudo_principal(self):
        self.assertEqual(self.p.raiz,'content')
        self.assertEqual(self.p.titulo,'Emitir certidão de exemplo')
        for fora in ['Início','rastreio','Rodapé','licença','Whatsapp']:
            with self.subTest(fora=fora):self.assertNotIn(fora,self.p.texto)

    def test_campos_que_mudam_todo_dia_ficam_fora(self):
        for fora in ['4.7','183193','atualizados diariamente','Última Modificação','RECOMENDADOS','Outro serviço']:
            with self.subTest(fora=fora):self.assertNotIn(fora,self.p.texto)
        self.assertEqual(self.p.modificada_em,'2026-08-06')

    def test_secoes_e_frases_inteiras(self):
        self.assertEqual([s['titulo'] for s in self.p.secoes if s['titulo']],['O que é?','Quem pode utilizar este serviço?'])
        self.assertIn('você precisa ter uma conta nível prata ou ouro.',self.p.texto)
        self.assertIn('A versão em papel não é mais emitida.',self.p.texto)

    def test_imagem_entra_pelo_texto_alternativo(self):
        self.assertIn('[imagem: Tela do pedido com o botão Emitir]',self.p.texto)

    def test_texto_escondido_e_descartado_e_contado(self):
        self.assertNotIn('escondido',self.p.texto)
        self.assertEqual(self.p.ocultos,1)

    def test_enderecos_normalizados(self):
        from fontes import normalizar_url
        self.assertEqual(normalizar_url('https://www.gov.br/../../receitafederal/x'),'https://www.gov.br/receitafederal/x')
        self.assertEqual(normalizar_url('http://assinador.iti.br'),'http://assinador.iti.br/')
        self.assertEqual(normalizar_url('https://WWW.gov.br/a/./b/'),'https://www.gov.br/a/b/')
        self.assertEqual(normalizar_url('mailto:x@gov.br'),'mailto:x@gov.br')

    def test_links_absolutos_sem_os_da_propria_pagina(self):
        self.assertIn(('Iniciar','https://servicos.exemplo.gov.br/certidao'),self.p.links)
        self.assertIn(('canal de atendimento','https://www.gov.br/pt-br/servicos/atendimento-de-exemplo'),self.p.links)
        self.assertFalse([u for _,u in self.p.links if u.startswith(URL)])

    def test_ruido_nao_muda_o_hash(self):
        ruido=HTML.replace('183193','184020').replace('4.7','4.6').replace('06/08/2026','01/12/2026')
        ruido=ruido.replace('<p>Para utilizar','<p   class="novo">\n\n   Para utilizar')
        outra=extrair(ruido,URL)
        self.assertEqual(outra.texto_sha256,self.p.texto_sha256)
        self.assertEqual(outra.modificada_em,'2026-12-01')

    def test_requisito_alterado_muda_o_hash(self):
        outra=extrair(HTML.replace('<strong>prata</strong> ou <strong>ouro</strong>','<strong>ouro</strong>'),URL)
        self.assertNotEqual(outra.texto_sha256,self.p.texto_sha256)

    def test_link_trocado_muda_o_hash_mesmo_com_texto_igual(self):
        outra=extrair(HTML.replace('servicos.exemplo.gov.br/certidao','servicos.exemplo.gov.br/novo'),URL)
        self.assertEqual(outra.texto,self.p.texto)
        self.assertNotEqual(outra.texto_sha256,self.p.texto_sha256)

    def test_sem_raiz_conhecida_cai_para_main_e_avisa(self):
        outra=extrair(HTML.replace('id="content"','id="outro"'),URL)
        self.assertEqual(outra.raiz,'main-content')
        self.assertIn('prata ou ouro',outra.texto)

    def test_html_quebrado_nao_derruba(self):
        p=extrair('<div id="content"><p>Primeiro parágrafo<li>item sem fechar</div></span><p>fora',URL)
        self.assertEqual(p.texto,'Primeiro parágrafo\nitem sem fechar')
        self.assertEqual(extrair('',URL).texto,'')


class TrechoTests(unittest.TestCase):
    def test_palavra_por_palavra_ignorando_espacos(self):
        texto=extrair(HTML,URL).texto
        self.assertTrue(contem_trecho(texto,'você precisa ter uma   conta nível\nprata ou ouro'))
        self.assertFalse(contem_trecho(texto,'você precisa ter uma conta nível ouro'))
        self.assertFalse(contem_trecho(texto,'Você precisa ter uma conta nível prata ou ouro'.upper()))

    def test_trecho_curto_nao_vale(self):
        self.assertFalse(contem_trecho(extrair(HTML,URL).texto,'prata ou ouro'))


class IsolamentoTests(unittest.TestCase):
    """A resposta ao cidadão não importa nada que acesse a rede ou a manutenção."""
    PROIBIDOS={'fontes','evidencias','manutencao','fila','servidor_revisao','verificacao','agente_fontes','urllib.request','urllib.error','socket','http.client','ssl'}

    def importados(self,arquivo,vistos=None):
        vistos=vistos if vistos is not None else set()
        arvore=ast.parse((ROOT/'src'/arquivo).read_text(encoding='utf-8'))
        nomes=set()
        for no in ast.walk(arvore):
            if isinstance(no,ast.Import):nomes|={a.name for a in no.names}
            elif isinstance(no,ast.ImportFrom) and no.module:nomes.add(no.module)
        for nome in list(nomes):
            local=nome+'.py'
            if (ROOT/'src'/local).exists() and local not in vistos:
                vistos.add(local)
                nomes|=self.importados(local,vistos)
        return nomes

    def test_caminho_da_resposta_sem_rede(self):
        for arquivo in ['assistente.py','sistema.py','servidor_web.py','avaliar.py']:
            with self.subTest(arquivo=arquivo):
                self.assertFalse(self.importados(arquivo)&self.PROIBIDOS)

    def test_o_teste_enxerga_o_que_deve_barrar(self):
        self.assertIn('urllib.request',self.importados('manutencao.py'))


if __name__=='__main__':unittest.main()
