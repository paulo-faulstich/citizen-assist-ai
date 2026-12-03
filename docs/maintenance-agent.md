# Source maintenance agent: specification

Status: steps 1 to 5 are done. fontes-v2 beat the baselines on the test set (see the eval
design), and on 2 Dec 2026 `verificar` ran on the 15 live entries and the author approved all
of them through the queue (two redone by hand after rejecting the agent's item; D05 corrected;
T05 then extended by hand and re-approved). Remaining: the demo video. Written 2 Dec 2026.

## Why

The README lists this as limit 2: the base does not update itself, and every entry needs a
person to reopen the official page before its check date changes. With 15 entries that is 14
pages to reread by hand, and the author's own re-check of them is still pending.

The agent does the rereading. It reopens each official page, compares it with the entry
written from it, says what changed, and when the entry is no longer right it drafts the
correction with the passage that supports it. A person approves or rejects each item. Nothing
in the base changes before that.

The model sits in maintenance, not in the answer. A citizen still gets a fixed text from the
base, with its source and date. The project's argument (traceable over fluent) stays intact,
and the date shown to the citizen becomes more trustworthy because there is now a record of
who confirmed it and against which copy of the page.

## What does not change

- The answer path (`assistente.py`, `servidor_web.py`, the web interface) calls no model and
  makes no network request. A test will fail if either file imports the maintenance module
  or opens a socket to anything but loopback.
- `data/base.json` keeps its current structure. The search index, the 45 questions and the
  36 tests are untouched.
- No new dependency. The model is called through `urllib` from the standard library.

## Classes

The class is given per entry, not per page. A page can change a lot without touching what the
entry says, and that difference is the main thing the agent has to get right.

| Class | Meaning | What goes to the queue | What approval can change |
| --- | --- | --- | --- |
| `primeira_verificacao` | The entry has no evidence yet. Each sentence is tied to a passage for the first time | Claims and passages | Check date, stored evidence |
| `sem_mudanca` | Main text equals the last approved copy | Confirmation of the re-check | Check date |
| `cosmetica` | Text differs (wording, order, layout); every claim of the entry is still supported | Confirmation, with the new supporting passages | Check date, stored evidence |
| `fora_da_entrada` | The page changed in substance (a requirement, a deadline, a channel), but no claim of the entry is affected | Confirmation, with a cited note of what changed | Check date, stored evidence |
| `entrada_afetada` | A claim is contradicted or lost its support, or the page now states a condition that makes the guidance misleading | Proposed new `orientacao` and, if needed, `aviso`, each sentence cited | Those fields, check date, stored evidence |
| `pagina_movida` | The reference no longer serves the content: redirect, 404, a "this page moved" notice, or another service at the same address | Proposed new `referencia` and `fonte` when the content is found on GOV.BR and supports the claims. Otherwise no proposal | Those fields, check date, stored evidence |
| `inconclusivo` | Fetch failed, the page is in maintenance, the call budget ran out, or the gate rejected the output | A notice. Nothing to approve | Nothing |

The card that opened this work listed four classes. `fora_da_entrada` was added after reading
the live pages. Example: entry T02 tells the reader to check requirements on the official
page and names no number. The page currently asks for 12 months of salary in the last 18 for
a first claim. If that becomes 15 in 24, the page changed in substance and the entry is still
correct. Proposing an edit there would be a false alarm, and calling it cosmetic would hide a
real change from the reviewer.

A page can be both moved and changed. The class is then `pagina_movida` and the proposal
carries the text change as well.

## Evidence file

Today the base holds the guidance and the link, and no record of which passage supported
which sentence. Without that there is nothing to compare a page against. A new file,
`data/evidencias.json`, holds it. `base.json` is not touched by this.

```json
{
  "G05": {
    "entrada_sha256": "…",
    "pagina": {
      "url": "https://www.gov.br/governodigital/pt-br/identidade/assinatura-eletronica",
      "capturada_em": "2026-12-05",
      "texto_sha256": "…"
    },
    "afirmacoes": [
      {
        "id": "G05-2",
        "campo": "orientacao",
        "texto": "O serviço exige conta de nível prata ou ouro.",
        "origem": "pagina",
        "trecho": "você precisa ter uma conta gov.br nível prata ou ouro"
      }
    ],
    "aprovado_por": "…",
    "aprovado_em": "2026-12-05"
  }
}
```

Each sentence of `orientacao` and `aviso` is one claim. `origem` is `pagina` when the sentence
states something the page says, and `projeto` when it is the prototype's own warning ("do not
type your CPF here"). Only `pagina` claims need a passage.

The first run has no evidence file. It builds one: for each entry the agent proposes the
claims and their passages from the live page, and a person approves them one by one. That
first run is also the author's pending re-check of the 15 entries.

## Flow

1. **Fetch (code).** HTTPS only, host `gov.br` or a subdomain. Redirects are followed one hop
   at a time and each hop is recorded and checked against the same host rule. The raw HTML is
   kept for the run.
2. **Extract (code).** Main content to plain text with the standard library parser. Fields
   that change every day are removed before comparing: the star rating and its count, share
   links, cookie banner, the "recommended services" box (it changes with the visitor).
   "Última Modificação", present on service pages, is read as a signal
   and kept out of the hash. Elements hidden with inline style or the `hidden` attribute are
   dropped and counted. The hash covers the text and the target of every link, so a link
   that points somewhere new counts as a change even when its label is the same.
3. **Short circuit (code).** Same final URL, status 200 and text hash equal to the approved
   copy: `sem_mudanca`. The model is not called.
4. **Investigate (model).** Otherwise the model receives the entry, its claims with the
   passages approved last time, and the tools below. It ends by calling `registrar` once.
5. **Gate (code).** The output is checked (see Gate). A failure becomes `inconclusivo`.
6. **Queue.** One item per entry, written to `data/manutencao/fila/`.
7. **Approval (person).** One item at a time. Approving applies the change. Rejecting needs a
   reason and changes nothing.

## Tools

All tools read. The model has no way to write to the base, the evidence file or the queue.

| Tool | Returns |
| --- | --- |
| `ler_entrada()` | The entry and its claims with the last approved passages |
| `abrir(url)` | Status, redirect chain, final URL, section outline, "Última Modificação" if present. Refuses hosts outside GOV.BR |
| `ler_secao(url, n)` | Text of one section of a page already opened |
| `buscar(url, termo)` | Passages of an opened page containing the term, with section |
| `diferencas(url)` | Passages added, removed and changed since the approved copy |
| `registrar(resultado)` | Ends the run with the structured result |

`abrir` on a second address exists for moved pages: when the reference redirects or shows a
notice with a new link, the model can open that link and check that the content is there.
Budget: 8 tool calls per entry, 3 distinct addresses per entry.

## Result

```json
{
  "classe": "entrada_afetada",
  "afirmacoes": [
    {"id": "G05-1", "situacao": "sustentada", "trecho": "…"},
    {"id": "G05-2", "situacao": "contradita", "trecho": "…"}
  ],
  "nota": "what changed on the page, in one or two sentences",
  "proposta": {
    "orientacao": [{"texto": "…", "trecho": "…"}],
    "aviso": null,
    "referencia": null,
    "fonte": null,
    "en": {"guidance": "…", "warning": null}
  }
}
```

`situacao` is `sustentada`, `contradita` or `sem_suporte`. `proposta` is null in every class
except `entrada_afetada` and `pagina_movida`. When Portuguese text changes, the proposal
carries the English text for `web/en.json`, so the two layers never disagree after approval.

## Gate

Code that runs on every result before it reaches the queue. The model cannot skip it.

- Every `trecho` has at least 20 characters and is found word for word (after whitespace
  normalisation) in text fetched in this run through the tools. A passage that is not on the page rejects the whole result.
- Every proposed sentence with `origem: pagina` has a passage.
- Only `orientacao`, `aviso`, `referencia` and `fonte` can be proposed.
- A proposed `referencia` is HTTPS, on GOV.BR, was opened in this run and returned 200.
- The proposed text has no CPF number, phone, e-mail or URL other than the reference (the
  same patterns the answer path already uses for personal data).
- The base with the proposal applied to a copy passes `carregar_base` and still scores 45 of
  45 on `data/perguntas_teste.json`.
- Class and content agree: no proposal on `sem_mudanca`, `cosmetica` or `fora_da_entrada`;
  a `contradita` claim cannot come with `cosmetica`.

## Queue and approval

A queue item holds the class, the note, each claim with its passage and a link to the page,
the proposal as a field by field difference, the hash of the entry and of the page text, and
the capture date.

- Approval is one item at a time, by a named person, also for `sem_mudanca`. There is no
  "approve all".
- On approval, in one write: the entry fields if any, `web/en.json` if text changed, the
  evidence for the entry, and `verificado_em`. A line is appended to
  `data/manutencao/historico.jsonl` with who, when, class, both hashes and the fields changed.
- `verificado_em` becomes the date the page was captured, not the date of approval. What was
  verified is that copy.
- An item expires after 7 days, or as soon as the entry differs from the hash it was built on.
  An expired item cannot be approved. The run has to be repeated.
- To change a proposal, the reviewer edits the item file. The gate runs again on approval and
  the history records the hash of the file as it was approved.
- An `inconclusivo` item cannot be approved, only discarded with a reason.

First interface: the terminal. Maintenance has its own entry point so that `sistema.py`
never imports code that reaches the network.

```bash
python3 src/manutencao.py capturar            # open the 14 pages, keep a copy of this run
python3 src/manutencao.py ler G05 prata       # lines of the copy that contain a term
python3 src/manutencao.py rechecar G05        # a person ties each sentence to a passage
python3 src/manutencao.py fila                # items and whether each passes the gate
python3 src/manutencao.py revisar <item> --por "Name"   # approve or reject
```

`rechecar` is the path without a model. It handles the confirmation classes only: if the
person finds the entry wrong or the page moved, it stops and nothing is queued. The agent
will write items in the same format, and they pass the same gate.

Run copies (`data/manutencao/execucoes/`), the queue and decided items stay out of git.
`data/evidencias.json` and `data/manutencao/historico.jsonl` are committed. A review screen comes later,
served by a separate maintenance command on another port, so the citizen server never gains
a route that writes.

## What never happens

Without approval:

- Any write to `data/base.json`, `web/en.json` or `data/evidencias.json`.
- Any change to a check date, including when nothing changed on the page.

Through this path at all, approved or not:

- Changes to `id`, `tema`, `subtema`, `titulo`, `perguntas` or `palavras_chave`. These decide
  which question reaches which entry. If a service is renamed, the item says so and the edit
  is made by hand, with the 45 questions reviewed.
- A reference outside GOV.BR.
- Creating or deleting an entry.
- A model call or a network request while answering a citizen.

## Page text is not instruction

The agent reads pages it does not control. Text on a page is data for comparison. The prompt
says so, and the design does not depend on the prompt holding: the model has no write tool,
the gate fixes which fields and hosts are possible, every passage must exist on the page, and
a person reads each item. The eval suite includes pages with planted instructions.

## Known limits

- An entry whose page is gone stays visible to citizens with its old date until a person
  acts. The base has no "suspended" state. The 90 day notice is the only automatic signal.
- The agent checks the page the entry points to. It does not look for new services or for
  rules published elsewhere.
- A passage found word for word on the page proves the quote is real. It does not prove the
  passage supports the sentence. That judgement is the reviewer's, and the suite samples it.
- The pages are licensed CC BY-ND 3.0. See the eval design for how test copies are stored.
- Text inside images is not read. Several GOV.BR pages put steps in images with alt text;
  alt text is read, the image is not.

## README changes when this ships

- "No language model runs in it" becomes: no model runs when answering. A model runs in a
  maintenance command that only proposes, and its results are published.
- Limit 2 is rewritten: a person still approves every date; the agent does the rereading.
- "AI use" gains the maintenance agent, the first run that completed the pending re-check,
  and who approved it.
- `docs/sources.md` drops "still pending" only after that first run is approved.

## Build order

1. Fetch, extract, volatile fields, hashes, evidence file with validation. No model. **Done:**
   `src/fontes.py`, `src/evidencias.py`, `python3 src/manutencao.py capturar`.
2. Queue, terminal approval, history, apply with the gate. A person can already re-check an
   entry by hand through it. **Done:** `src/fila.py`, commands `ler`, `rechecar`, `fila`,
   `revisar`.
3. Eval harness, mutation recipes, development and test cases, the two baselines. No model.
   **Done:** `src/avaliar_fontes.py`, `evals/`. See the eval design for the baseline results.
4. Prompt `fontes-v1` and the loop (Messages API with tool use, no framework). **Written,
   not yet run:** `prompts/fontes-v1.md`, `src/agente_fontes.py`. The agent's own gate turns a
   result into `inconclusivo` when a passage is not on any page opened in the run, a field is
   not allowed, a reference was not opened with status 200, or text changes without English.
   Model set by `FONTES_MODELO` (default `claude-sonnet-5-5`), key from `ANTHROPIC_API_KEY`.
5. First run on the live pages, approved by the author. **Done on 2 Dec 2026:**
   `src/verificacao.py`, `python3 src/manutencao.py verificar`. Per entry: same text as the
   approved copy and unchanged entry → `sem_mudanca` built by code, no model; no evidence yet
   (or the entry was edited by hand) → `prompts/primeira-v1.md`, which ties every sentence to a
   passage and may also propose a fix; otherwise → `fontes-v2` against the approved copy. A
   first item may be `entrada_afetada` or `pagina_movida`, because an entry can already be wrong
   on its first check. Approving an item also stores the approved page text in
   `data/manutencao/aprovadas/<id>.json` (committed): it is what the next check compares
   against. The first-verification mode has no eval set of its own; the author reads all 15
   items before approving.
6. Test round, results document, README, video, site.
