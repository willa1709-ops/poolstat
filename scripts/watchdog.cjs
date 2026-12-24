const sync = require('./document_alerts.cjs')
const site = 'https://willa1709-ops.github.io/poolstat/data/pools.json'
const localDay = new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Prague'})

function check(data, now) {
  const daily = Date.parse(data.daily_at || data.generated_at)
  if (!Number.isFinite(daily) || daily > now + 300000 || localDay.format(daily) !== localDay.format(now))
    return 'Po záložním termínu na webu chybí dnešní úplná aktualizace otevíracích dob.'
  if (!Array.isArray(data.pools) || !data.pools.length || data.pools.some(p => p.date !== localDay.format(now)))
    return 'Zveřejněná data bazénů nemají dnešní datum.'
  const updated = Date.parse(data.generated_at)
  if (!Number.isFinite(updated) || now - updated > 3 * 3600000)
    return 'Poslední aktualizace rozpisu drah je starší než tři hodiny.'
  return null
}

async function monitor(github, context) {
  let reason
  try {
    const response = await fetch(site + '?ts=' + Date.now(), {signal: AbortSignal.timeout(20000)})
    if (!response.ok) throw new Error('HTTP ' + response.status)
    reason = check(await response.json(), Date.now())
  } catch {
    reason = 'Veřejný soubor s daty se nepodařilo načíst nebo zpracovat.'
  }
  await sync(github, context, reason ? [{document: 'Denní aktualizace', name: 'GitHub Pages', url: site, reason}] : [], true, 'refresh')
}
module.exports = {check, monitor}
