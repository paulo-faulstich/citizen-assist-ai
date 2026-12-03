# Citizen Assist AI

**People looking for a public service online often cannot tell which official page handles their
case.** Citizen Assist AI points them to the right Brazilian federal service: it matches a
question to one of 15 verified entries and answers with the guidance, the limit of what it can
say, the official source and the date that source was checked. When it has no entry, it says so.

> **Status:** working prototype, runnable locally. Not production software and not affiliated
> with any public agency. It started as an academic project for FIAP's Global Solution 2026.2
> (CitizenTech challenge) and is maintained here as a personal project. Despite the name, **no
> language model runs in it**: search and answers are deterministic. An AI assistant was used
> to build it; see [AI use](#ai-use).

![Answer screen: the guidance, a warning about personal data, the official GOV.BR source and the date it was checked](docs/screenshots/answer.png)

Walkthrough of the interface, in English, recorded on the local app:

https://github.com/user-attachments/assets/6a38c8da-7222-4a9e-a8ec-0c52d32b6cf6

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

**Source maintenance (in progress).** [`src/manutencao.py`](src/manutencao.py) reopens the 14
official pages and keeps a queue where a person ties each sentence of an entry to a passage of
the page and approves the new check date. It is the only code that opens the network, and the
answer path never imports it (a test checks this). An agent that proposes these updates is
being built; see [`docs/maintenance-agent.md`](docs/maintenance-agent.md).

## Languages

The interface has a **PT / EN** switch in the header. It opens in English unless the browser
is set to Portuguese, and the choice is not stored.

English is a display layer in [`web/en.json`](web/en.json): interface text plus a translation
of each entry's title, guidance and warning. Portuguese remains the verified source. That has
three consequences:

- Typed questions are matched **in Portuguese only**. In English, the shortcuts and the topic
  browser reach all 15 entries.
- The official sources are Brazilian government pages in Portuguese.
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
python3 -m unittest discover -s tests -v    # 135 tests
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
2. The base does not update itself. Every entry needs a person to reopen the source before
   the check date changes. A recent date or a live link is not proof the content is right.
3. English search. Each entry would need English keywords and its own test set.
4. Tests with real users and screen readers: task time, success without help and whether the
   warnings are understood.

The prototype does not assess eligibility, payments, real registration data or legal
situations.

## AI use

No model is called at runtime. During development an AI assistant helped research the official
sources, organise the 15 entries, implement the web interface, prepare the tests and write the
documentation. The entries were first checked against the official pages on 8 Nov 2026 with the
assistant's help. On 2 Dec 2026 the author re-checked all 15 against the live pages through the
maintenance queue: the agent proposed the passage behind each sentence and he approved each
entry. Two were redone by hand after rejecting the agent's item, and one guidance text (D05)
was corrected because its page does not mention scheduling. The record is in
`data/evidencias.json` and `data/manutencao/historico.jsonl`. The engine was validated with the
automated tests and the review described above.

## Layout

```text
src/                  engine, CLI, web server and evaluation
  sistema.py          entry point
  assistente.py       loading, validation, search and the two answer formats
  avaliar.py          metrics and scripted tasks
  servidor_web.py     HTTP API restricted to loopback
web/                  HTML, CSS, JavaScript, icon and the English display layer
data/                 knowledge base and synthetic questions
docs/                 sources, results and screenshots
tests/                behaviour, CLI, web and review regressions
```

## License

[MIT](LICENSE)
