"""Fila de aprovação: portão, aprovação, rejeição e rechecar manual, sem rede."""
from dataclasses import asdict
from datetime import date, timedelta
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from evidencias import sha_entrada
import fila
from fila import Recusa, Repositorio
from fontes import extrair
import manutencao

HOJE=date.today()
HTML=(ROOT/'tests/fixtures/servico.html').read_text(encoding='utf-8')
T1='A certidão de exemplo comprova a situação do cadastro.'
T2='você precisa ter uma conta nível prata ou ouro'
EN={'orientacao':'Only gold accounts can sign.','aviso':None}


class Base(unittest.TestCase):
    """Repositório temporário com a base real e uma cópia de página para G05."""
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.repo=Repositorio(Path(self.tmp.name))
        for rel in ['data/base.json','data/perguntas_teste.json','web/en.json']:
            (self.repo.raiz/rel).parent.mkdir(parents=True,exist_ok=True)
            shutil.copy(ROOT/rel,self.repo.raiz/rel)
        self.base_json=json.loads((ROOT/'data/base.json').read_text(encoding='utf-8'))
        self.registro=next(r for r in self.base_json['registros'] if r['id']=='G05')
        self.url=self.registro['referencia']
        self.copia=self.gravar_copia(HTML)

    def tearDown(self):
        self.tmp.cleanup()

    def gravar_copia(self,html,url=None,nome='G05',dia=HOJE):
        pasta=self.repo.execucoes/dia.isoformat();pasta.mkdir(parents=True,exist_ok=True)
        pagina=asdict(extrair(html,url or self.url));pagina['capturada_em']=dia.isoformat()
        (pasta/f'{nome}.json').write_text(json.dumps(pagina,ensure_ascii=False),encoding='utf-8')
        linhas=[{'id':'G05','arquivo':nome,'comparacao':'sem_copia'}]
        (pasta/'resumo.json').write_text(json.dumps({'capturado_em':dia.isoformat(),'entradas':linhas}),encoding='utf-8')
        return pasta/f'{nome}.json'

    def afirmacoes(self,registro=None):
        lista=fila.afirmacoes_vazias(registro or self.registro)
        for a in lista:
            if a['campo']=='orientacao':a.update(origem='pagina',trecho=T1 if a['id'].endswith('-1') else T2)
            else:a.update(origem='projeto',trecho=None)
        return lista

    def item(self,classe='primeira_verificacao',proposta=None,afirmacoes=None,copia=None,dia=HOJE):
        copia=copia or self.copia
        pagina=json.loads(copia.read_text(encoding='utf-8'))
        nova=dict(self.registro,**{k:v for k,v in (proposta or {}).items() if k!='en'})
        it=fila.novo_item('G05',self.registro,pagina,str(copia.relative_to(self.repo.raiz)),classe,
                          afirmacoes or self.afirmacoes(nova),'pessoa',proposta=proposta,hoje=dia)
        return fila.gravar_item(self.repo,it)

    def mudar(self,caminho,**campos):
        it=json.loads(caminho.read_text(encoding='utf-8'));it.update(campos)
        caminho.write_text(json.dumps(it,ensure_ascii=False),encoding='utf-8')

    def fotografia(self):
        return {p:p.read_bytes() for p in self.repo.raiz.rglob('*') if p.is_file() and 'fila' not in p.parts}

    def recusa(self,caminho,trecho):
        antes=self.fotografia()
        with self.assertRaises(Recusa) as ctx:fila.aprovar(self.repo,caminho,'Revisor')
        self.assertIn(trecho,str(ctx.exception))
        self.assertEqual(self.fotografia(),antes,'uma recusa não pode escrever nada')
        self.assertTrue(caminho.exists())

    def aprovar_primeira(self):
        fila.aprovar(self.repo,self.item(),'Revisor')


class AprovacaoTests(Base):
    def test_primeira_verificacao_so_muda_a_data(self):
        nova,alterados=fila.aprovar(self.repo,self.item(),'Revisor')
        # A data só aparece como alterada se a base ainda não estava checada hoje.
        self.assertEqual(alterados,[] if self.registro['verificado_em']==HOJE.isoformat() else ['verificado_em'])
        depois=json.loads(self.repo.base.read_text(encoding='utf-8'))
        esperado=json.loads(json.dumps(self.base_json))
        next(r for r in esperado['registros'] if r['id']=='G05')['verificado_em']=HOJE.isoformat()
        self.assertEqual(depois,esperado)
        self.assertEqual(self.repo.base.read_text(encoding='utf-8'),fila.texto_json(esperado))
        self.assertEqual(self.repo.en.read_bytes(),(ROOT/'web/en.json').read_bytes())
        ev=json.loads(self.repo.evidencias.read_text(encoding='utf-8'))['entradas']['G05']
        self.assertEqual((ev['aprovado_por'],ev['entrada_sha256']),('Revisor',sha_entrada(self.registro)))
        linha=json.loads(self.repo.historico.read_text(encoding='utf-8'))
        self.assertEqual((linha['decisao'],linha['classe'],linha['por']),('aprovado','primeira_verificacao','Revisor'))
        self.assertFalse(fila.itens(self.repo))
        self.assertEqual(len(list(self.repo.decididos.glob('*.json'))),1)

    def test_depois_da_primeira_vem_sem_mudanca(self):
        self.aprovar_primeira()
        self.recusa(self.item(),'já tem evidências')
        fila.aprovar(self.repo,self.item('sem_mudanca'),'Revisor')
        self.assertEqual(len(self.repo.historico.read_text().splitlines()),2)

    def test_sem_evidencia_exige_primeira_verificacao(self):
        self.recusa(self.item('sem_mudanca'),'ainda não tem evidências')

    def test_ids_de_item_nao_se_repetem(self):
        a=self.item();b=self.item()
        self.assertNotEqual(a.name,b.name)
        fila.aprovar(self.repo,a,'Revisor')
        self.assertNotIn(self.item('sem_mudanca').name,{p.name for p in self.repo.decididos.iterdir()})

    def test_texto_alterado_com_ingles(self):
        self.aprovar_primeira()
        nova_or='O serviço exige conta de nível ouro.'
        caminho=self.item('entrada_afetada',{'orientacao':nova_or,'en':EN},
                          afirmacoes=[{'id':'G05-1','campo':'orientacao','texto':nova_or,'origem':'pagina','trecho':T2},
                                      {'id':'G05-2','campo':'aviso','texto':self.registro['aviso'],'origem':'projeto','trecho':None}])
        nova,alterados=fila.aprovar(self.repo,caminho,'Revisor')
        self.assertIn('orientacao',alterados)
        g05=next(r for r in json.loads(self.repo.base.read_text())['registros'] if r['id']=='G05')
        self.assertEqual(g05['orientacao'],nova_or)
        self.assertEqual(json.loads(self.repo.en.read_text())['registros']['G05']['orientacao'],EN['orientacao'])
        ev=json.loads(self.repo.evidencias.read_text())['entradas']['G05']
        self.assertEqual(ev['entrada_sha256'],sha_entrada(g05))
        self.assertIn('orientacao',json.loads(self.repo.historico.read_text().splitlines()[-1])['campos_alterados'])


class PortaoTests(Base):
    def test_trecho_fora_da_pagina(self):
        lista=self.afirmacoes();lista[1]['trecho']='você precisa ter uma conta nível ouro'
        self.recusa(self.item(afirmacoes=lista),'não está na cópia')

    def test_frase_da_entrada_sem_afirmacao(self):
        lista=self.afirmacoes()[:-1]
        self.recusa(self.item(afirmacoes=lista),'não cobrem')

    def test_entrada_mudou_depois_do_item(self):
        caminho=self.item()
        dados=json.loads(self.repo.base.read_text())
        next(r for r in dados['registros'] if r['id']=='G05')['aviso']='Outro aviso.'
        self.repo.base.write_text(fila.texto_json(dados),encoding='utf-8')
        self.recusa(caminho,'A entrada mudou')

    def test_item_expirado_ou_com_validade_esticada(self):
        antigo=HOJE-timedelta(days=8)
        copia=self.gravar_copia(HTML,dia=antigo)
        caminho=self.item(copia=copia,dia=antigo)
        self.recusa(caminho,'expirado')
        caminho=self.item()
        self.mudar(caminho,expira_em=(HOJE+timedelta(days=30)).isoformat())
        self.recusa(caminho,'expirado')

    def test_copia_mais_antiga_que_a_ultima_checagem(self):
        antigo=date.fromisoformat(self.registro['verificado_em'])-timedelta(days=1)
        if HOJE-antigo<=timedelta(days=7):
            copia=self.gravar_copia(HTML,dia=antigo)
            self.recusa(self.item(copia=copia,dia=antigo),'mais antiga')
        else:
            caminho=self.item()
            it=json.loads(caminho.read_text());it['pagina']['capturada_em']=antigo.isoformat()
            caminho.write_text(json.dumps(it))
            self.recusa(caminho,'mais antiga')

    def test_copia_trocada_depois_do_item(self):
        caminho=self.item()
        self.gravar_copia(HTML.replace('prata</strong> ou','prata</strong> e'))
        self.recusa(caminho,'não é a mesma')

    def test_inconclusivo_nao_se_aprova_mas_se_descarta(self):
        caminho=self.item('inconclusivo')
        self.recusa(caminho,'inconclusivo')
        antes=self.repo.base.read_bytes()
        fila.rejeitar(self.repo,caminho,'Revisor','página em manutenção')
        self.assertEqual(self.repo.base.read_bytes(),antes)
        self.assertFalse(self.repo.evidencias.exists())
        self.assertEqual(json.loads(self.repo.historico.read_text())['motivo'],'página em manutenção')

    def test_proposta_em_classe_de_confirmacao(self):
        self.aprovar_primeira()
        self.recusa(self.item('cosmetica',{'orientacao':'Outro texto.','en':EN}),'não pode trazer proposta')

    def test_campos_que_este_caminho_nunca_muda(self):
        self.aprovar_primeira()
        for campo,valor in [('titulo','Outro'),('palavras_chave',['x']),('perguntas',['x']),('verificado_em','2026-01-01')]:
            with self.subTest(campo=campo):
                self.recusa(self.item('entrada_afetada',{campo:valor}),'não altera')

    def test_texto_novo_sem_ingles(self):
        self.aprovar_primeira()
        nova_or='O serviço exige conta de nível ouro.'
        lista=[{'id':'G05-1','campo':'orientacao','texto':nova_or,'origem':'pagina','trecho':T2},
               {'id':'G05-2','campo':'aviso','texto':self.registro['aviso'],'origem':'projeto','trecho':None}]
        self.recusa(self.item('entrada_afetada',{'orientacao':nova_or},afirmacoes=lista),'inglês')

    def test_dado_pessoal_ou_endereco_no_texto(self):
        self.aprovar_primeira()
        for texto in ['Ligue para 61 99999-9999.','Escreva para ajuda@exemplo.com.','Acesse https://exemplo.com agora.']:
            lista=[{'id':'G05-1','campo':'orientacao','texto':texto,'origem':'projeto','trecho':None},
                   {'id':'G05-2','campo':'aviso','texto':self.registro['aviso'],'origem':'projeto','trecho':None}]
            with self.subTest(texto=texto):
                self.recusa(self.item('entrada_afetada',{'orientacao':texto,'en':EN},afirmacoes=lista),'dado pessoal')

    def test_pagina_movida_so_para_o_endereco_aberto(self):
        self.aprovar_primeira()
        novo='https://www.gov.br/governodigital/pt-br/assinatura'
        copia=self.gravar_copia(HTML,url=novo,nome='G05-novo')
        self.recusa(self.item('pagina_movida',{'referencia':'https://www.gov.br/outro'},copia=copia),'não é a referência')
        self.recusa(self.item('pagina_movida',{'referencia':'https://exemplo.com/assinatura'},copia=copia),'não é a referência')
        nova,alterados=fila.aprovar(self.repo,self.item('pagina_movida',{'referencia':novo},copia=copia),'Revisor')
        self.assertEqual(nova['referencia'],novo)
        self.assertIn('referencia',alterados)

    def test_pagina_fora_do_govbr_nunca_passa(self):
        self.aprovar_primeira()
        fora='https://exemplo.com/assinatura'
        copia=self.gravar_copia(HTML,url=fora,nome='fora')
        self.recusa(self.item('sem_mudanca',copia=copia),'')

    def test_decidir_exige_nome_e_motivo(self):
        caminho=self.item()
        with self.assertRaises(Recusa):fila.aprovar(self.repo,caminho,'  ')
        with self.assertRaises(Recusa):fila.rejeitar(self.repo,caminho,'Revisor','')
        self.assertTrue(caminho.exists())


class ComandosTests(Base):
    def entrada(self,*respostas):
        it=iter(respostas)
        return lambda:next(it)

    def test_rechecar_pede_de_novo_ate_achar_o_trecho(self):
        saida=io.StringIO()
        caminho=manutencao.rechecar(self.repo,'G05',self.entrada('? prata','prata ou ouro',T1,T2,'p'),saida)
        self.assertIsNotNone(caminho)
        texto=saida.getvalue()
        self.assertIn('| Para utilizar este serviço',texto)
        self.assertIn('não está na cópia',texto)
        self.assertIn('Portão: pronto',texto)
        it=json.loads(caminho.read_text())
        self.assertEqual([a['origem'] for a in it['afirmacoes']],['pagina','pagina','projeto'])

    def test_rechecar_q_sai_sem_item(self):
        self.assertIsNone(manutencao.rechecar(self.repo,'G05',self.entrada(T1,'q'),io.StringIO()))
        self.assertFalse(fila.itens(self.repo))

    def test_rechecar_pagina_mudada_pede_classe(self):
        self.aprovar_primeira()
        self.gravar_copia(HTML.replace('A versão em papel','A versão impressa'))
        saida=io.StringIO()
        self.assertIsNone(manutencao.rechecar(self.repo,'G05',self.entrada('e'),saida))
        caminho=manutencao.rechecar(self.repo,'G05',self.entrada('f','','O texto sobre papel mudou.','','',''),io.StringIO())
        it=json.loads(caminho.read_text())
        self.assertEqual((it['classe'],it['nota']),('fora_da_entrada','O texto sobre papel mudou.'))

    def test_revisar_aprova_ou_rejeita(self):
        caminho=self.item()
        saida=io.StringIO()
        self.assertEqual(manutencao.revisar(self.repo,caminho.stem,'Revisor',self.entrada('a'),saida),0)
        self.assertIn('verificado_em passa de',saida.getvalue())
        self.assertTrue(self.repo.evidencias.exists())
        caminho=self.item('sem_mudanca')
        self.assertEqual(manutencao.revisar(self.repo,caminho.stem,'Revisor',self.entrada('r','','não confere'),io.StringIO()),0)
        self.assertEqual(json.loads(self.repo.historico.read_text().splitlines()[-1])['decisao'],'rejeitado')

    def test_revisar_nao_aprova_o_que_o_portao_recusou(self):
        lista=self.afirmacoes();lista[1]['trecho']='um trecho que não existe na página de jeito nenhum'
        caminho=self.item(afirmacoes=lista)
        saida=io.StringIO()
        manutencao.revisar(self.repo,caminho.stem,'Revisor',self.entrada('a'),saida)
        self.assertIn('Nada decidido',saida.getvalue())
        self.assertFalse(self.repo.evidencias.exists())
        self.assertTrue(caminho.exists())


if __name__=='__main__':unittest.main()
