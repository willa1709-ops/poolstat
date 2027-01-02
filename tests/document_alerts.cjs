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

test('late runs tolerate exactly one previous Prague date before 09:47, including DST', () => {
  const {check} = require('../scripts/watchdog.cjs')
  for (const [today, previous, offset] of [
    ['2027-01-02', '2027-01-01', '+01:00'],
    ['2027-03-28', '2027-03-27', '+02:00'],
    ['2027-10-31', '2027-10-30', '+01:00']
  ]) {
    const data = {generated_at: previous+'T20:00:00Z', pools:[{date:previous}]}
    const at = time => Date.parse(today+'T'+time+offset)
    assert.equal(check(data, at('09:46:59')), null)
    assert.ok(check(data, at('09:47:00')))
    assert.ok(check({...data, pools:[]}, at('09:46:59')))
    assert.ok(check({...data, generated_at:'bad'}, at('09:46:59')))
  }
  const now = Date.parse('2027-01-02T00:11:51Z')
  const data = {daily_at:'2027-01-01T16:48:51+01:00', generated_at:'2027-01-01T22:28:04+01:00',
    pools:[{date:'2027-01-01'}]}
  assert.equal(check(data, now), null)
  assert.ok(check({...data, daily_at:'2026-12-31T16:00:00Z'}, now))
})

test('lane freshness applies only during daytime in Prague', () => {
  const {check} = require('../scripts/watchdog.cjs')
  const data = {generated_at:'2027-07-01T04:47:00Z', pools:[{date:'2027-07-01'}]}
  const checkAt = time => check(data, Date.parse('2027-07-01T'+time+'+02:00'))
  assert.equal(checkAt('09:47:00'), null)
  assert.ok(checkAt('09:47:01'))
  assert.ok(checkAt('21:59:59'))
  assert.equal(checkAt('22:00:00'), null)
})

test('overnight outage opens a refresh issue and successful verification closes it', async t => {
  const {monitor} = require('../scripts/watchdog.cjs')
  const now = Date.parse('2027-01-02T00:11:51Z')
  t.mock.method(Date, 'now', () => now)
  const open = [], updates = []
  const github = {paginate: async () => open, rest:{issues:{
    create: async item => open.push({...item, number:20, user:{login:'github-actions[bot]'}}),
    update: async item => updates.push(item)
  }}}
  const context = {repo:{owner:'owner', repo:'poolstat'}, serverUrl:'https://github.com', runId:1}
  const request = t.mock.method(global, 'fetch', async () => ({ok:false, status:503}))
  await monitor(github, context)
  assert.match(open[0].body, /poolstat-refresh/)
  request.mock.mockImplementation(async () => ({ok:true, json:async () => ({
    generated_at:'2027-01-02T00:10:00Z', pools:[{date:'2027-01-02'}]
  })}))
  await monitor(github, context)
  assert.equal(updates[0].issue_number, 20)
  assert.equal(updates[0].state, 'closed')
})
