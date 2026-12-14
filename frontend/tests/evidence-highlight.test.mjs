import test from 'node:test'
import assert from 'node:assert/strict'
import { highlightText } from '../src/evidence-highlight.mjs'

test('highlight preserves all text and exact quote', () => {
  const text = '证据：销售额100元。销售额100元。'
  const parts = highlightText(text, '销售额100元')
  assert.equal(parts.map(part => part.text).join(''), text)
  assert.equal(parts.filter(part => part.hit).length, 2)
})
test('HTML stays plain text, not executable markup', () => {
  const text = '<script>alert(1)</script>'
  assert.equal(highlightText(text, '<script>')[1].text, '<script>')
  assert.equal(highlightText(text, '')[0].text, text)
})
test('missing quote is not falsely highlighted', () => {
  assert.equal(highlightText('原文', '不存在').some(part => part.hit), false)
})
test('many matches stay bounded without losing tail', () => {
  const text = 'a'.repeat(1000)
  const parts = highlightText(text, 'a')
  assert.ok(parts.length <= 201)
  assert.equal(parts.map(part => part.text).join(''), text)
})
