const test = require('node:test')
const assert = require('node:assert/strict')
const sync = require('../scripts/document_alerts.cjs')

test('assign, deduplicate, update and resolve only our own alerts', async () => {
  const calls = [], open = []
  const github = {paginate: async () => open, rest: {issues: {
    create: async item => {
      calls.push(item)
      open.push({...item, number: 12, user: {login: 'github-actions[bot]'}})
    },
    update: async item => calls.push(item)
  }}}
  const context = {repo: {owner: 'owner', repo: 'poolstat'}, serverUrl: 'https://github.com', runId: 1}
  const alert = {name: 'Výšinka', document: 'Plakát', url: 'https://example.org/a.png?x=1', reason: 'Chybí řádky.'}
  await sync(github, context, [alert, alert], false)
  assert.deepEqual(calls[0].assignees, ['owner'])
  assert.match(calls[0].title, /Výšinka/)
  assert.match(calls[0].body, /Chybí řádky. <https:\/\/example.org\/a.png>/)
  assert.match(calls[0].body, /actions\/runs\/1/)
  open.push({...open[0], number: 22, title: open[0].title + ' test', user: {login: 'human'}})
  context.runId++
  await sync(github, context, [alert], true)
  assert.equal(calls.length, 1)
  await sync(github, context, [{...alert, reason: 'Chybí dokument.'}], true)
  assert.equal(calls[1].issue_number, 12)
  assert.match(calls[1].body, /Chybí dokument/)
  await sync(github, context, [], false)
  assert.equal(calls.length, 2)
  await sync(github, context, [], true)
  assert.equal(calls.length, 3)
  assert.equal(calls[2].issue_number, 12)
  assert.equal(calls[2].state, 'closed')
})

test('hourly snapshot cannot hide a missed daily update in Prague', () => {
  const {check} = require('../scripts/watchdog.cjs')
  const now = Date.parse('2027-01-01T09:30:00Z')
  const data = {generated_at: '2027-01-01T09:00:00Z', pools:[{date:'2027-01-01'}]}
  assert.equal(check(data, now), null)
  assert.ok(check({...data, daily_at:'2026-12-31T22:59:00Z'}, now))
  assert.equal(check({...data, daily_at:'2026-12-31T23:01:00Z'}, now), null)
  assert.ok(check({...data, pools:[]}, now))
})
