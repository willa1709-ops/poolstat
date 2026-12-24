// Only manage issues created by this workflow's bot. Never evaluate scraped URLs as Markdown.
module.exports = async function sync(github, context, alerts, complete, scope = 'document') {
  const {owner, repo} = context.repo
  const issues = github.rest.issues
  const run = `${context.serverUrl}/${owner}/${repo}/actions/runs/${context.runId}`
  const prefix = scope === 'refresh' ? '[Poolstat] Výpadek – ' : '[Poolstat] '
  const marker = `<!-- poolstat-${scope} -->`
  const open = await github.paginate(issues.listForRepo, {owner, repo, state: 'open', per_page: 100})
  const pending = new Map(open.filter(i => !i.pull_request && i.user.login === 'github-actions[bot]' &&
    i.title.startsWith(prefix) && i.body?.startsWith(marker)).map(i => [i.title, i]))
  const groups = new Map()
  for (const {document, name, url, reason} of alerts) {
    const title = prefix + (scope === 'document' && document !== 'Neobvyklé hodiny' ? 'Nelze načíst ' : '') + document + ' – ' + name
    const safe = new URL(url)
    safe.hash = safe.search = ''
    const source = safe.href.replace(/@/g, '%40').replace(/`/g, '%60')
    if (!groups.has(title)) groups.set(title, new Set())
    groups.get(title).add(`- ${reason} <${source}>`)
  }
  for (const [title, lines] of groups) {
    const detail = marker + '\n' + [...lines].sort().join('\n') + '\n\n'
    const body = detail + `Zkontrolujte formát a dostupnost zdroje. [Běh aktualizace](${run})`
    const previous = pending.get(title)
    if (!previous) {
      await issues.create({owner, repo, title, body, assignees: [owner]})
    } else if (!previous.body.startsWith(detail)) {
      await issues.update({owner, repo, issue_number: previous.number, body})
    }
    pending.delete(title)
  }
  if (complete) {
    for (const issue of pending.values()) {
      await issues.update({owner, repo, issue_number: issue.number, state: 'closed'})
    }
  }
  console.log(`Problémy s dokumenty: ${groups.size}`)
}
