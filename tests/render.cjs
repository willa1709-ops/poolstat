const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const config = JSON.parse(fs.readFileSync('config/pools.json'));
const remote = process.env.SITE_URL;
const clock = new Date().toISOString();
const fixture = process.env.DATA_FILE ? JSON.parse(fs.readFileSync(process.env.DATA_FILE)) : {generated_at: clock, timezone:'Europe/Prague', pools: config};
function expected(p) {
  const out = [];
  if (p.updates_url) out.push([p.updates_label || 'Aktuality', p.updates_url]);
  if (!p.updates_url || p.updates_url !== p.source_url) out.push(['Oficiální zdroj', p.source_url]);
  if (p.lane_source_url) out.push([p.lane_source_label || 'Rozpis drah', p.lane_source_url]);
  return out.map(([text, href]) => ({text: text + ' ↗', href: new URL(href).href}));
}
(async () => {
  let server, browser;
  try {
    if (!remote) {
      server = http.createServer((req,res) => {
        const filename = new URL(req.url, 'http://localhost').pathname;
        if (filename === '/data/pools.json') {res.setHeader('Content-Type','application/json');res.end(JSON.stringify(fixture));return;}
        const file = path.join(process.cwd(), filename === '/' ? 'index.html' : filename);
        if (!file.startsWith(process.cwd() + path.sep)) {res.writeHead(403).end();return;}
        try {res.setHeader('Content-Type',file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':'text/html');res.end(fs.readFileSync(file));}
        catch {res.writeHead(404).end();}
      });
      await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
    }
    browser = await chromium.launch({headless:true, ...(process.env.CHROMIUM_EXECUTABLE_PATH ? {executablePath:process.env.CHROMIUM_EXECUTABLE_PATH} : {})});
    const page = await browser.newPage();
    const errors = []; page.on('pageerror', error=>errors.push(error.message));
    const base = remote || 'http://127.0.0.1:' + server.address().port + '/';
    const response = await page.goto(base);
    assert.equal(response.status(),200);
    if (remote) {
      const dataUrl = new URL('data/pools.json',base);
      dataUrl.searchParams.set('ts', String(Date.now()));
      const payloadResponse = await page.request.get(dataUrl.href);
      assert.ok(payloadResponse.ok());
      const payload = await payloadResponse.json();
      const age = Date.now() - Date.parse(payload.generated_at);
      assert.ok(Number.isFinite(age) && age >= -300000 && age < 30*3600000, 'Published data must be fresh');
      if (process.env.EXPECTED_GENERATED_AT) {
        assert.equal(payload.generated_at, process.env.EXPECTED_GENERATED_AT, 'Pages must serve this workflow\'s validated snapshot');
      }
      assert.deepEqual(payload.pools.map(p=>p.id).sort(),config.map(p=>p.id).sort());
    }
    if (remote) {
      const input = page.locator('#visit-time');
      await input.fill('14:30');
      await input.press('Tab');
      assert.equal(await input.inputValue(),'14:30');
      assert.equal(await page.evaluate(()=>localStorage.getItem('poolstat.visitTime')),'14:30');
      await page.reload();
      await page.locator('#grid .card').nth(config.length-1).waitFor();
      assert.equal(await input.inputValue(),'14:30');

      await input.fill('1430');
      await input.press('Tab');
      assert.equal(await input.inputValue(),'14:30');
      assert.equal(await page.evaluate(()=>localStorage.getItem('poolstat.visitTime')),'14:30');
      await page.reload();
      await page.locator('#grid .card').nth(config.length-1).waitFor();
      assert.equal(await input.inputValue(),'14:30');
    }
    await page.locator('#grid .card').nth(config.length-1).waitFor();
    assert.equal(await page.locator('#grid .card').count(), config.length);
    assert.equal(await page.getByRole('tab').count(), 7);
    await page.getByRole('tab').last().click();
    assert.equal(await page.getByRole('tab').last().getAttribute('aria-selected'), 'true');
    assert.equal(await page.locator('.trust').count(), config.filter(p=>p.status !== 'reconstruction').length);
    for (const tab of ['Dnes','Zítra']) {
      await page.getByRole('tab',{name:tab,exact:true}).click();
      for (const p of config) {
        const card = page.locator('#grid .card').filter({has:page.getByRole('heading',{name:p.name,exact:true})}).filter({hasText:p.city});
        assert.equal(await card.count(),1,p.id);
        const links = await card.locator('.links a').evaluateAll(nodes=>nodes.map(a=>({text:a.textContent,href:a.href})));
        assert.deepEqual(links,expected(p),p.id + ' ' + tab);
      }
    }
    if (!remote) {
      const variants = [
        {id:'a',name:'No optional links',source_url:'https://example.org/'},
        {id:'b',name:'Same URL',source_url:'https://example.org/',updates_url:'https://example.org/'},
        {id:'c',name:'Different URL',source_url:'https://example.org/',updates_url:'https://example.org/news',lane_source_url:'https://example.org/lanes'}
      ];
      await page.route('**/data/pools.json*',route=>route.fulfill({json:{...fixture,pools:variants}}));
      await page.getByRole('button',{name:'Načíst znovu'}).click();
      await page.getByRole('heading',{name:'Different URL',exact:true}).waitFor();
      for (const p of variants) {
        const links = await page.locator('.card').filter({hasText:p.name}).locator('.links a').evaluateAll(nodes=>nodes.map(a=>({text:a.textContent,href:a.href})));
        assert.deepEqual(links,expected(p));
      }
    }
    if (!remote) {
      const uncertain = {id:'uncertain', name:'Uncertain hours', total_lanes:4, source_url:'https://example.org/', hours_uncertain:true, date:new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Prague'}).format(new Date()), warning:'Ověřte hodiny'};
      await page.route('**/data/pools.json*',route=>route.fulfill({json:{...fixture,pools:[uncertain]}}));
      await page.getByRole('tab',{name:'Dnes',exact:true}).click();
      await page.getByRole('button',{name:'Načíst znovu'}).click();
      await page.getByRole('heading',{name:'Uncertain hours',exact:true}).waitFor();
      assert.match(await page.locator('#grid').innerText(), /aktuální hodiny nepotvrzené/);
      assert.match(await page.locator('#grid').innerText(), /Běžný rozvrh – nepotvrzený/iu);
      assert.match(await page.locator('#grid').innerText(), /\? \/ 4/);
    }
    if (!remote) {
      const today = new Intl.DateTimeFormat('en-CA', {timeZone:'Europe/Prague'}).format(new Date());
      const tomorrow = new Date(today + 'T12:00:00Z'); tomorrow.setUTCDate(tomorrow.getUTCDate()+1);
      const next = tomorrow.toISOString().slice(0,10);
      const pool = {id:'time-test',name:'Time test',total_lanes:4,
        weekly_hours:Object.fromEntries(Array.from({length:7},(_,i)=>[i,[['08:00','20:00']]])),
        lane_availability:{days:{
          [today]:[{from:'08:00',to:'20:00',free:2}],
          [next]:[{from:'08:00',to:'20:00',free:3}]
        }}};
      await page.route('**/data/pools.json*',route=>route.fulfill({json:{...fixture,pools:[pool]}}));
      await page.reload();
      await page.getByRole('heading',{name:'Time test',exact:true}).waitFor();
      assert.equal(await page.locator('#visit-time').getAttribute('type'),'text');
      await page.locator('#visit-time').fill('12:00');
      await page.locator('#visit-time').press('Tab');
      assert.equal(await page.locator('#visit-time').inputValue(),'12:00');
      assert.equal(await page.evaluate(()=>localStorage.getItem('poolstat.visitTime')),'12:00');
      await page.locator('#visit-time').fill('1200');
      await page.locator('#visit-time').press('Tab');
      const selected = () => page.locator('.stat').filter({hasText:/Volné dráhy.*v 12:00/i});
      assert.match(await selected().textContent(), /2 \/ 4/);
      await page.locator('#visit-time').fill('24:00');
      await page.locator('#visit-time').press('Tab');
      const invalid = await page.locator('#visit-time').evaluate(el=>({customError:el.validity.customError,message:el.validationMessage}));
      assert.equal(invalid.customError,true);
      assert.match(invalid.message,/00:00 až 23:59/);
      assert.equal(await page.evaluate(()=>localStorage.getItem('poolstat.visitTime')),'12:00');
      await page.getByRole('tab',{name:'Zítra',exact:true}).click();
      assert.match(await selected().textContent(), /3 \/ 4/);
      await page.reload();
      await page.getByRole('heading',{name:'Time test',exact:true}).waitFor();
      assert.equal(await page.locator('#visit-time').inputValue(),'12:00');
      assert.match(await selected().textContent(), /2 \/ 4/);
      await page.locator('#visit-time').fill('19:59');
      await page.locator('#visit-time').press('Tab');
      assert.match(await page.locator('.stat').filter({hasText:/Volné dráhy.*v 19:59/i}).textContent(), /2 \/ 4/);
      await page.locator('#visit-time').fill('20:00');
      await page.locator('#visit-time').press('Tab');
      assert.match(await page.locator('.stat').filter({hasText:/Volné dráhy.*v 20:00/i}).textContent(), /0 \/ 4/);
      await page.getByRole('button',{name:'Teď',exact:true}).click();
      assert.equal(await page.evaluate(()=>localStorage.getItem('poolstat.visitTime')),null);
    }
    if (!remote) {
      // The selected time and both tabs must agree even if the lane source lists
      // availability on a day when the operator says the pool is closed.
      const jicin = {...config.find(p=>p.id === 'jicin'), date_hours:undefined,
        lane_history: {'2026-12-04':{'14':2},'2026-12-11':{'14':1},'2026-12-18':{'14':2}},
        hours_exceptions:{
          '2026-12-23':{kind:'hours',intervals:[['10:00','21:00']]},
          '2026-12-24':{kind:'hours',intervals:[]},
          '2026-12-25':{kind:'hours',intervals:[['14:00','21:00']]},
          '2027-01-01':{kind:'hours',intervals:[['14:00','21:00']]}
        }};
      const lane_availability = {days: Object.fromEntries(
        ['2026-12-23','2026-12-24','2026-12-31','2027-01-01'].map(day=>
          [day,[{from:'06:00',to:'21:00',free:2}]]))};
      await page.unrouteAll({behavior:'wait'});
      let generatedAt;
      await page.route('**/data/pools.json*',route=>route.fulfill({json:{
        ...fixture,daily_at:generatedAt,generated_at:generatedAt,pools:[{...jicin,lane_availability,date:'2026-12-24',
          public_hours_today:'—',hours_uncertain:false}]
      }}));
      const poolCard = page.locator('#grid .card').filter({hasText:'Jičín'});
      const opening = () => poolCard.locator('.stat-primary .value').textContent();
      const available = label => poolCard.locator('.stat').filter({hasText:label}).locator('.value').textContent();
      async function viewAt(instant, tab) {
        generatedAt = instant;
        await page.clock.setFixedTime(new Date(instant));
        await page.reload();
        await poolCard.waitFor();
        await page.getByRole('tab',{name:tab,exact:true}).click();
      }
      await viewAt('2026-12-22T11:00:00Z','Zítra');
      assert.equal(await opening(),'10:00–21:00');
      assert.equal(await available('Volné dráhy zítra'),'2 / 2');
      await viewAt('2026-12-23T15:00:00Z','Zítra');
      assert.equal(await opening(),'—');
      assert.equal(await available('Volné dráhy zítra'),'0 / 2');
      assert.match(await page.locator('#summary').innerText(),/0 se zítřejším časem/);
      await viewAt('2026-12-24T15:00:00Z','Dnes');
      assert.match(await poolCard.locator('.state').innerText(),/zavřeno/);
      assert.equal(await opening(),'—');
      assert.equal(await available('Volné dráhy teď'),'0 / 2');
      lane_availability.source = 'isportsystem.cz';
      lane_availability.days['2026-12-25'] = [{from:'06:00',to:'21:00',unbooked:1}];
      await viewAt('2026-12-24T15:00:00Z','Zítra');
      assert.equal(await available('Dráhy bez rezervace zítra'),'1 / 2');
      assert.match(await poolCard.locator('.history').textContent(), /14:00–15:00 · 1,7 \/ 2 bez rezervace/);
      await viewAt('2026-12-24T11:00:00Z','Zítra');
      assert.equal(await available('Volné dráhy zítra'),'0 / 2');
      delete lane_availability.source;
      await viewAt('2026-12-31T15:00:00Z','Zítra');
      assert.equal(await opening(),'14:00–21:00');
      assert.equal(await available('Volné dráhy zítra'),'2 / 2');
      await viewAt('2027-01-01T15:00:00Z','Zítra');
      assert.equal(await opening(),'10:00–21:00'); // Normal Saturday after the exception period.
    }
    if (!remote) {
      // A stale-looking lane grid must not overrule an hours exception.
      const stepanka = config.find(p=>p.id === 'mb-stepanka');
      const lane_availability = {days: Object.fromEntries(
        ['2026-12-12','2026-12-13','2026-12-14'].map(day=>
          [day,[{from:'08:30',to:'22:00',free:6}]]))};
      const detectedHours = {
        '2026-12-12': {kind:'hours', intervals:[]},
        '2026-12-13': {kind:'hours', intervals:[['15:00','22:00']]},
        '2026-12-14': {kind:'warning', message:'Ověřte mimořádný provoz.'},
      };
      const card = page.locator('#grid .card').filter({hasText:'Štěpánka'});
      const state = () => card.locator('.state').innerText();
      const opening = () => card.locator('.stat-primary .value').textContent();
      const lanes = () => card.locator('.stat').filter({hasText:/Volné dráhy zítra/}).locator('.value').textContent();
      let data, generatedAt;
      await page.unrouteAll({behavior:'wait'});
      await page.route('**/data/pools.json*',route=>route.fulfill({json:{...fixture,daily_at:generatedAt,generated_at:generatedAt,pools:[data]}}));
      async function tomorrowAt(time) {
        generatedAt = time;
        await page.clock.setFixedTime(new Date(time));
        await page.reload();
        await card.waitFor();
        await page.getByRole('tab',{name:'Zítra',exact:true}).click();
      }
      // First exercise the real configured race override, then the dynamic
      // output of the detector, using the same public UI for both.
      for (const useConfig of [true,false]) {
        data = {...stepanka,lane_availability,
          date_hours:useConfig ? stepanka.date_hours : undefined,
          hours_exceptions:useConfig ? {'2026-12-12':{kind:'warning',message:'Neplatné při ruční výjimce.'}} : detectedHours};
        await tomorrowAt('2026-12-11T09:00:00Z');
        assert.equal(await state(),'zítra zavřeno');
        assert.equal(await opening(),'—');
        assert.equal(await lanes(),'0 / 6');
        await tomorrowAt('2026-12-12T13:59:00Z');
        assert.equal(await opening(),'15:00–22:00');
        assert.equal(await lanes(),'0 / 6');
        await tomorrowAt('2026-12-12T14:00:00Z');
        assert.equal(await lanes(),'6 / 6');
        await page.getByRole('tab',{name:'Dnes',exact:true}).click();
        assert.equal(await state(),'teď zavřeno');
      }
      await tomorrowAt('2026-12-13T10:00:00Z');
      assert.equal(await state(),'zítřejší hodiny nepotvrzené');
      assert.equal(await lanes(),'? / 6');
      assert.equal(await card.locator('.warning').innerText(),'Ověřte mimořádný provoz.');
      assert.match(await page.locator('#summary').innerText(),/0 se zítřejším časem/);
      await tomorrowAt('2026-12-14T10:00:00Z');
      assert.equal(await opening(),'10:00–22:00');
    }
    if (!remote) {
      const mobile = await browser.newPage({
        viewport:{width:320,height:760}, isMobile:true, hasTouch:true,
        timezoneId:'America/New_York'
      });
      const instant = '2026-12-30T23:15:00Z'; // 31 December in Prague.
      await mobile.clock.setFixedTime(new Date(instant));
      const pools = structuredClone(config);
      const holiday = pools.find(p=>p.id === 'jablonec');
      holiday.date_hours = undefined;
      holiday.hours_exceptions = {
        '2026-12-31':{kind:'hours',intervals:[['08:00','14:00']]},
        '2027-01-01':{kind:'hours',intervals:[]}
      };
      holiday.lane_availability = {days:{'2026-12-31':[{from:'08:00',to:'14:00',free:2}]}};
      const vysinka = pools.find(p=>p.id === 'turnov-vysinka');
      vysinka.date_hours = undefined;
      vysinka.hours_exceptions = {
        '2026-12-31':{kind:'hours',intervals:[]},
        '2027-01-01':{kind:'hours',intervals:[]},
        '2027-01-02':{kind:'hours',intervals:[['14:00','19:00']]}
      };
      let fail = true;
      let generatedAt = '2026-12-30T23:00:00Z';
      await mobile.route('**/data/pools.json*',route => fail
        ? route.fulfill({status:503})
        : route.fulfill({json:{...fixture,daily_at:generatedAt,generated_at:generatedAt,pools}}));
      const reload = mobile.getByRole('button',{name:'Načíst znovu'});
      const jablonec = mobile.locator('.card').filter({hasText:'Jablonec nad Nisou'});
      const turnov = mobile.locator('.card').filter({hasText:'Výšinka'});
      const opening = card => card.locator('.stat-primary .value').textContent();
      const selected = jablonec.locator('.stat').filter({hasText:/v 08:00/});
      const time = mobile.getByRole('textbox',{name:'Čas návštěvy'});
      const now = mobile.getByRole('button',{name:'Teď',exact:true});
      await mobile.goto(base);
      await mobile.getByText('Data se nepodařilo načíst.').waitFor();
      fail = false;
      await reload.tap();
      await jablonec.waitFor();
      assert.equal(await opening(jablonec),'08:00–14:00');
      assert.equal(await opening(turnov),'—');
      assert.match(await mobile.locator('#updated').textContent(),/31\.\s*12\.\s*2026.*0:00:00/);
      assert.equal(await time.getAttribute('inputmode'),'numeric');
      for (const width of [320,390]) {
        await mobile.setViewportSize({width,height:760});
        assert.ok(await mobile.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        const [field, button] = await Promise.all([time.boundingBox(),now.boundingBox()]);
        assert.ok(Math.abs(field.y + field.height / 2 - button.y - button.height / 2) <= 1);
      }
      await time.fill('0800');
      await time.press('Enter');
      assert.equal(await time.inputValue(),'08:00');
      assert.match(await selected.textContent(),/2 \/ 8/);
      fail = true;
      await reload.tap();
      const failure = mobile.getByRole('status').getByText(/Zobrazují se naposledy načtená data/);
      await failure.waitFor();
      const bounds = await failure.boundingBox();
      assert.ok(bounds.x >= 0 && bounds.x + bounds.width <= 390);
      assert.match(await selected.textContent(),/2 \/ 8/);
      await mobile.getByRole('tab',{name:'Zítra',exact:true}).tap();
      assert.equal(await opening(jablonec),'—');
      assert.equal(await opening(turnov),'—');
      await mobile.getByRole('tab',{name:'Dnes',exact:true}).tap();
      fail = false;
      generatedAt = '2026-12-29T12:00:00Z';
      await reload.tap();
      await mobile.getByRole('status').getByText(/data jsou 35 h stará/).waitFor();
      assert.match(await selected.textContent(),/\? \/ 8/);
      assert.equal(await mobile.getByText(/Zobrazují se naposledy načtená data/).count(),0);
      await now.tap();
      assert.equal(await time.inputValue(),'00:15');

      generatedAt = '2027-01-02T05:00:00Z';
      await mobile.clock.setFixedTime(new Date('2027-01-02T15:00:00Z'));
      await reload.tap();
      await mobile.getByText(/2\.\s*1\.\s*2027.*6:00:00/).waitFor();
      assert.equal(await opening(turnov),'14:00–19:00');
      assert.match(await turnov.locator('.stat').filter({hasText:'Dráhy pro veřejnost teď'}).textContent(),/4 \/ 4/);
      await mobile.getByRole('tab',{name:'Zítra',exact:true}).tap();
      assert.equal(await opening(jablonec),'08:00–20:00');
      assert.match(await jablonec.locator('.stat').filter({hasText:'Volné dráhy zítra'}).textContent(),/\? \/ 8/);
      const pool = pools.find(p=>p.id === 'turnov-vysinka');
      pool.hours_exceptions = {
        '2027-01-04':{kind:'hours',intervals:[['06:30','07:30']]},
        '2027-01-05':{kind:'warning',message:'Nepotvrzený čas'}
      };
      generatedAt = '2027-01-04T04:17:00Z';
      await mobile.clock.setFixedTime(new Date('2027-01-04T05:30:00Z'));
      await reload.tap();
      await mobile.getByRole('tab',{name:'Dnes',exact:true}).tap();
      const allocated = text => turnov.locator('.stat').filter({hasText:'Dráhy pro veřejnost '+text}).locator('.value').textContent();
      assert.equal(await allocated('teď'),'4 / 4');
      await time.fill('07:30');
      await time.press('Tab');
      assert.equal(await allocated('v 07:30'),'0 / 4');
      await mobile.getByRole('tab',{name:'Zítra',exact:true}).tap();
      assert.equal(await allocated('zítra'),'? / 4');
      await mobile.close();
    }
    if (!remote) {
      const midnight = await browser.newPage({timezoneId:'America/New_York'});
      const initial = new Date('2026-12-10T22:59:00Z');
      await midnight.clock.install({time:new Date(initial.getTime() - 10000)});
      await midnight.clock.pauseAt(initial);
      const schedule = free => [{from:'08:00',to:'20:00',free}];
      const nearby = config.filter(pool => ['jablonec','jicin'].includes(pool.id))
        .map(pool => ({...pool, lane_availability:{days:pool.id === 'jicin'
          ? {'2026-12-11':schedule(1), '2026-12-12':schedule(2)}
          : {'2026-12-11':schedule(3)}}}));
      const payload = {...fixture, daily_at:undefined, generated_at:'2026-12-09T23:00:00Z', pools:nearby,
        lane_feed_gaps:{jablonec:['2026-12-12']}};
      await midnight.route('**/data/pools.json*',route=>route.fulfill({json:payload}));
      await midnight.goto(base);
      await midnight.getByRole('heading',{name:'Aqua centrum'}).waitFor();
      const visit = midnight.getByRole('textbox',{name:'Čas návštěvy'});
      await visit.fill('1600');
      await visit.press('Enter');
      await midnight.getByRole('tab',{name:'Zítra',exact:true}).click();
      const laneValue = city => midnight.locator('.card').filter({hasText:city})
        .locator('.stat').filter({hasText:/dráhy.*v 16:00/i}).locator('.value').textContent();
      assert.equal(await laneValue('Jičín'),'1 / 2');
      assert.equal(await laneValue('Jablonec nad Nisou'),'3 / 8');
      await midnight.clock.runFor(60000);
      assert.equal(await laneValue('Jičín'),'2 / 2');
      assert.equal(await laneValue('Jablonec nad Nisou'),'? / 8');
      await midnight.getByText('Rozpis drah pro tento den není dostupný.').waitFor();
      await midnight.getByRole('tab',{name:'Dnes',exact:true}).click();
      assert.equal(await laneValue('Jičín'),'1 / 2');

      // At exactly 30 hours the known count remains available; beyond it the
      // next render hides even date-matching lane data from the old snapshot.
      await midnight.clock.setFixedTime(new Date('2026-12-11T05:00:00Z'));
      await midnight.getByRole('tab',{name:'Dnes',exact:true}).click();
      assert.equal(await laneValue('Jičín'),'1 / 2');
      await midnight.clock.setFixedTime(new Date('2026-12-11T05:00:01Z'));
      await midnight.getByRole('tab',{name:'Dnes',exact:true}).click();
      assert.equal(await laneValue('Jičín'),'? / 2');
      await midnight.getByRole('status').getByText(/data jsou 30 h stará/).waitFor();
      await midnight.close();
    }
    assert.deepEqual(errors,[]);
    console.log('Rendered links pass in both tabs' + (remote ? '; deployed data are fresh' : ' and optional-link fixtures'));
  } finally {if(browser) await browser.close();if(server) server.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
