// Verificação opcional de interface. O aplicativo continua exigindo apenas Python.
// NODE_MODULES_DIR=/caminho/node_modules node tests/ui_smoke.mjs [URL] [pasta de saída]
import { createRequire } from 'node:module';
import { mkdirSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
const require = createRequire(process.env.NODE_MODULES_DIR ? `${process.env.NODE_MODULES_DIR}/` : import.meta.url);
const { chromium } = require('playwright');
const url = process.argv[2] || 'http://127.0.0.1:8765/';
const dir = resolve(process.argv[3] || 'docs/resultados/web-glass');
mkdirSync(dir, { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined });
const results = [];
const desktop = { width: 1536, height: 1024 };
const mobile = { width: 390, height: 844 };
const check = (value, message) => { if (!value) throw new Error(message); };
async function test(name, steps, viewport = desktop, expectNetworkError = false) {
  const context = await browser.newContext({ viewport, locale: 'pt-BR', reducedMotion: 'reduce' });
  const page = await context.newPage();
  page.setDefaultTimeout(5000);
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('console', m => { if (m.type() === 'error' && !expectNetworkError) errors.push(m.text()); });
  try {
    await page.goto(url);
    await page.waitForFunction(() => !document.querySelector('#consultar').disabled);
    await steps(page);
    check(!errors.length, `Erros de navegador: ${errors.join('; ')}`);
    results.push({ tarefa: name, sucesso: true });
  } catch (error) {
    results.push({ tarefa: name, sucesso: false, detalhe: error.message });
  } finally { await context.close(); }
}
async function ask(page, text) {
  await page.locator('#pergunta').fill(text);
  await page.locator('#pergunta').press('Enter');
  await page.waitForFunction(() => !document.querySelector('#resultado').hidden && !document.querySelector('#resultado').hasAttribute('aria-busy'));
}
async function noOverflow(page) {
  check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'Rolagem horizontal');
}
async function home(page) {
  await page.getByRole('link', { name: 'Citizen Assist AI, início' }).click();
  await page.waitForFunction(() => !document.querySelector('#consultar').disabled);
}

await test('Início: quatro atalhos, Ajuda e navegação explícita por assunto', async page => {
  check(await page.getByRole('heading', { name: 'Como posso ajudar você?' }).isVisible(), 'Título inicial ausente');
  check(await page.locator('#inicio [data-id]').count() === 4, 'Esperados quatro atalhos');
  check(await page.getByRole('button', { name: 'Ver todos os assuntos' }).isVisible(), 'Acesso aos assuntos ausente');
  await noOverflow(page);
  await page.screenshot({ path: `${dir}/inicio-desktop.png`, fullPage: true });
});
if (!(process.argv.includes('--fail-fast') && results.some(r => !r.sucesso))) {
  await test('1280×800: propósito explícito e consulta visível sem rolar a página', async page => {
    check((await page.locator('.header').textContent()).includes('Orientação sobre serviços públicos digitais'), 'Propósito ausente no topo');
    const privacy = await page.locator('#privacidade').boundingBox();
    check(privacy.y + privacy.height <= 800, 'Consulta ou orientação de privacidade fora da primeira tela');
    await noOverflow(page);
    await page.screenshot({ path: `${dir}/inicio-notebook.png`, fullPage: true });
  }, { width: 1280, height: 800 });
  for (const [id, title] of [['G02', 'Recuperar senha GOV.BR'], ['D03', 'Emitir comprovante de inscrição no CPF'], ['T01', 'Acessar a Carteira de Trabalho Digital'], ['T04', 'Consultar informações do abono salarial']]) {
    await test(`Atalho ${id}: resposta, fonte e data`, async page => {
      await page.locator(`#inicio [data-id="${id}"]`).click();
      await page.waitForFunction(() => !document.querySelector('#resultado').hidden);
      const actual = await page.locator('#resultado h2').textContent();
      // Os títulos canônicos vêm da base pública, evitando depender de abreviações dos atalhos.
      const data = await (await page.request.get(`${url}api/base`)).json();
      check(actual === data.orientacoes.find(r => r.id === id).titulo, `Título inesperado: ${actual} (${title})`);
      check((await page.locator('#resultado .source-link').getAttribute('href')).startsWith('https://www.gov.br/'), 'Fonte oficial ausente');
      check((await page.locator('#resultado').textContent()).includes('Verificado em'), 'Data ausente');
      check(await page.locator('#pergunta').inputValue() === '', 'Campo não foi limpo');
      if (id === 'G02') await page.screenshot({ path: `${dir}/resposta-desktop.png`, fullPage: true });
    });
  }
  await test('Navegação hierárquica alcança as 15 orientações e retorna ao início', async page => {
    const data = await (await page.request.get(`${url}api/base`)).json();
    await page.getByRole('button', { name: 'Ver todos os assuntos' }).click();
    check(await page.locator('#temas button').count() === 3, 'Três assuntos indisponíveis');
    const visited = new Set();
    for (const topic of data.temas) {
      await page.locator(`#temas [data-tema="${topic.id}"]`).click();
      check(await page.locator('#resultado .subtopic').count() > 0, 'Subtemas ausentes');
      for (const record of data.orientacoes.filter(r => r.tema === topic.id)) {
        await page.locator(`#resultado [data-id="${record.id}"]`).click();
        await page.waitForFunction(title => document.querySelector('#resultado h2')?.textContent === title, record.titulo);
        visited.add(record.id);
        await page.locator(`#temas [data-tema="${topic.id}"]`).click();
      }
    }
    check(visited.size === 15, 'Nem todas as orientações foram alcançadas');
    await home(page);
    check(await page.locator('#inicio').isVisible(), 'Retorno ao início falhou');
  });
  await test('Compacta e Detalhada mantêm orientação, aviso, fonte e data', async page => {
    await ask(page, 'Como recuperar senha da conta gov.br?');
    const original = await page.locator('.orientation').textContent();
    const warning = await page.locator('.record-warning').textContent();
    const source = await page.locator('.source-link').getAttribute('href');
    await page.getByLabel('Formato da resposta').selectOption('B');
    check(await page.locator('.orientation').textContent() === original, 'Orientação mudou');
    check(await page.locator('.record-warning').textContent() === warning, 'Aviso mudou');
    check(await page.locator('.source-link').getAttribute('href') === source, 'Fonte mudou');
    check((await page.locator('#resultado').textContent()).includes('Antes de continuar'), 'Rótulos detalhados ausentes');
  });
  await test('Sem resultado orienta reformulação e navegação por assunto', async page => {
    await ask(page, 'Como renovar meu passaporte?');
    check((await page.locator('#resultado h2').textContent()).includes('Não encontramos'), 'Estado vazio ausente');
    check(await page.locator('#temas button').count() === 3, 'Recuperação por assuntos ausente');
    await page.screenshot({ path: `${dir}/sem-resultado-desktop.png`, fullPage: true });
  });
  await test('Pergunta ampla oferece escolhas; entrada vazia permite tentar novamente', async page => {
    await ask(page, 'CPF');
    check(await page.locator('#resultado .option').count() > 1, 'Ambiguidade não oferece escolhas');
    await page.locator('#resultado .option').first().click();
    await page.waitForSelector('.source-link');
    await ask(page, '');
    check((await page.locator('#resultado h2').textContent()).includes('reformular'), 'Entrada vazia não orienta recuperação');
  });
  await test('Privacidade: limpa dado sintético, não ecoa e não persiste', async page => {
    await ask(page, 'Meu CPF é 123.456.789-00');
    check((await page.locator('#resultado h2').textContent()).includes('dados pessoais'), 'Barreira de privacidade ausente');
    check(!(await page.locator('body').textContent()).includes('123.456.789-00'), 'Dado ecoado');
    check(await page.locator('#pergunta').inputValue() === '', 'Dado permanece no campo');
    check(await page.evaluate(() => localStorage.length + sessionStorage.length) === 0, 'Armazenamento inesperado');
    check((await page.context().cookies()).length === 0, 'Cookie inesperado');
  });
  await test('Ajuda abre e fecha por Escape; consulta por teclado leva foco à resposta', async page => {
    await page.getByRole('button', { name: 'Ajuda', exact: true }).click();
    check(await page.locator('#dialogo').evaluate(n => n.open), 'Ajuda não abriu');
    await page.keyboard.press('Escape');
    check(!(await page.locator('#dialogo').evaluate(n => n.open)), 'Ajuda não fechou');
    await ask(page, 'Como emitir comprovante do CPF?');
    check(await page.evaluate(() => document.activeElement.classList.contains('result-heading')), 'Foco fora da resposta');
  });
  await test('Falha de conexão permite nova consulta sem guardar a pergunta', async page => {
    await page.route('**/api/consulta', route => route.abort());
    await ask(page, 'Como criar conta gov.br?');
    check((await page.locator('#resultado h2').textContent()).includes('Não foi possível'), 'Erro não informado');
    await page.unroute('**/api/consulta');
    await ask(page, 'Como emitir comprovante do CPF?');
    await page.waitForSelector('.source-link');
  }, desktop, true);
  for (const viewport of [mobile, { width: 320, height: 720 }]) {
    await test(`Tela de ${viewport.width}px: início, resposta e assuntos sem corte horizontal`, async page => {
      await noOverflow(page);
      if (viewport.width === 390) await page.screenshot({ path: `${dir}/inicio-mobile.png`, fullPage: true });
      await page.locator('#inicio [data-id="G02"]').click();
      await page.waitForSelector('.source-link');
      await noOverflow(page);
      if (viewport.width === 390) await page.screenshot({ path: `${dir}/resposta-mobile.png`, fullPage: true });
      await page.locator('#temas [data-tema="trabalho"]').click();
      await noOverflow(page);
    }, viewport);
  }
}
await browser.close();
const report = { verificado_em: new Date().toISOString(), metodo: 'Roteiro automatizado em Chromium/Playwright; não é pesquisa com usuários.', participantes_humanos: 0, total: results.length, concluidas: results.filter(r => r.sucesso).length, viewports: [desktop, { width: 1280, height: 800 }, mobile, { width: 320, height: 720 }], tarefas: results, limites: ['Sem leitor de tela ou participantes humanos.', 'Safari e Firefox não testados.'] };
writeFileSync(`${dir}/usabilidade-web.json`, JSON.stringify(report, null, 2) + '\n');
console.log(`${report.concluidas}/${report.total} verificações aprovadas`);
for (const result of results.filter(r => !r.sucesso)) console.log(`FALHOU: ${result.tarefa}: ${result.detalhe}`);
if (report.concluidas !== report.total) process.exitCode = 1;
