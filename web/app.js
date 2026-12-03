'use strict';

const form = document.querySelector('#formulario');
const field = document.querySelector('#pergunta');
const submit = document.querySelector('#consultar');
const output = document.querySelector('#resultado');
const start = document.querySelector('#inicio');
const status = document.querySelector('#status');
const themes = document.querySelector('#temas');
const navigation = document.querySelector('#navegacao-assuntos');
const workspace = document.querySelector('.workspace');
const dialog = document.querySelector('#dialogo');
let base = null;
let busy = false;

// Idioma de exibição. O português é a fonte verificada: a base e as páginas
// oficiais permanecem em português. O inglês traduz o que aparece na tela, a
// partir de /en.json; a busca aceita inglês pelo vocabulário de data/busca_en.json.
const PT = {
  titulo_pagina: 'Citizen Assist AI — orientação cidadã',
  placeholder_inicio: 'Ou escreva sua dúvida…',
  placeholder_outra: 'Faça outra pergunta…',
  placeholder_tente: 'Tente outra pergunta…',
  placeholder_buscando: 'Buscando orientação…',
  buscar: 'Buscar orientação',
  buscando: 'Buscando orientação',
  navegue: 'Navegue por assunto',
  ou_navegue: 'Ou navegue por assunto',
  tema_padrao: 'Orientação cidadã',
  escolha_de: 'Escolha uma orientação de {tema}.',
  abrir_fonte: 'Abrir fonte oficial ↗',
  abrir_fonte_aria: 'Abrir fonte oficial: {fonte} (nova aba)',
  rotulo_orientacao: 'Orientação',
  rotulo_antes: 'Antes de continuar',
  rotulo_fonte: 'Fonte oficial',
  verificado_em: 'Verificado em',
  desatualizado: 'Esta fonte foi verificada há mais de 90 dias. Reabra a referência antes de seguir a orientação.',
  formato_aria: 'Formato da resposta',
  compacta: 'Compacta',
  detalhada: 'Detalhada',
  leitura_compacta: 'Leitura compacta.',
  leitura_detalhada: 'Leitura detalhada.',
  encontrada: 'Orientação encontrada. Confira a fonte e os limites.',
  titulo_ambigua: 'Qual orientação você procura?',
  titulo_sem_resposta: 'Não encontramos uma orientação',
  titulo_invalida: 'Vamos reformular a pergunta?',
  titulo_privacidade: 'Proteja seus dados pessoais',
  titulo_generico: 'Confira a orientação',
  msg_ambigua: 'Escolha a opção que corresponde à sua dúvida.',
  consultando: 'Consultando a base de orientações.',
  erro_consulta_msg: 'Confira se o servidor local está aberto no Terminal. Depois, faça a consulta novamente.',
  voltar_pergunta: 'Voltar à pergunta',
  erro_consulta_titulo: 'Não foi possível concluir a consulta',
  erro_consulta_status: 'Não foi possível conectar ao servidor local.',
  erro_base_msg: 'Confira se o servidor local está aberto no Terminal e tente recarregar a página.',
  recarregar: 'Recarregar página',
  erro_base_titulo: 'Não foi possível carregar as orientações',
  erro_base_status: 'Orientações indisponíveis.'
};
const SUBTEMAS_PT = {
  acesso: 'Acesso à conta', confiabilidade: 'Níveis da conta', seguranca: 'Segurança',
  assinatura: 'Assinatura', cpf: 'CPF', identidade: 'Identidade', carteira: 'Carteira de Trabalho',
  seguro: 'Seguro-desemprego', abono: 'Abono salarial', emprego: 'Emprego'
};
let lang = 'pt';
let en = null;
// O que está na tela, para redesenhar ao trocar de idioma.
let view = { kind: 'home' };
let placeholderKey = 'placeholder_inicio';
const originals = new Map();

function t(key, values) {
  let text = (lang === 'en' && en?.ui[key]) || PT[key] || '';
  if (values) Object.keys(values).forEach(name => { text = text.replace('{' + name + '}', values[name]); });
  return text;
}

function recordText(record, fieldName) {
  return (lang === 'en' && en?.registros[record.id]?.[fieldName]) || record[fieldName];
}

function topicName(topic) {
  return (lang === 'en' && en?.temas[topic.id]) || topic.nome;
}

function serverMessage(result) {
  return (lang === 'en' && en?.mensagens[result.mensagem]) || result.mensagem;
}

function setPlaceholder(key) {
  placeholderKey = key;
  field.placeholder = t(key);
}

// Conteúdo recebido vira texto/nós. Nenhuma consulta ou resposta vira HTML.
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// Textos fixos com **destaque** viram nós <strong>, sem innerHTML.
function rich(node, text) {
  const parts = text.split('**');
  node.replaceChildren(...parts.map((part, index) => (index % 2 ? el('strong', '', part) : document.createTextNode(part))));
}

function applyStaticTexts() {
  document.documentElement.lang = lang === 'en' ? 'en' : 'pt-BR';
  document.title = t('titulo_pagina');
  document.querySelectorAll('[data-i18n]').forEach(node => {
    if (!originals.has(node)) originals.set(node, [...node.childNodes].map(child => child.cloneNode(true)));
    const text = lang === 'en' && en?.ui[node.dataset.i18n];
    if (text) rich(node, text);
    else node.replaceChildren(...originals.get(node).map(child => child.cloneNode(true)));
  });
  document.querySelectorAll('[data-i18n-attr]').forEach(node => {
    node.dataset.i18nAttr.split(';').forEach(pair => {
      const [attribute, key] = pair.split(':');
      const saved = 'pt' + attribute.replace(/[^a-z]/g, '');
      if (!(saved in node.dataset)) node.dataset[saved] = node.getAttribute(attribute);
      node.setAttribute(attribute, (lang === 'en' && en?.ui[key]) || node.dataset[saved]);
    });
  });
  document.querySelectorAll('[data-lang]').forEach(node => {
    node.setAttribute('aria-pressed', String(node.dataset.lang === lang));
  });
  themes.querySelectorAll('[data-tema]').forEach(node => {
    const topic = base?.temas.find(item => item.id === node.dataset.tema);
    if (topic) node.textContent = topicName(topic);
  });
  submit.querySelector('span').textContent = t(busy ? 'buscando' : 'buscar');
  field.placeholder = t(placeholderKey);
}

async function setLanguage(next) {
  if (next === lang || busy) return;
  if (next === 'en' && !en) {
    try {
      const response = await fetch('/en.json', { cache: 'no-store' });
      if (!response.ok) throw new Error('Tradução indisponível');
      en = await response.json();
    } catch (_) {
      return; // Sem o arquivo de tradução, a interface permanece em português.
    }
  }
  lang = next;
  applyStaticTexts();
  if (view.kind === 'theme') chooseTheme(view.id);
  else if (view.kind === 'result') renderResult(view.result);
  else if (view.kind === 'query-error') showQueryError();
  else if (view.kind === 'base-error') showBaseError();
}

function button(text, action, className = '') {
  const node = el('button', className, text);
  node.type = 'button';
  node.addEventListener('click', action);
  return node;
}

function themeName(id) {
  const topic = base?.temas.find(item => item.id === id);
  return topic ? topicName(topic) : t('tema_padrao');
}

function markTheme(id) {
  themes.querySelectorAll('[data-tema]').forEach(node => {
    node.setAttribute('aria-pressed', String(node.dataset.tema === id));
  });
}

function heading(title) {
  const head = el('div', 'result-heading');
  head.tabIndex = -1;
  head.append(el('h2', '', title));
  return head;
}

function display(head, body, announcement, mode = 'result') {
  start.hidden = true;
  output.hidden = false;
  workspace.dataset.view = mode;
  output.replaceChildren(head, body);
  navigation.hidden = !base;
  // A ordem de leitura e de Tab acompanha a posição visual da navegação.
  if (mode === 'browse') workspace.insertBefore(navigation, output);
  else form.after(navigation);
  document.querySelector('#temas-titulo').textContent = t(mode === 'browse' ? 'navegue' : 'ou_navegue');
  setPlaceholder('placeholder_outra');
  status.textContent = announcement;
  head.focus({ preventScroll: true });
  output.scrollIntoView({ block: 'nearest', behavior: 'auto' });
}

function showHome() {
  view = { kind: 'home' };
  markTheme(null);
  output.hidden = true;
  output.replaceChildren();
  start.hidden = false;
  workspace.dataset.view = 'home';
  navigation.hidden = true;
  form.after(navigation);
  setPlaceholder('placeholder_inicio');
  status.textContent = '';
  window.scrollTo(0, 0);
}

function option(record, showTopic = true) {
  const node = button('', () => consult({ id: record.id }), 'option');
  node.dataset.id = record.id;
  const title = el('span');
  title.append(el('strong', '', recordText(record, 'titulo')));
  if (showTopic) title.append(el('small', '', themeName(record.tema)));
  const arrow = el('b', '', '›');
  arrow.setAttribute('aria-hidden', 'true');
  node.append(title, arrow);
  return node;
}

function chooseTheme(id) {
  if (!base || busy) return;
  const topic = base.temas.find(item => item.id === id);
  if (!topic) return;
  view = { kind: 'theme', id };
  markTheme(id);
  const body = el('div', 'result-body');
  topic.subtemas.forEach(subtopic => {
    const records = base.orientacoes.filter(item => item.tema === id && item.subtema === subtopic);
    if (!records.length) return;
    const name = (lang === 'en' && en?.subtemas[subtopic]) || SUBTEMAS_PT[subtopic] || subtopic;
    body.append(el('h3', 'subtopic', name));
    const list = el('div', 'options');
    records.forEach(record => list.append(option(record, false)));
    body.append(list);
  });
  display(heading(topicName(topic)), body, t('escolha_de', { tema: topicName(topic) }), 'browse');
}

function sourceLink(record) {
  const link = el('a', 'source-link', t('abrir_fonte'));
  link.href = record.referencia;
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  link.setAttribute('aria-label', t('abrir_fonte_aria', { fonte: record.fonte }));
  return link;
}

function recordBody(result, mode) {
  const record = result.registros[0];
  const content = el('div', mode === 'B' ? 'detailed' : 'compact');
  // Os dois formatos apresentam os mesmos fatos da base, sem texto generativo.
  if (mode === 'B') content.append(el('h3', 'detail-label', t('rotulo_orientacao')));
  content.append(el('p', 'orientation', recordText(record, 'orientacao')));
  if (mode === 'B') content.append(el('h3', 'detail-label', t('rotulo_antes')));
  content.append(el('p', 'record-warning', recordText(record, 'aviso')));
  if (mode === 'B') content.append(el('h3', 'detail-label', t('rotulo_fonte')));
  const source = el('div', 'source');
  const checked = new Date(record.verificado_em + 'T12:00:00');
  const date = lang === 'en'
    ? checked.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })
    : checked.toLocaleDateString('pt-BR');
  const domain = new URL(record.referencia).hostname.replace(/^www\./, '').toUpperCase();
  source.append(el('p', 'source-date', domain + ' · ' + t('verificado_em') + ' ' + date), sourceLink(record));
  content.append(source);
  if (result.desatualizado) content.append(el('p', 'notice', t('desatualizado')));
  return content;
}

function renderResult(result) {
  view = { kind: 'result', result };
  if (result.status === 'respondida') {
    const record = result.registros[0];
    markTheme(record.tema);
    const head = heading(recordText(record, 'titulo'));
    const controls = el('select', 'format-select');
    controls.id = 'formato';
    controls.setAttribute('aria-label', t('formato_aria'));
    [['A', t('compacta')], ['B', t('detalhada')]].forEach(([value, label]) => {
      const choice = el('option', '', label);
      choice.value = value;
      controls.append(choice);
    });
    const body = el('div', 'result-body');
    body.append(recordBody(result, 'A'));
    controls.addEventListener('change', () => {
      body.replaceChildren(recordBody(result, controls.value));
      status.textContent = t(controls.value === 'A' ? 'leitura_compacta' : 'leitura_detalhada');
    });
    head.append(controls);
    display(head, body, t('encontrada'));
    return;
  }
  markTheme(null);
  const titleKeys = {
    ambigua: 'titulo_ambigua', sem_resposta: 'titulo_sem_resposta',
    invalida: 'titulo_invalida', privacidade: 'titulo_privacidade'
  };
  const title = t(titleKeys[result.status] || 'titulo_generico');
  const body = el('div', 'result-body');
  body.append(el('p', 'state-message', result.status === 'ambigua' ? t('msg_ambigua') : serverMessage(result)));
  if (result.registros.length) {
    const list = el('div', 'options');
    result.registros.forEach(record => list.append(option(record)));
    body.append(list);
  }
  display(heading(title), body, title);
  setPlaceholder('placeholder_tente');
}

function showQueryError() {
  view = { kind: 'query-error' };
  markTheme(null);
  const body = el('div', 'result-body');
  body.append(el('p', 'state-message', t('erro_consulta_msg')));
  body.append(button(t('voltar_pergunta'), () => field.focus(), 'retry'));
  display(heading(t('erro_consulta_titulo')), body, t('erro_consulta_status'));
}

function showBaseError() {
  view = { kind: 'base-error' };
  const body = el('div', 'result-body');
  body.append(el('p', 'state-message', t('erro_base_msg')));
  body.append(button(t('recarregar'), () => location.reload(), 'retry'));
  display(heading(t('erro_base_titulo')), body, t('erro_base_status'));
}

function resizeField() {
  field.style.height = 'auto';
  field.style.height = Math.min(field.scrollHeight, 180) + 'px';
}

function setBusy(value) {
  busy = value;
  document.querySelectorAll('[data-id], [data-tema], [data-lang], #consultar, #ver-assuntos, #formato').forEach(node => {
    node.disabled = value || !base;
  });
  submit.querySelector('span').textContent = t(value ? 'buscando' : 'buscar');
  if (value) {
    output.setAttribute('aria-busy', 'true');
    field.placeholder = t('placeholder_buscando');
  } else output.removeAttribute('aria-busy');
}

async function consult(value) {
  if (busy || !base) return;
  setBusy(true);
  status.textContent = t('consultando');
  // A pergunta sai do campo e não é replicada ou persistida pela interface.
  field.value = '';
  resizeField();
  try {
    const response = await fetch('/api/consulta', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(value), cache: 'no-store'
    });
    const result = await response.json();
    if (!response.ok) throw new Error('Consulta indisponível.');
    renderResult(result);
  } catch (_) {
    showQueryError();
  } finally {
    setBusy(false);
  }
}

async function initialize() {
  try {
    const response = await fetch('/api/base', { cache: 'no-store' });
    if (!response.ok) throw new Error('Base indisponível');
    base = await response.json();
    themes.replaceChildren();
    base.temas.forEach(topic => {
      const node = button(topicName(topic), () => chooseTheme(topic.id), 'theme');
      node.dataset.tema = topic.id;
      node.setAttribute('aria-pressed', 'false');
      themes.append(node);
    });
    setBusy(false);
  } catch (_) {
    showBaseError();
  } finally {
    themes.setAttribute('aria-busy', 'false');
  }
  // Quem abre com o navegador em outro idioma começa em inglês; o seletor
  // PT/EN do topo troca a qualquer momento. Nada é gravado no navegador.
  if (!(navigator.language || 'pt').toLowerCase().startsWith('pt')) await setLanguage('en');
}

form.addEventListener('submit', event => {
  event.preventDefault();
  if (base) consult({ pergunta: field.value });
});
field.addEventListener('input', resizeField);
field.addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    form.requestSubmit();
  }
});
document.querySelectorAll('#inicio [data-id]').forEach(node => {
  node.addEventListener('click', () => consult({ id: node.dataset.id }));
});
document.querySelector('#ver-assuntos').addEventListener('click', () => {
  if (base) chooseTheme(base.temas[0].id);
});
document.querySelectorAll('[data-lang]').forEach(node => {
  node.addEventListener('click', () => setLanguage(node.dataset.lang));
});
// A marca volta ao início sem recarregar, para manter o idioma escolhido.
document.querySelector('.brand').addEventListener('click', event => {
  if (!base || busy) return;
  event.preventDefault();
  showHome();
});
document.querySelector('#ajuda').addEventListener('click', () => dialog.showModal());
document.querySelector('#fechar-ajuda').addEventListener('click', () => dialog.close());
initialize();
