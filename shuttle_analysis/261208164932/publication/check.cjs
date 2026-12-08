const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const origin = process.argv[2];
const output = process.argv[3];
const release = 'V261208164932';
const reference = 'V261125170855';
const options = {headless:true};
if (process.env.SNU_CHROME_PATH) options.executablePath = process.env.SNU_CHROME_PATH;

async function verify(page, width) {
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(origin + '/?day=tue&scenario=peak&minute=923', {waitUntil:'domcontentloaded'});
  await page.waitForFunction(() => !document.getElementById('play-button').disabled);
  assert.match(await page.title(), /V13/);
  assert.equal(await page.locator('#load-section option').count(), 143);
  const queue = await page.locator('#stop-queue').innerText();
  const parked = await page.locator('#parked-load').innerText();
  assert.match(parked, /승차 위치 2대/);
  const old = await page.context().newPage();
  await old.goto(origin + '/' + reference + '/?day=tue&scenario=peak&minute=923', {waitUntil:'domcontentloaded'});
  await old.waitForFunction(() => !document.getElementById('play-button').disabled);
  assert.match(await old.title(), /V12/);
  assert.equal(await old.locator('#stop-queue').innerText(), queue);
  assert.equal(await old.locator('#parked-load').innerText(), parked);
  await old.close();
  if (width < 700) {
    await page.locator('#lab-sheet-toggle').click();
    await page.locator('#lab-tab-stops').click();
  }
  const stop = await page.locator('#stop-select option').evaluateAll(xs => xs.find(x=>x.textContent.includes('21275')).value);
  await page.locator('#stop-select').selectOption(stop);
  await page.locator('.load-browser summary').click();
  assert(await page.locator('#load-estimate').isVisible());
  const meta = await page.evaluate(async (id) => (await fetch('/'+id+'/release.json')).json(),release);
  const index = meta.edges.findIndex(e=>e.origin==='120000173' && meta.routes[e.route]==='5511');
  await page.locator('#load-section').selectOption(String(index));
  const cases = [];
  for (const [day, scenario, time] of [['tue','peak','17:00:00'],['thu','regular','19:10:00'],['fri','peak','20:00:00']]) {
    // The mobile view keeps settings in a separate tab.
    if (width < 700) await page.locator('#lab-tab-settings').click();
    await page.locator('#weekday').selectOption(day);
    await page.locator('#scenario').selectOption(scenario);
    await page.waitForFunction(([d,s]) => !document.querySelector('#play-button').disabled &&
      document.querySelector('#city-history').dataset.selection?.startsWith(s+'-'+d+'/'),[day,scenario]);
    const clock = page.locator('#time-input');
    await clock.evaluate((el,t) => {el.value=t; el.dispatchEvent(new Event('change',{bubbles:true}));},time);
    if (width < 700) await page.locator('#lab-tab-stops').click();
    const hour = Number(time.slice(0,2));
    const data = await page.evaluate(async (url) => (await fetch(url)).json(),'/' + release + '/' + scenario + '-' + day + '.json');
    const expected = new Intl.NumberFormat('ko-KR',{maximumFractionDigits:1}).format(data.loads[index][hour])+'명/대';
    await page.waitForFunction(v => document.querySelector('#load-estimate').textContent.includes(v),expected);
    const summary = await page.locator('#city-history').innerText();
    assert(summary.includes(expected) && summary.includes('5511'));
    if (day==='thu') {
      assert.match(await page.locator('#engineering-boardings').innerText(),/208명/);
      assert(await page.locator('#engineering-boardings').isVisible());
    } else assert(await page.locator('#engineering-boardings').isHidden());
    cases.push({day,scenario,time,expected});
  }
  const sample = await page.context().newPage();
  await sample.goto(origin + '/?day=thu&scenario=peak&minute=1140&validation=120000173', {waitUntil:'domcontentloaded'});
  const value = (id, expected) => sample.waitForFunction(([k,v]) => {
    const node = document.getElementById('validation-'+k);
    return node.offsetWidth && node.textContent.includes(v);
  }, [id,expected]);
  await value('wape','41.98%');
  await value('status','42회');
  await value('forecast','8.52명/대');
  assert.equal(await sample.locator('#validation-stop option').count(),53);
  assert.equal(await sample.locator('#validation-time option').count(),49);
  await sample.locator('#validation-time').selectOption('34');
  await value('wape','98.17%');
  await value('mae','8.17명/대');
  await sample.locator('#validation-time').selectOption('0');
  await value('status','예측이 없습니다');
  await sample.locator('#validation-time').selectOption('2');
  await value('status','표본이 없습니다');
  assert(await sample.locator('#validation-measurements').isHidden());
  await sample.locator('#validation-time').selectOption('');
  await sample.locator('#validation-period').selectOption('day');
  await value('wape','41.94%');
  await sample.locator('#validation-route').selectOption('100100250/12');
  await value('wape','48.78%');
  await value('status','3회');
  await sample.locator('#validation-stop').selectOption('120000041');
  await value('status','도착점');
  // A popup follows its marker's platform, independently of the manual lookup.
  await sample.locator('[data-stop-group="city|120000173"]').dispatchEvent('click');
  await sample.waitForFunction(() => [...document.querySelectorAll('.stop-popup [data-validation]')]
    .some(n=>n.textContent.includes('41.98%') && n.textContent.includes('19:00')));
  await sample.close();
  assert.deepEqual(errors,[]);
  return {width,queue,parked,cases,validation:{stop:'120000173',week19:'41.98%',week17:'98.17%',thursday5511:'48.78%',popup:true}};
}

(async () => {
  const browser = await chromium.launch(options);
  try {
    const cases = [];
    for (const width of [1440,390]) {
      const ctx = await browser.newContext({viewport:{width,height:900}});
      const page = await ctx.newPage();
      page.setDefaultTimeout(45000);
      cases.push(await verify(page,width));
      await ctx.close();
    }
    const record = JSON.stringify({origin,release,cases},null,2);
    if(output) fs.writeFileSync(path.resolve(output),record+'\n');
    console.log(record);
  } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exitCode=1;});
