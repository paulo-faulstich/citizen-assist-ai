# Eval suite for the source maintenance agent

Design, case lists and baseline results: [`docs/maintenance-agent-evals.md`](../docs/maintenance-agent-evals.md).

| Path | What it is |
| --- | --- |
| `paginas/` | The 14 official pages as fetched on 2 Dec 2026, unmodified, and their addresses |
| `aprovado.json` | The approved state each case starts from: a passage for every sentence of the 15 entries |
| `casos/desenvolvimento/` | 14 cases on G02, G05, D03, T02 and T03. Used while writing the prompt |
| `casos/teste/` | 30 cases on the other 10 entries. Run once per published prompt version |
| `resultados/` | Output of `python3 src/avaliar_fontes.py` |

```bash
python3 src/avaliar_fontes.py --agente b1 --conjunto desenvolvimento
python3 src/avaliar_fontes.py --agente b1 --conjunto teste
```
