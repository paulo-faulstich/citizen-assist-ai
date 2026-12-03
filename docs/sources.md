# Verified sources

Every entry in `data/base.json` was written from an official GOV.BR page, first checked on 8 Nov
2026 with the help of an AI assistant. On 2 Dec 2026 the author re-checked every page through the
maintenance queue and approved each entry; the passage behind each sentence is in
`data/evidencias.json`.
The texts in the base are original summaries that point to the right channel. They are not
official service. The pages are in Portuguese.

| Entries | Official page |
| --- | --- |
| G01 | [Criar sua conta GOV.BR](https://www.gov.br/pt-br/servicos/criar-sua-conta-gov.br) |
| G02 | [Recuperar senha da conta gov.br](https://www.gov.br/governodigital/pt-br/acessibilidade-e-usuario/atendimento-gov.br/duvidas-na-conta-gov.br/recuperar-senha-da-conta-gov.br/recuperar-senha-da-conta-gov.br/) |
| G03 | [Saiba mais sobre os níveis da conta gov.br](https://www.gov.br/governodigital/pt-br/identidade/conta-gov-br/niveis-da-conta-govbr) |
| G04 | [Ativar a verificação em duas etapas](https://www.gov.br/governodigital/pt-br/acessibilidade-e-usuario/atendimento-gov.br/duvidas-na-conta-gov.br/ativar-a-verificacao-em-duas-etapas) |
| G05 | [Assinatura Eletrônica](https://www.gov.br/governodigital/pt-br/identidade/assinatura-eletronica) |
| D01 | [Meu CPF — Receita Federal](https://www.gov.br/receitafederal/pt-br/assuntos/meu-cpf) |
| D02 | [Atualizar CPF](https://www.gov.br/pt-br/servicos/atualizar-cadastro-de-pessoas-fisicas) |
| D03 | [Obter Cartão de CPF](https://www.gov.br/pt-br/servicos/obter-cartao-de-cpf) |
| D04 | [Inscrever Cidadão no Cadastro de Pessoas Físicas](https://www.gov.br/pt-br/servicos/inscrever-no-cpf) |
| D05 | [Onde emitir a nova Carteira de Identidade](https://www.gov.br/governodigital/pt-br/identidade/cin/perguntas-frequentes-sobre-a-cin/onde-os-brasileiros-e-brasileiras) |
| T01 | [Obter a Carteira de Trabalho](https://www.gov.br/pt-br/servicos/obter-a-carteira-de-trabalho) |
| T02, T03 | [Solicitar o Seguro-Desemprego](https://www.gov.br/pt-br/servicos/solicitar-o-seguro-desemprego) |
| T04 | [Receber o Abono Salarial](https://www.gov.br/pt-br/servicos/receber-o-abono-salarial) |
| T05 | [Acessar Portal Emprega Brasil — Trabalhador](https://www.gov.br/pt-br/servicos/acessar-portal-emprega-brasil-2013-trabalhador) |

The base does not update itself. `python3 src/manutencao.py verificar` reopens the pages and puts
one item per entry in a queue; `verificado_em` changes only when a person approves the item.
Links can redirect and content can change.
