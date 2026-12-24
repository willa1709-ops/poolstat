const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const http = require('node:http')
const fs = require('node:fs')
const path = require('node:path')

;(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH || undefined})
  const server = http.createServer((req, res) => {
    const name = new URL(req.url, 'http://localhost').pathname
    const file = path.resolve('_site', name === '/poolstat/' ? 'index.html' : name.slice('/poolstat/'.length))
    if (!name.startsWith('/poolstat/') || !file.startsWith(path.resolve('_site') + path.sep) || !fs.existsSync(file)) {
      res.writeHead(404).end()
      return
    }
    const types = {'.js':'text/javascript', '.css':'text/css', '.html':'text/html', '.png':'image/png', '.webmanifest':'application/manifest+json'}
    res.setHeader('Content-Type', types[path.extname(file)] || 'application/json')
    res.end(fs.readFileSync(file))
  })
  try {
    let url = process.env.SITE_URL
    if (!url) {
      await new Promise(resolve => server.listen(0,'127.0.0.1',resolve))
      url = 'http://127.0.0.1:' + server.address().port + '/poolstat/'
    }
    const context = await browser.newContext({viewport:{width:360,height:800},ignoreHTTPSErrors:true})
    const page = await context.newPage()
    page.setDefaultTimeout(25000)
    await page.goto(url)
    await page.locator('.trust').first().waitFor()
    await page.waitForFunction(() => !!navigator.serviceWorker.controller)
    const snapshot = await page.locator('#updated').textContent()
    assert.ok(snapshot)
    await context.setOffline(true)
    await page.reload()
    await page.getByText(/Offline · uložená kopie/).waitFor()
    assert.equal(await page.locator('#updated').textContent(),snapshot)
    const tabs = page.getByRole('tab')
    assert.equal(await tabs.count(),7)
    for (let i=0; i<7; i++) {
      await tabs.nth(i).click()
      assert.equal(await tabs.nth(i).getAttribute('aria-selected'),'true')
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    }
    if (process.env.SCREENSHOT) await page.screenshot({path:process.env.SCREENSHOT})
    await context.setOffline(false)
    await page.locator('#reload').click()
    await page.locator('#grid[aria-busy=false]').waitFor()
    assert.doesNotMatch(await page.locator('#data-status').textContent(), /Offline/)
    console.log('Offline reload, seven days and reconnect passed')
  } finally {
    if (server.listening) server.close()
    await browser.close()
  }
})().catch(err => {console.error(err); process.exitCode = 1})
