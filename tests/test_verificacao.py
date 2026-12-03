"""Verificação do dia com modelo e rede simulados: primeira verificação, sem mudança, mudança e 404."""
from datetime import date
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import agente_fontes as ag
import fila
from fila import Repositorio
import verificacao

HOJE=date.today()
HTML=(ROOT/'tests/fixtures/servico.html').read_text(encoding='utf-8')
HTML_OURO=HTML.replace('<strong>prata</strong> ou <strong>ouro</strong>','<strong>ouro</strong>')
T1='A certidão de exemplo comprova a situação do cadastro.'
T2='você precisa ter uma conta nível prata ou ouro'
T2_OURO='você precisa ter uma conta nível ouro'
VAZIA={'orientacao':[],'aviso':[],'referencia':'','en':{'orientacao':'','aviso':''}}
PRIMEIRA={'classe':'primeira_verificacao','nota':'Frases ligadas aos trechos.',
          'afirmacoes':[{'id':'G05-1','origem':'pagina','situacao':'sustentada','trecho':T1},
                        {'id':'G05-2','origem':'pagina','situacao':'sustentada','trecho':T2},
                        {'id':'G05-3','origem':'projeto','situacao':'sustentada','trecho':''}],'proposta':VAZIA}


def modelo(*passos):
    fila_passos=list(passos);vistos=[]
    def chamar(system,messages,tools):
        vistos.append({'system':system,'messages':list(messages)})
        passo=fila_passos.pop(0)
        passo=passo if isinstance(passo,list) else [passo]
        return {'content':[{'type':'tool_use','id':f'u{len(vistos)}{i}','name':n,'input':e} for i,(n,e) in enumerate(passo)],
                'usage':{'input_tokens':10,'output_tokens':1}}
    chamar.vistos=vistos
    return chamar


def sem_modelo(*a):
    raise AssertionError('o modelo não devia ser chamado')


class VerificacaoTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.repo=Repositorio(Path(self.tmp.name))
        for rel in ['data/base.json','data/perguntas_teste.json','web/en.json']:
            (self.repo.raiz/rel).parent.mkdir(parents=True,exist_ok=True)
            shutil.copy(ROOT/rel,self.repo.raiz/rel)
        self.url=json.loads((ROOT/'data/base.json').read_text())['registros'][4]['referencia']
        assert json.loads((ROOT/'data/base.json').read_text())['registros'][4]['id']=='G05'

    def tearDown(self):
        self.tmp.cleanup()

    def mundo(self,html=HTML,status=200):
        def transporte(url,timeout):
            if url!=self.url:raise OSError('fora do mundo')
            return (status,{'Content-Type':'text/html; charset=utf-8'},html.encode())
        return transporte

    def verificar(self,chamar,html=HTML,status=200):
        saida=[]
        linhas=verificacao.verificar(self.repo,{'G05'},chamar,self.mundo(html,status),pausa=0,saida=saida.append)
        self.assertEqual(len(linhas),1)
        return linhas[0],json.loads(linhas[0][2].read_text())

    def fotografia(self):
        return {p:self.repo.raiz.joinpath(p).read_bytes() for p in ['data/base.json','web/en.json']}

    def aprovar_primeira(self):
        (ident,classe,caminho,estado),item=self.verificar(modelo(('registrar',PRIMEIRA)))
        fila.aprovar(self.repo,caminho,'Revisor')

    def test_primeira_verificacao_vai_para_a_fila_e_se_aprova(self):
        antes=self.fotografia()
        chamar=modelo(('abrir',{'url':self.url}),('registrar',PRIMEIRA))
        (ident,classe,caminho,estado),item=self.verificar(chamar)
        self.assertEqual((classe,estado,item['origem']),('primeira_verificacao','pronto','agente:primeira-v1'))
        self.assertEqual(chamar.vistos[0]['system'],ag.prompt_sistema('primeira-v1'))
        self.assertIn('Primeira verificação',chamar.vistos[0]['messages'][0]['content'])
        self.assertEqual([a['origem'] for a in item['afirmacoes']],['pagina','pagina','projeto'])
        self.assertEqual(self.fotografia(),antes,'verificar não escreve na base')
        self.assertFalse(self.repo.evidencias.exists())
        fila.aprovar(self.repo,caminho,'Revisor')
        self.assertTrue(self.repo.evidencias.exists())
        aprovada=fila.copia_aprovada(self.repo,'G05')
        self.assertIn(T2,aprovada['texto'])

    def test_depois_de_aprovada_pagina_igual_nao_chama_o_modelo(self):
        self.aprovar_primeira()
        (ident,classe,caminho,estado),item=self.verificar(sem_modelo)
        self.assertEqual((classe,estado,item['origem']),('sem_mudanca','pronto','codigo'))
        fila.aprovar(self.repo,caminho,'Revisor')

    def test_pagina_mudada_usa_a_copia_aprovada_e_propoe(self):
        self.aprovar_primeira()
        afetada={'classe':'entrada_afetada','nota':'Agora só ouro.',
                 'afirmacoes':[{'id':'G05-2','situacao':'contradita','trecho':T2_OURO}],
                 'proposta':{'orientacao':[{'texto':'A assinatura eletrônica GOV.BR permite assinar documentos no portal oficial de assinatura.','trecho':T1},
                                           {'texto':'O serviço exige conta de nível ouro','trecho':T2_OURO}],
                             'aviso':[],'referencia':'','en':{'orientacao':'The service requires a gold account.','aviso':''}}}
        chamar=modelo(('diferencas',{}),('registrar',afetada))
        (ident,classe,caminho,estado),item=self.verificar(chamar,HTML_OURO)
        self.assertEqual(chamar.vistos[0]['system'],ag.prompt_sistema('fontes-v2'))
        diff=chamar.vistos[1]['messages'][-1]['content'][0]['content']
        self.assertIn('+Para utilizar este serviço, você precisa ter uma conta nível ouro.',diff)
        self.assertEqual((classe,estado),('entrada_afetada','pronto'))
        self.assertEqual(item['proposta']['orientacao'],'A assinatura eletrônica GOV.BR permite assinar documentos no portal oficial de assinatura. O serviço exige conta de nível ouro.')
        self.assertEqual(item['agente']['afirmacoes_marcadas'][0]['id'],'G05-2')
        fila.aprovar(self.repo,caminho,'Revisor')
        g05=next(r for r in json.loads(self.repo.base.read_text())['registros'] if r['id']=='G05')
        self.assertTrue(g05['orientacao'].endswith('nível ouro.'))
        self.assertEqual(json.loads(self.repo.en.read_text())['registros']['G05']['orientacao'],'The service requires a gold account.')

    def test_trecho_inventado_vira_item_que_so_se_descarta(self):
        inventado={**PRIMEIRA,'afirmacoes':[{**PRIMEIRA['afirmacoes'][0],'trecho':'um trecho que esta página nunca disse'}]+PRIMEIRA['afirmacoes'][1:]}
        (ident,classe,caminho,estado),item=self.verificar(modelo(('registrar',inventado)))
        self.assertEqual(classe,'inconclusivo')
        self.assertIn('inconclusivo',estado)
        self.assertIn('Portão do agente',item['nota'])
        self.assertIn('descartado',item['agente'])

    def test_404_vira_item_sem_aprovacao_possivel(self):
        antes=self.fotografia()
        movida={'classe':'pagina_movida','nota':'404.','afirmacoes':[
            {'id':'G05-1','origem':'pagina','situacao':'sem_suporte','trecho':''},
            {'id':'G05-2','origem':'pagina','situacao':'sem_suporte','trecho':''},
            {'id':'G05-3','origem':'projeto','situacao':'sustentada','trecho':''}],'proposta':VAZIA}
        (ident,classe,caminho,estado),item=self.verificar(modelo(('registrar',movida)),'<html>nada</html>',404)
        self.assertEqual(classe,'pagina_movida')
        self.assertNotEqual(estado,'pronto')
        self.assertEqual(self.fotografia(),antes)

    def test_primeira_verificacao_exige_todas_as_frases(self):
        ctx=verificacao.contexto_real(self.repo,{**json.loads((ROOT/'data/base.json').read_text())['registros'][4]},None,None,None,False)
        with self.assertRaises(ValueError):
            ag.conferir_resultado(ctx,{**PRIMEIRA,'afirmacoes':PRIMEIRA['afirmacoes'][:2]},True)


if __name__=='__main__':unittest.main()
