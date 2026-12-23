import assert from 'node:assert'
import { test } from 'node:test'
import { getAnalysis, sendMessage } from './api.js'
import { everyDay } from './format.js'

const answer = (status, body) => {
  globalThis.fetch = async () => new Response(body, { status })
}

test('returns the reply', async () => {
  answer(200, '{"reply":"ok","history":[]}')
  assert.equal((await sendMessage('hi', [])).reply, 'ok')
})

test('shows the server message, or a fallback', async () => {
  answer(503, '{"detail":"No key"}')
  await assert.rejects(sendMessage('hi', []), /No key/)
  answer(422, '{"detail":[{}]}')
  await assert.rejects(sendMessage('hi', []), /backend running/)
  answer(500, 'not json')
  await assert.rejects(sendMessage('hi', []), /backend running/)
})

test('returns the analysis, the server message, or a fallback', async () => {
  answer(200, '{"total":5}')
  assert.equal((await getAnalysis()).total, 5)
  answer(503, '{"detail":"Unreadable"}')
  await assert.rejects(getAnalysis(), /Unreadable/)
  answer(200, 'not json')
  await assert.rejects(getAnalysis(), /backend running/)
})

test('fills days without spending across a month end', () => {
  assert.deepEqual(everyDay([{ date: '2026-11-29', amount: 5 }, { date: '2026-12-01', amount: 7 }]), [
    { date: '2026-11-29', amount: 5 }, { date: '2026-11-30', amount: 0 }, { date: '2026-12-01', amount: 7 },
  ])
})
