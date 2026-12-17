import { useEffect, useRef, useState } from 'react'
import Markdown from 'react-markdown'
import { sendMessage } from './api.js'

const EXAMPLES = [
  'How much did I spend in total?',
  'What are my top 3 expense categories?',
  'How much emergency fund should I maintain?',
]

export default function App() {
  const [history, setHistory] = useState([])
  const [input, setInput] = useState('')
  const [pending, setPending] = useState(null) // question waiting for an answer
  const [error, setError] = useState('')
  const end = useRef(null)

  useEffect(() => {
    end.current.scrollIntoView({ block: 'end' })
  }, [history, pending, error])

  async function ask(question) {
    const message = question.trim()
    if (!message || pending) return
    setPending(message)
    setInput('')
    setError('')
    try {
      const data = await sendMessage(message, history)
      setHistory(data.history)
    } catch (e) {
      setError(e.message)
      setInput(message) // so it can be sent again
    }
    setPending(null)
  }

  const messages = pending ? [...history, { role: 'user', content: pending }] : history

  return (
    <main>
      <header>
        <h1>Finance Assistant</h1>
        {history.length > 0 && !pending && (
          <button type="button" onClick={() => { setHistory([]); setError('') }}>New chat</button>
        )}
      </header>

      <div className="messages" aria-live="polite">
        {messages.length === 0 && (
          <div className="empty">
            <p>Ask about your expenses or basic personal finance.</p>
            {EXAMPLES.map((q) => (
              <button type="button" key={q} onClick={() => ask(q)}>{q}</button>
            ))}
          </div>
        )}
        {messages.map((m, i) => (
          <div key={i} className={`message ${m.role}`}>
            <Markdown>{m.content}</Markdown>
          </div>
        ))}
        {pending && <div className="message assistant"><p>Thinking…</p></div>}
        {error && <p className="error" role="alert">{error}</p>}
        <div ref={end} />
      </div>

      <form onSubmit={(e) => { e.preventDefault(); ask(input) }}>
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Type a question"
          aria-label="Your question"
          autoFocus
        />
        <button disabled={!!pending || !input.trim()}>Send</button>
      </form>
    </main>
  )
}
