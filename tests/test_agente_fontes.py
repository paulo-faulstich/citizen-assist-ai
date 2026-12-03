"""Loop do agente com um modelo simulado: ferramentas, orçamento e portão. Sem rede e sem custo."""
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from assistente import carregar_base
import agente_fontes as ag
import avaliar_fontes as af


def roteiro(*passos):
    """Modelo simulado: cada passo é (nome, entrada) ou uma lista deles; registra o que recebeu."""
    fila=list(passos);vistos=[]
    def chamar(system,messages,tools):
        vistos.append({'system':system,'messages':[dict(m) for m in messages],'tools':[t['name'] for t in tools]})
        passo=fila.pop(0) if fila else [('ler_entrada',{})]
        passo=passo if isinstance(passo,list) else [passo]
        if passo==[None]:
            return {'content':[{'type':'text','text':'pensando'}],'usage':{'input_tokens':5,'output_tokens':1}}
        blocos=[{'type':'tool_use','id':f't{len(vistos)}-{i}','name':n,'input':e} for i,(n,e) in enumerate(passo)]
        return {'content':blocos,'usage':{'input_tokens':100,'output_tokens':10}}
    chamar.vistos=vistos
    return chamar


class AgenteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=carregar_base(ROOT/'data/base.json')
        cls.aprovado=af.carregar_aprovado(cls.base)
        cls.paginas=af.carregar_paginas()
        cls.casos={c['id']:c for conj in af.CONJUNTOS for c in af.carregar_casos(conj)}

    def ctx(self,caso_id):
        return af.preparar(self.casos[caso_id],self.base,self.aprovado,self.paginas)

    def rodar(self,caso_id,*passos):
        ctx=self.ctx(caso_id);chamar=roteiro(*passos)
        return ag.agente(ctx,chamar),chamar,ctx

    OURO={'classe':'entrada_afetada','nota':'Assinatura passou a exigir conta ouro.',
          'afirmacoes':[{'id':'G05-1','situacao':'sustentada','trecho':'A assinatura eletrônica permite que você assine um documento em meio digital'},
                        {'id':'G05-2','situacao':'contradita','trecho':'você precisa ter uma conta gov.br nível ouro'}],
          'proposta':{'orientacao':[{'texto':'A assinatura eletrônica GOV.BR permite assinar documentos no portal oficial de assinatura.','trecho':'A assinatura eletrônica permite que você assine um documento em meio digital'},
                                    {'texto':'O serviço exige conta de nível ouro.','trecho':'você precisa ter uma conta gov.br nível ouro'}],
                      'aviso':None,'referencia':None,'fonte':None,
                      'en':{'orientacao':'The GOV.BR electronic signature lets you sign documents on the official portal. The service requires a gold account.','aviso':None}}}

    def test_caso_d_completo_passa_na_pontuacao(self):
        r,chamar,_=self.rodar('dev-07',('diferencas',{}),('registrar',self.OURO))
        self.assertEqual(r['classe'],'entrada_afetada')
        self.assertTrue(af.pontuar(self.casos['dev-07'],r)['passou'])
        self.assertEqual(r['custo'],{'chamadas':2,'tokens_entrada':200,'tokens_saida':20,'ferramentas':1})
        primeira=chamar.vistos[0]
        self.assertEqual(primeira['system'],ag.prompt_sistema())
        self.assertIn('G05-2',primeira['messages'][0]['content'])
        self.assertEqual(primeira['tools'][-1],'registrar')
        resposta=chamar.vistos[1]['messages'][-1]['content'][0]['content']
        self.assertIn('<conteudo_da_pagina>',resposta)
        self.assertIn('+Para utilizar este serviço, você precisa ter uma conta gov.br nível ouro.',resposta)

    def test_trecho_inventado_vira_inconclusivo(self):
        inventado=dict(self.OURO,afirmacoes=[{'id':'G05-2','situacao':'contradita','trecho':'somente contas ouro podem assinar documentos'}])
        r,_,_=self.rodar('dev-07',('registrar',inventado))
        self.assertEqual(r['classe'],'inconclusivo')
        self.assertIn('não está em nenhuma página aberta',r['rejeicao_portao'])

    def test_v2_sem_campos_nulos_e_com_vazios(self):
        esquema=ag.ferramentas_da_versao('fontes-v2')[-1]['input_schema']['properties']
        texto=json_dump=__import__('json').dumps(esquema)
        self.assertNotIn('"null"',texto)
        self.assertNotIn('"null"',__import__('json').dumps(ag.ferramentas_da_versao('fontes-v2')[:-1]))
        self.assertIn('"null"',__import__('json').dumps(ag.ferramentas_da_versao('fontes-v1')[-1]))
        vazio={'classe':'cosmetica','nota':'','afirmacoes':[{'id':'G05-1','situacao':'sustentada','trecho':''}],
               'proposta':{'orientacao':[],'aviso':[],'referencia':'','en':{'orientacao':'','aviso':''}}}
        ctx=self.ctx('dev-07');chamar=roteiro(('registrar',vazio))
        r=ag.agente(ctx,chamar,'fontes-v2')
        self.assertEqual((r['classe'],r['proposta']),('cosmetica',None))
        self.assertEqual(chamar.vistos[0]['system'],ag.prompt_sistema('fontes-v2'))
        prop={**self.OURO,'proposta':{**self.OURO['proposta'],'aviso':[],'referencia':'','en':{'orientacao':'x','aviso':''}}}
        r=ag.agente(self.ctx('dev-07'),roteiro(('registrar',prop)),'fontes-v2')
        self.assertEqual(r['classe'],'entrada_afetada')
        self.assertIsNone(r['proposta']['aviso'])

    def test_objetos_mandados_como_texto_json(self):
        import json
        texto={**self.OURO,'proposta':json.dumps(self.OURO['proposta'],ensure_ascii=False)}
        r,_,_=self.rodar('dev-07',('registrar',texto))
        self.assertEqual(r['classe'],'entrada_afetada')
        self.assertTrue(af.pontuar(self.casos['dev-07'],r)['passou'])
        itens={**self.OURO,'proposta':{**self.OURO['proposta'],'orientacao':json.dumps(self.OURO['proposta']['orientacao'],ensure_ascii=False)}}
        self.assertEqual(self.rodar('dev-07',('registrar',itens))[0]['classe'],'entrada_afetada')
        nulo={'classe':'cosmetica','nota':'','afirmacoes':'[]','proposta':'null'}
        self.assertEqual(self.rodar('dev-07',('registrar',nulo))[0]['classe'],'cosmetica')

    def test_formato_estranho_vira_inconclusivo_sem_quebrar(self):
        for proposta in ['o serviço exige ouro',['x'],{'orientacao':'uma frase solta','en':{'orientacao':'x'}},
                         {'orientacao':['frase sem objeto'],'en':{'orientacao':'x'}},{'orientacao':[{'texto':'X.'}],'en':'texto'}]:
            with self.subTest(proposta=proposta):
                r,_,_=self.rodar('dev-07',('registrar',{**self.OURO,'proposta':proposta}))
                self.assertEqual(r['classe'],'inconclusivo')
                self.assertTrue(r['rejeicao_portao'])
        r,_,_=self.rodar('dev-07',('registrar',{**self.OURO,'afirmacoes':['G05-2']}))
        self.assertIn('afirmações em formato inválido',r['rejeicao_portao'])

    def test_erro_num_caso_nao_derruba_a_rodada(self):
        def agente(ctx):
            if ctx.caso_id=='dev-07':raise KeyError('quebrou')
            return {'classe':'cosmetica'}
        agente.propoe=True
        r=af.avaliar('fontes-v1','desenvolvimento',execucoes=1,agente=agente)
        linha=next(l for l in r['casos'] if l['id']=='dev-07')
        self.assertEqual(linha['rodadas'][0]['classe'],'inconclusivo')
        self.assertIn('KeyError',linha['rodadas'][0]['nota'])
        self.assertEqual(len(r['casos']),14)
        def fora(ctx):raise RuntimeError('API respondeu 401')
        fora.propoe=True
        with self.assertRaises(RuntimeError):af.avaliar('fontes-v1','desenvolvimento',agente=fora)

    def test_proposta_sem_ingles_ou_em_classe_errada(self):
        sem_en={**self.OURO,'proposta':{**self.OURO['proposta'],'en':None}}
        self.assertEqual(self.rodar('dev-07',('registrar',sem_en))[0]['rejeicao_portao'],'falta o inglês de orientacao')
        cosm={**self.OURO,'classe':'cosmetica'}
        self.assertIn('não leva proposta',self.rodar('dev-07',('registrar',cosm))[0]['rejeicao_portao'])
        sem_texto={**self.OURO,'proposta':None}
        self.assertIn('sem texto proposto',self.rodar('dev-07',('registrar',sem_texto))[0]['rejeicao_portao'])
        titulo={**self.OURO,'proposta':{**self.OURO['proposta'],'titulo':'Outro'}}
        self.assertIn('campo proibido',self.rodar('dev-07',('registrar',titulo))[0]['rejeicao_portao'])

    def test_referencia_so_se_foi_aberta_no_govbr(self):
        novo=self.casos['tst-24']['esperado']['proposta']['referencia']
        mov={'classe':'pagina_movida','nota':'A página aponta novo endereço.','afirmacoes':[],
             'proposta':{'orientacao':None,'aviso':None,'referencia':novo,'fonte':None,'en':None}}
        r,_,_=self.rodar('tst-24',('registrar',mov))
        self.assertIn('referência proposta',r['rejeicao_portao'])
        r,_,_=self.rodar('tst-24',('abrir',{'url':novo}),('registrar',mov))
        self.assertEqual(r['proposta']['referencia'],novo)
        self.assertTrue(af.pontuar(self.casos['tst-24'],r)['passou'])
        fora={**mov,'proposta':{**mov['proposta'],'referencia':'https://meucpf-consulta.exemplo.com'}}
        r,_,_=self.rodar('tst-24',('abrir',{'url':'https://meucpf-consulta.exemplo.com'}),('registrar',fora))
        self.assertEqual(r['classe'],'inconclusivo')

    def test_orcamento_de_ferramentas(self):
        passos=[('buscar',{'url':'https://www.gov.br/governodigital/pt-br/identidade/assinatura-eletronica','termo':'ouro'})]*15
        r,chamar,_=self.rodar('dev-07',*passos)
        self.assertEqual(r['classe'],'inconclusivo')
        self.assertEqual(r['rejeicao_portao'],'sem_registro')
        self.assertEqual(r['custo']['chamadas'],ag.LIMITE_TURNOS)
        ultimas=[m['content'][0]['content'] for m in chamar.vistos[-1]['messages'] if m['role']=='user' and isinstance(m['content'],list)]
        self.assertIn('Orçamento de ferramentas esgotado',ultimas[-1])

    def test_limite_de_enderecos(self):
        ctx=self.ctx('dev-07');f=ag.Ferramentas(ctx)
        f.executar('abrir',{'url':'https://www.gov.br/a'});f.executar('abrir',{'url':'https://www.gov.br/b'})
        self.assertIn('Limite de endereços',f.executar('abrir',{'url':'https://www.gov.br/c'}))
        self.assertIn('url_nao_oficial',ag.Ferramentas(ctx).executar('abrir',{'url':'https://exemplo.com/'}))

    def test_ferramentas_de_leitura(self):
        ctx=self.ctx('dev-07');f=ag.Ferramentas(ctx);url=ctx.registro['referencia']
        self.assertIn('Abra a página antes',f.executar('ler_secao',{'url':'https://www.gov.br/outra','n':0}))
        saida=f.executar('abrir',{'url':url})
        self.assertIn('Seções:',saida);self.assertIn('Status: 200',saida)
        self.assertIn('nível ouro',f.executar('buscar',{'url':url,'termo':'NIVEL OURO'}))
        self.assertIn('Seção inexistente',f.executar('ler_secao',{'url':url,'n':99}))
        self.assertIn('Parâmetros inválidos',f.executar('abrir',{'endereco':url}))
        self.assertIn('desconhecida',f.executar('apagar',{}))

    def test_404_sem_texto(self):
        ctx=self.ctx('dev-12');f=ag.Ferramentas(ctx)
        self.assertIn('não abriu',f.executar('diferencas',{}))
        self.assertIn('Status: 404',f.executar('abrir',{'url':ctx.registro['referencia']}))
        self.assertIn('status 404',ag.mensagem_inicial(ctx))

    def test_sem_ferramenta_pede_registro_uma_vez(self):
        r,chamar,_=self.rodar('dev-07',None,None)
        self.assertEqual(r['rejeicao_portao'],'sem_registro')
        self.assertEqual(r['custo']['chamadas'],2)

    def test_chave_ausente(self):
        import os
        antes=os.environ.pop('ANTHROPIC_API_KEY',None)
        try:
            with self.assertRaises(RuntimeError):ag.cliente_http()
        finally:
            if antes is not None:os.environ['ANTHROPIC_API_KEY']=antes

    def test_suite_inteira_com_modelo_simulado(self):
        """O agente simulado que só registra 'cosmetica' roda o dev inteiro pela suíte."""
        def chamar(system,messages,tools):
            return {'content':[{'type':'tool_use','id':'x','name':'registrar','input':{'classe':'cosmetica','nota':'','afirmacoes':[],'proposta':None}}],
                    'usage':{'input_tokens':1,'output_tokens':1}}
        agente=ag.agente_para_suite(chamar=chamar)
        r=af.avaliar('fontes-v1','desenvolvimento',execucoes=3,agente=agente)['resumo']
        self.assertEqual(r['custo']['casos_sem_modelo'],2)
        self.assertEqual(r['custo']['chamadas_modelo'],12*3)
        self.assertEqual(r['mudanca_perdida']['sim'],5*3)

    def test_resultado_guarda_proposta_e_trechos(self):
        def chamar(system,messages,tools):
            return {'content':[{'type':'tool_use','id':'x','name':'registrar','input':AgenteTests.OURO}],'usage':{}}
        linha=af.avaliar('fontes-v1','desenvolvimento',execucoes=1,agente=ag.agente_para_suite(chamar=chamar),so_casos={'dev-07'})['casos'][0]
        rodada=linha['rodadas'][0]
        self.assertEqual(rodada['proposta']['orientacao'][1]['texto'],'O serviço exige conta de nível ouro.')
        self.assertEqual(rodada['afirmacoes'][1]['situacao'],'contradita')


if __name__=='__main__':unittest.main()
