# Copies of the official pages

These are the 14 official GOV.BR pages behind the 15 entries of `data/base.json`, as fetched by
`python3 src/manutencao.py capturar` on 2 Dec 2026. Each file is the HTML exactly as the site
served it. Addresses are in [`indice.json`](indice.json).

They are here so the maintenance eval suite can run without the network and on the same pages
every time. The suite never writes a modified page: planted changes are applied in memory from
the recipes in `evals/casos/`.

Source: Portal GOV.BR (www.gov.br), Government of Brazil. The site states that all of its
content is published under the [Creative Commons Attribution-NoDerivs 3.0 Unported
licence](https://creativecommons.org/licenses/by-nd/3.0/deed.pt_BR). These copies are not
official, may be out of date, and are not endorsed by any public agency.
