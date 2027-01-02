const sync = require('./document_alerts.cjs')
const site = 'https://willa1709-ops.github.io/poolstat/data/pools.json'
const localDay = new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Prague'})

const localClock = new Intl.DateTimeFormat('sv-SE', {
  timeZone: 'Europe/Prague', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
})

function check(data, now) {
  const today = localDay.format(now)
  const clock = localClock.format(now)
  // Subtract a calendar day from the Prague date, even on 23/25-hour days.
  const yesterday = new Date(Date.parse(today) - 86400000).toISOString().slice(0, 10)
  const daily = Date.parse(data.daily_at ?? data.generated_at)
  const updated = Date.parse(data.generated_at)
  if (![daily, updated].every(t => Number.isFinite(t) && t <= now + 300000) || daily > updated)
    return 'Čas aktualizace dat není platný.'
  const day = localDay.format(daily)
  if (day !== today && !(clock < '09:47' && day === yesterday))
    return clock < '09:47' ? 'Na webu chybí i včerejší úplná aktualizace.'
      : 'Po záložním termínu na webu chybí dnešní úplná aktualizace otevíracích dob.'
  if (localDay.format(updated) !== day || !Array.isArray(data.pools) || !data.pools.length ||
      data.pools.some(p => p?.date !== day))
    return 'Datum rozpisu bazénů neodpovídá denní aktualizaci.'
  if (clock >= '09:47' && clock < '22:00' && now - updated > 3 * 3600000)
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
