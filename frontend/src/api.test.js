import assert from 'node:assert'
import { test } from 'node:test'
import { sendMessage } from './api.js'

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
