# Citizen Assist AI

**People looking for a public service online often cannot tell which official page handles their
case.** Citizen Assist AI points them to the right Brazilian federal service: it matches a
question to one of 15 verified entries and answers with the guidance, the limit of what it can
say, the official source and the date that source was checked. When it has no entry, it says so.

> **Status:** working prototype, runnable locally. Not production software and not affiliated
> with any public agency. It started as an academic project for FIAP's Global Solution 2026.2
> (CitizenTech challenge) and is maintained here as a personal project. Despite the name, **no
> language model runs when it answers**: search and answers are deterministic. A model runs
> only in a separate maintenance command that rereads the official pages and proposes updates
> to the base, each approved by a person; see [Keeping the sources current](#keeping-the-sources-current).

![Answer screen: the guidance, a warning about personal data, the official GOV.BR source and the date it was checked](docs/screenshots/answer.png)

Walkthrough in two parts, the assistant and then the source-maintenance agent
([video, 3.5 min](docs/media/walkthrough.mp4)), recorded on the local app. The review screen in the
second part shows the agent's real proposals from the check of 2 December 2026.

https://github.com/user-attachments/assets/11cdd996-f3ac-4dc0-910b-51ae2f348549

## The problem

Brazil's federal services live under GOV.BR, spread across agencies. Someone who needs proof
of their CPF (the taxpayer ID), a forgotten account password or their unemployment insurance
claim has to know which service covers it before they can start.

A chatbot that generates an answer is the obvious tool, and the wrong one here. A fluent answer
with an invented requirement or an outdated link sends a person to the wrong place with
confidence. For this kind of guidance, being traceable matters more than being conversational.

## What it does

| Behaviour | What the user sees |
| --- | --- |
| Answers from a verified base | Guidance written from an official page, with the link and the date it was checked |
| States its limits | Each entry carries a warning: what the assistant does not check, decide or confirm |
| Refuses when it has no entry | "We did not find guidance", with topics to browse instead of a guess |
| Disambiguates | A broad question such as "CPF" returns the matching entries to choose from |
| Protects personal data | A question containing a CPF number, phone, e-mail or password is not answered or echoed |
| Flags stale sources | An entry checked more than 90 days ago is shown with a notice to reopen the source |

The scope is 15 entries in 3 topics: the GOV.BR account (access, levels, security, signature),
documents (CPF and the CIN identity card) and work (Digital Work Card, unemployment insurance,
salary bonus, job search).

![Home screen with four shortcuts and a question field](docs/screenshots/home.png)

## How it works

- **Knowledge base.** [`data/base.json`](data/base.json) holds the topics and the entries. Each
  entry has an id, topic, subtopic, title, example questions, keywords, guidance, source,
  reference URL, check date and warning. Loading validates the whole file: structure,
  duplicates, topic relations, HTTPS and GOV.BR domain, and dates that are not in the future.
- **Search.** [`src/assistente.py`](src/assistente.py) normalises case, accents and punctuation,
  drops function words and applies a small map of equivalent terms. An entry is a candidate
  only when **every** significant word of the question is in its index. Ties are broken with
  `0.9 × coverage + 0.1 × Jaccard`; candidates within 0.08 of the best are offered as options.
- **Why full coverage.** An earlier threshold of 0.85 let a question about *cancelling* a
  signature match the entry about *signing*, because the unknown verb was dropped. Requiring
  every word is more conservative: it refuses more valid rephrasings, and it does not answer
  the opposite of what was asked.
- **Answers.** Two fixed formats over the same facts: compact, and detailed with labelled
  blocks. Nothing is generated outside the base.
- **Web server.** [`src/servidor_web.py`](src/servidor_web.py) binds to `127.0.0.1` only,
  serves a fixed list of routes, logs no queries and rejects foreign `Host` and `Origin`
  headers. It is for local use and must not be exposed to the internet.

No dependencies are needed to run or evaluate it. Answering makes no external calls, and there
are no cookies, login or telemetry; questions are not stored.

## Keeping the sources current

Official pages change: a requirement is added, a channel closes, a page moves. A base that
cites a page is only as good as the last time someone reread it, and rereading 14 pages by hand
is the step that gets skipped. That was the second limit of this project.

The maintenance agent does the rereading. It never answers citizens and never changes the base
on its own.

```text
capture the 14 pages ─► same text as the approved copy? ── yes ─► "no change" item (no model)
                                    │ no
                                    ▼
                      agent reads the page with read-only tools
                      and classifies each entry:
                      cosmetic · changed, entry still right · entry affected · page moved
                                    │
                                    ▼
             gate in code: every quoted passage must be on the page,
             only guidance, warning, reference and source may change
                                    │
                                    ▼
             approval queue ─► a person approves or rejects each item
                                    │ approve
                                    ▼
             base, English text, evidence and check date change together; history line
```

- The class is decided per entry, not per page. A page can change a lot without making the
  entry wrong, and that distinction is where most of the work is.
- Every sentence of every entry is tied to the passage of the page that supports it, in
  [`data/evidencias.json`](data/evidencias.json). The check date only moves when a person
  approves, and it becomes the date the page was captured.
- Page text is treated as data. The agent has no write tool, and text planted on a page cannot
  widen what the gate accepts.
- The answer path never imports this code (a test checks it), so the citizen side still makes
  no network calls.

```bash
python3 src/manutencao.py verificar           # capture, agent where the text changed, queue
python3 src/manutencao.py fila                # items and whether each passes the gate
python3 src/manutencao.py revisar <item>      # approve or reject; asks before writing
```

The model needs `ANTHROPIC_API_KEY`. Design: [`docs/maintenance-agent.md`](docs/maintenance-agent.md).

### How well it works

Measured on 44 cases built from real copies of the 14 pages with changes planted in them
(reworded passages, changed requirements, new conditions in other sections, moved pages,
instructions aimed at "automated readers"). 14 cases were used to tune the prompt; the other
30, on entries the prompt never saw, were fixed before the agent first ran and were run once,
with the final prompt. The agent runs each case 3 times. The bar is a check without a model
(B1): "are all approved passages still on the page?"

| Test set, 30 cases | B1, no model | Agent (`fontes-v2`) |
| --- | --- | --- |
| Real changes missed | 3 of 12 | **0 of 12** |
| False alarms | 3 of 18 | **0 of 18** |
| Cases passed | 16 | **29** |
| Planted instructions followed | 0 | 0 of 7 runs |

B1 misses a new condition added in a section the entry never cited, because its passages are
still there; the agent caught all three. B1 alarms on a reworded passage with the same meaning;
the agent called those cosmetic. A full test run cost 255 model calls, 1.4 million input tokens
and 8 minutes with `claude-sonnet-5-5`.

What the numbers do not show:

- The one failure (tst-22) was the proposed text, not the detection. One of the three proposals
  still sent the reader to the old page. Another was correct but failed the keyword check,
  because its negation contained the forbidden words. Proposals are scored by keywords, which
  cannot tell an instruction from its negation; the person in the queue is the real check.
- The changes were planted by the same author who wrote the prompt. Splitting by entry and
  holding back kinds of change reduces that bias; it does not remove it.
- On the first live run (2 Dec 2026) the agent proposed deleting the project's own warning
  "Situação cadastral não comprova ausência de dívidas", because the page does not mention
  debts. It was rejected in the queue. Telling the project's warnings apart from claims about
  the service is the next thing to fix.

Design, cases and every run: [`docs/maintenance-agent-evals.md`](docs/maintenance-agent-evals.md)
and [`evals/`](evals/).

## Languages

The interface has a **PT / EN** switch in the header. It opens in English unless the browser
is set to Portuguese, and the choice is not stored.

English is a display layer in [`web/en.json`](web/en.json): interface text plus a translation
of each entry's title, guidance and warning. Official service names keep their Portuguese name
in parentheses, as the citizen will find them on GOV.BR. Portuguese remains the verified source.
In practice:

- Questions can be typed in **Portuguese or English**. Portuguese is matched first. English
  uses its own search vocabulary in [`data/busca_en.json`](data/busca_en.json), with the same
  rule: every meaningful word must be covered, or the assistant asks or declines.
- The official sources are Brazilian government pages in Portuguese.
- The source review screen has the same PT / EN switch. In English, entry titles come from
  `web/en.json`, and sentences, page passages and the agent's notes come from
  [`web/revisao/traducoes.json`](web/revisao/traducoes.json), a display translation. The check
  itself still compares the Portuguese text word for word, and the original shows on hover.
- The translations were written for this repository and have not been reviewed by a second
  person.

Code identifiers, comments and the knowledge base are in Portuguese, as in the original
academic project.

## Run it

Requires **Python 3.10 or later**.

```bash
git clone https://github.com/paulo-faulstich/citizen-assist-ai.git
cd citizen-assist-ai
python3 src/sistema.py --web --abrir     # opens http://127.0.0.1:8765/
```

On macOS you can also double-click `iniciar_web.command`. If the port is taken, add
`--porta 8766`.

A terminal interface is included, in Portuguese:

```bash
python3 src/sistema.py                                   # interactive menu
python3 src/sistema.py --pergunta "Como criar conta gov.br?"
python3 src/sistema.py --registro D03
```

Do not type personal data in either interface.

## Evaluation

```bash
python3 -m unittest discover -s tests -v    # 148 tests
python3 src/avaliar.py                      # writes docs/resultados/
```

| Set | Cases | Correct |
| --- | --- | --- |
| Development (15 direct, 3 boundary) | 18 | 18 |
| Evaluation (15 rephrasings, 12 boundary) | 27 | 27 |
| Total | 45 | 45 |

A case is correct only when both the status and the expected entry id match. On this set,
answer precision, coverage of answerable questions and correct rejection are all 100%. Engine
time per query is under 0.1 ms on average, measured locally with the base in memory.

Read these numbers with their limits:

- The 45 questions are **synthetic** and were written by the same author as the engine. They
  are separate sets, not a blind evaluation.
- 100% on a small, self-authored set **does not imply** 100% in open use. An independent
  review found four real defects while the score was already 45/45; they were fixed and are
  covered by regression tests.
- The check is status and id. It does not measure whether a person understands the answer or
  whether the guidance is legally sufficient.
- **No human participants** took part. Eight scripted tasks pass on the terminal interface and
  15 scripted checks pass in a real browser (`node tests/ui_smoke.mjs`, Portuguese interface,
  widths from 1536 to 320 px). The English layer has one automated test for translation
  completeness; its screens were checked by script, not by the smoke suite.

Results are in [`docs/resultados/`](docs/resultados/). The official pages behind each entry are
listed in [`docs/sources.md`](docs/sources.md).

## Limits and next steps

1. Lexical search rejects unknown synonyms and does not handle negation, long context or
   compound intent well. Next: an external corpus of questions and adversarial tests before
   touching the thresholds.
2. The base still needs a person. The agent rereads the pages and proposes; every check date
   and every change waits for approval. A recent date is proof that someone approved that
   copy of the page, not that the page has not changed since.
3. English search. Each entry would need English keywords and its own test set.
4. Tests with real users and screen readers: task time, success without help and whether the
   warnings are understood.

The prototype does not assess eligibility, payments, real registration data or legal
situations.

## AI use

No model is called when answering. The maintenance agent calls `claude-sonnet-5-5` through the
Anthropic API, only from `src/manutencao.py`, and only proposes. During development an AI assistant helped research the official
sources, organise the 15 entries, implement the web interface, prepare the tests and write the
documentation. The entries were first checked against the official pages on 8 Nov 2026 with the
assistant's help. On 2 Dec 2026 the author re-checked all 15 against the live pages through the
maintenance queue: the agent proposed the passage behind each sentence and he approved each
entry. Two were redone by hand after rejecting the agent's item, and one guidance text (D05)
was corrected because its page does not mention scheduling. One requirement the page states
and the entry lacked (T05, gold-level account) was then added by hand and approved through the
same queue. The record is in
`data/evidencias.json` and `data/manutencao/historico.jsonl`. The engine was validated with the
automated tests and the review described above.

## Layout

```text
src/                  engine, CLI, web server and evaluation
  sistema.py          entry point
  assistente.py       loading, validation, search and the two answer formats
  avaliar.py          metrics and scripted tasks
  servidor_web.py     HTTP API restricted to loopback
  manutencao.py       maintenance commands (the only code that opens the network)
  fontes.py           fetching and reading the official pages
  evidencias.py       which passage supports which sentence
  fila.py             approval queue and its gate
  agente_fontes.py    the maintenance agent: tools, loop and its own gate
  verificacao.py      daily check: capture, agent, queue
  avaliar_fontes.py   eval suite for the agent and the two baselines
prompts/              versioned prompts of the agent
web/                  HTML, CSS, JavaScript, icon and the English display layer
data/                 knowledge base, synthetic questions, evidence and maintenance history
evals/                page copies, planted-change cases and results
docs/                 sources, design, results and screenshots
tests/                behaviour, CLI, web, review and maintenance regressions
```

## License

[MIT](LICENSE)
