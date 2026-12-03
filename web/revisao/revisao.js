'use strict';
// Tela de revisão da fila. Lê /api/estado e /api/item; decide em /api/decisao.
// Quem assina a decisão é definido no servidor, não aqui.

const CLASSES = {
  primeira_verificacao: 'First check',
  sem_mudanca: 'No change',
  cosmetica: 'Wording only',
  fora_da_entrada: 'Page changed elsewhere',
  entrada_afetada: 'Entry affected',
  pagina_movida: 'Page moved',
  inconclusivo: 'Inconclusive',
};
const DECIDIR = new Set(['entrada_afetada', 'pagina_movida', 'inconclusivo']);
const CAMPOS = { orientacao: 'Guidance', aviso: 'Warning', referencia: 'Official page', fonte: 'Source name' };
const SITUACOES = { contradita: 'The page now says otherwise', sem_suporte: 'The page does not say this' };
const MESES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

const $ = id => document.getElementById(id);
// Idioma de exibição. A base e as páginas são em português; em inglês, as frases,
// os trechos e a nota do agente vêm de /traducoes.json, com o original no title.
let idioma = 'en';
let TRAD = {};
const tr = texto => (idioma === 'en' && texto && TRAD[texto]) || texto;
const titulo = i => (idioma === 'en' && i.titulo_en) || i.titulo;
function texto(tag, cls, original) {
  const n = el(tag, { class: cls, text: tr(original) });
  if (tr(original) !== original) { n.title = original; n.lang = 'en'; } else if (original) n.lang = 'pt-BR';
  return n;
}
let atual = null;
let ultimoItem = null;
let verTodos = false;
const VISIVEIS = 5;

const data = iso => {
  if (!iso) return '';
  const [a, m, d] = iso.slice(0, 10).split('-').map(Number);
  return `${d} ${MESES[m - 1]} ${a}`;
};
const hora = iso => { const d = new Date(iso); return isNaN(d) ? '' : d.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' }); };
const origem = o => !o ? '' : o === 'codigo' ? 'code, no model' : o === 'pessoa' ? 'person' : 'agent';
const plural = (n, s) => `${n} ${s}${n === 1 ? '' : 's'}`;

function el(tag, attrs = {}, ...filhos) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') n.className = v;
    else if (k === 'text') n.textContent = v;
    else n.setAttribute(k, v);
  }
  for (const f of filhos) if (f != null) n.append(f);
  return n;
}

async function api(caminho, corpo) {
  const opcoes = corpo ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corpo) } : {};
  const r = await fetch(caminho, opcoes);
  const dados = await r.json();
  if (!r.ok) throw new Error(dados.erro || 'Error');
  return dados;
}

function itemFila(i) {
  const pronto = i.estado === 'pronto';
  const b = el('button', { type: 'button', 'data-item': i.id_item, 'aria-current': String(atual === i.id_item) },
    el('span', { class: 'q-id', text: i.entrada }),
    el('span', { class: 'q-title', text: titulo(i) }),
    pronto ? null : el('span', { class: 'q-block', title: i.estado, text: 'blocked' }));
  b.addEventListener('click', () => abrir(i.id_item));
  return el('li', {}, b);
}

function renderEstado(e) {
  $('revisor').replaceChildren('Signed by ', el('strong', { text: e.revisor }));
  const emDia = e.entradas.filter(x => x.situacao === 'em_dia').length;
  $('resumo-fontes').textContent = `${emDia} of ${e.entradas.length} approved`;
  $('barra').style.width = `${(100 * emDia) / e.entradas.length}%`;

  const decidir = e.fila.filter(i => DECIDIR.has(i.classe));
  const confirmar = e.fila.filter(i => !DECIDIR.has(i.classe));
  $('g-decidir').hidden = !decidir.length;
  $('g-confirmar').hidden = !confirmar.length;
  $('c-decidir').textContent = decidir.length;
  $('c-confirmar').textContent = confirmar.length;
  $('fila-decidir').replaceChildren(...decidir.map(itemFila));
  const indiceAtual = confirmar.findIndex(i => i.id_item === atual);
  const limite = verTodos ? confirmar.length : Math.max(VISIVEIS, indiceAtual + 1);
  $('fila-confirmar').replaceChildren(...confirmar.slice(0, limite).map(itemFila));
  const mais = $('mais-confirmar');
  mais.hidden = confirmar.length <= limite && !verTodos || confirmar.length <= VISIVEIS;
  mais.textContent = verTodos ? 'Show fewer' : `Show ${confirmar.length - limite} more`;
  ultimoEstado = e;
  $('fila-vazia').hidden = e.fila.length > 0;

  $('c-hist').textContent = e.historico.length ? `· ${e.historico.length}` : '· none yet';
  // Uma linha por decisão: o quê à esquerda, a hora à direita. O nome só aparece
  // quando não é quem assina agora; o motivo de uma rejeição vem em bloco próprio.
  $('historico').replaceChildren(...e.historico.map(h => el('li', { class: 'h-item ' + h.decisao },
    el('span', { class: 'h-mark', 'aria-hidden': 'true' }),
    el('span', { class: 'h-what' },
      el('strong', { text: h.decisao === 'aprovado' ? 'Approved' : 'Rejected' }), ' ', h.entrada,
      h.por !== e.revisor ? el('span', { class: 'h-who', text: ` · ${h.por}` }) : null),
    el('time', { class: 'h-time', datetime: h.quando, text: hora(h.quando) }),
    h.motivo ? el('p', { class: 'h-reason', text: h.motivo }) : null)));
}

let ultimoEstado = null;

function resumo(d, removidas, adicionadas) {
  const daPagina = d.afirmacoes.filter(a => a.origem === 'pagina').length;
  switch (d.classe) {
    case 'entrada_afetada':
      if (removidas && !adicionadas) return `The page does not support ${plural(removidas, 'sentence')}. The agent proposes removing ${removidas === 1 ? 'it' : 'them'}.`;
      if (removidas) return `The page no longer supports ${plural(removidas, 'sentence')}. The agent proposes ${adicionadas === 1 ? 'a replacement' : plural(adicionadas, 'replacement')}, tied to the page.`;
      return 'The agent proposes a change, tied to the page.';
    case 'pagina_movida': return d.mudancas.length ? 'The page moved. The agent found the content at a new address.' : 'The page no longer serves this content. Fix the entry by hand.';
    case 'inconclusivo': return 'The check could not conclude. Discard it and check again later.';
    case 'sem_mudanca': return 'Same text as the approved copy. Nothing to change.';
    case 'cosmetica': return 'Only the wording of the page changed. Every sentence is still supported.';
    case 'fora_da_entrada': return 'The page changed, but not in anything this entry says.';
    default: return `All ${plural(daPagina, 'sentence')} about the service ${daPagina === 1 ? 'is' : 'are'} supported by the page.`;
  }
}

function linhaMudanca(tipo, conteudo, detalhe) {
  return el('div', { class: 'diff ' + tipo },
    el('span', { class: 'diff-mark', 'aria-hidden': 'true', text: tipo === 'sai' ? '−' : '+' }),
    el('div', {},
      texto('p', 'diff-text', conteudo),
      detalhe || null));
}

function renderMudancas(d) {
  const blocos = [];
  const ingles = [];
  let removidas = 0, adicionadas = 0;
  for (const m of d.mudancas) {
    if (m.campo === 'referencia' || m.campo === 'fonte') {
      blocos.push(el('p', { class: 'field', text: CAMPOS[m.campo] }),
        linhaMudanca('sai', m.antes), linhaMudanca('entra', m.depois));
      continue;
    }
    const antes = d.frases_atuais[m.campo] || [];
    const depois = d.afirmacoes.filter(a => a.campo === m.campo);
    const textosDepois = new Set(depois.map(a => a.texto));
    const sai = antes.filter(t => !textosDepois.has(t));
    const entra = depois.filter(a => !antes.includes(a.texto));
    const iguais = antes.length - sai.length;
    removidas += sai.length; adicionadas += entra.length;
    blocos.push(el('p', { class: 'field', text: CAMPOS[m.campo] }));
    for (const t of sai) {
      const marcada = d.marcadas.find(x => x.texto === t);
      const motivo = marcada ? SITUACOES[marcada.situacao] : '';
      blocos.push(linhaMudanca('sai', t, motivo ? el('p', { class: 'why', text: motivo }) : null));
    }
    for (const a of entra) {
      const porque = a.trecho
        ? el('p', { class: 'why' }, 'Page: “', texto('span', '', a.trecho), '”')
        : el('p', { class: 'why', text: 'The project’s own warning' });
      blocos.push(linhaMudanca('entra', a.texto, porque));
    }
    if (iguais) blocos.push(el('p', { class: 'same muted', text: `${plural(iguais, 'other sentence')} unchanged` }));
    if (m.ingles) ingles.push(`${CAMPOS[m.campo]}: ${m.ingles}`);
  }
  $('i-mudancas').replaceChildren(...blocos);
  $('b-ingles').hidden = !ingles.length;
  $('i-ingles').textContent = ingles.join('\n');
  return [removidas, adicionadas];
}

function renderEvidencias(d) {
  const daPagina = d.afirmacoes.filter(a => a.trecho).length;
  const proprias = d.afirmacoes.filter(a => a.origem === 'projeto').length;
  $('i-ev-resumo').textContent = `${plural(d.afirmacoes.length, 'sentence')} · ${daPagina} with a page passage` +
    (proprias ? ` · ${proprias} project ${proprias === 1 ? 'warning' : 'warnings'}` : '');
  $('i-frases').replaceChildren(...d.afirmacoes.map(a => {
    const pagina = Boolean(a.trecho);
    const linha = el('details', { class: 'ev' },
      el('summary', {},
        el('span', { class: 'ev-icon ' + (pagina ? 'ok' : 'proj'), 'aria-hidden': 'true', text: pagina ? '✓' : '•' }),
        texto('span', 'ev-text', a.texto)),
      pagina ? texto('p', 'passage', a.trecho) : el('p', { class: 'own', text: 'The project’s own warning. It does not depend on the page.' }));
    return el('li', {}, linha);
  }));
}

function renderItem(d) {
  atual = d.id_item;
  $('sem-item').hidden = true;
  $('item').hidden = false;
  $('barra-decisao').hidden = false;
  $('i-meta').textContent = `${d.entrada} · checked by ${origem(d.origem)} · page captured ${data(d.capturada_em)}`;
  ultimoItem = d;
  $('i-titulo').textContent = titulo(d);
  $('i-titulo').title = idioma === 'en' && d.titulo_en ? d.titulo : '';
  $('i-traduzido').hidden = idioma !== 'en';
  const tag = $('i-classe');
  tag.textContent = CLASSES[d.classe] || d.classe;
  tag.className = 'tag ' + d.classe;

  $('b-mudanca').hidden = !d.mudancas.length;
  const [removidas, adicionadas] = d.mudancas.length ? renderMudancas(d) : [0, 0];
  $('i-resumo').textContent = resumo(d, removidas, adicionadas);
  renderEvidencias(d);
  $('b-evidencias').open = !d.mudancas.length;
  $('i-nota').textContent = tr(d.nota);
  $('b-nota').open = false;

  const pronto = d.estado === 'pronto';
  $('i-portao').hidden = pronto;
  $('i-portao').textContent = pronto ? '' : 'Cannot be approved: ' + d.estado;
  $('i-pagina').href = d.pagina;
  $('i-data').replaceChildren('Check date ', el('span', { class: 'old', text: data(d.verificado_em) }), ' → ',
    el('strong', { text: data(d.capturada_em) }));
  $('aprovar').disabled = !pronto;
  $('rejeitar').disabled = false;
  $('caixa-rejeicao').hidden = true;
  $('motivo').value = '';
  $('rejeitar').textContent = pronto ? 'Reject' : 'Discard';
  $('retorno').textContent = '';
  $('retorno').className = 'feedback';
  $('detalhe').scrollTop = 0;
  for (const b of document.querySelectorAll('.queue button')) b.setAttribute('aria-current', String(b.dataset.item === atual));
}

async function abrir(id) {
  try { renderItem(await api('/api/item?id=' + encodeURIComponent(id))); }
  catch (e) { $('retorno').textContent = e.message; }
}

function trocarIdioma(novo) {
  idioma = novo;
  document.documentElement.lang = novo === 'en' ? 'en' : 'pt-BR';
  for (const b of document.querySelectorAll('.lang button')) b.setAttribute('aria-pressed', String(b.dataset.lang === novo));
  if (ultimoEstado) renderEstado(ultimoEstado);
  if (ultimoItem) {
    const aberto = $('b-evidencias').open, nota = $('b-nota').open;
    renderItem(ultimoItem);
    $('b-evidencias').open = aberto; $('b-nota').open = nota;
  }
}

async function carregar(abrirPrimeiro) {
  const e = await api('/api/estado');
  renderEstado(e);
  if (!e.fila.length) {
    $('item').hidden = true; $('barra-decisao').hidden = true;
    $('sem-item').hidden = false; $('sem-item').textContent = 'Nothing waiting. Every entry has an approved check.';
    return;
  }
  if (abrirPrimeiro && !e.fila.some(i => i.id_item === atual)) {
    const primeiro = e.fila.find(i => DECIDIR.has(i.classe)) || e.fila[0];
    await abrir(primeiro.id_item);
  }
}

async function decidir(decisao) {
  const corpo = { id_item: atual, decisao };
  if (decisao === 'rejeitar') corpo.motivo = $('motivo').value.trim();
  for (const b of ['aprovar', 'rejeitar']) $(b).disabled = true;
  const retorno = $('retorno');
  try {
    const r = await api('/api/decisao', corpo);
    retorno.className = 'feedback ok';
    retorno.textContent = r.decisao === 'aprovado'
      ? `Approved · checked ${data(r.verificado_em)}`
      : 'Rejected · nothing changed in the base';
    await new Promise(res => setTimeout(res, 1400));
    atual = null;
    await carregar(true);
  } catch (e) {
    retorno.className = 'feedback erro';
    retorno.textContent = e.message;
    $('rejeitar').disabled = false;
    $('aprovar').disabled = $('i-portao').hidden === false;
  }
}

$('mais-confirmar').addEventListener('click', () => { verTodos = !verTodos; if (ultimoEstado) renderEstado(ultimoEstado); });
$('aprovar').addEventListener('click', () => decidir('aprovar'));
$('rejeitar').addEventListener('click', () => {
  if ($('caixa-rejeicao').hidden) {
    $('caixa-rejeicao').hidden = false;
    $('rejeitar').textContent = 'Confirm';
    $('motivo').focus();
    return;
  }
  decidir('rejeitar');
});
$('motivo').addEventListener('keydown', ev => { if (ev.key === 'Enter') decidir('rejeitar'); });

for (const b of document.querySelectorAll('.lang button')) b.addEventListener('click', () => trocarIdioma(b.dataset.lang));

fetch('/traducoes.json').then(r => r.ok ? r.json() : {}).then(t => { TRAD = t.textos || {}; }).catch(() => {})
  .finally(() => carregar(true).catch(e => { $('sem-item').textContent = e.message; }));
