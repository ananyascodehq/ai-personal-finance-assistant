import { useEffect, useRef, useState } from 'react'
import Markdown from 'react-markdown'
import { sendMessage, uploadExpenses } from './api.js'
import { ReceiptWorkflow } from './ReceiptWorkflow.jsx'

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
  const [uploading, setUploading] = useState(false)
  const [notice, setNotice] = useState('')
  const [uploadError, setUploadError] = useState('')
  const [activeModule, setActiveModule] = useState('chat')
  const [receiptRevision, setReceiptRevision] = useState(0)
  const [receiptSaving, setReceiptSaving] = useState(false)
  const end = useRef(null)
  const busy = uploading || Boolean(pending) || receiptSaving

  useEffect(() => {
    if (activeModule === 'chat') end.current?.scrollIntoView({ block: 'end' })
  }, [activeModule, history, pending, error])

  async function ask(question) {
    const message = question.trim()
    if (!message || busy) return
    setPending(message)
    setNotice('')
    setInput('')
    setError('')
    setUploadError('')
    try {
      const data = await sendMessage(message, history)
      setHistory(data.history)
    } catch (e) {
      setError(e.message)
      setInput(message) // so it can be sent again
    }
    setPending(null)
  }

  async function upload(event) {
    const file = event.target.files[0]
    event.target.value = '' // so the same file can be picked again
    if (!file || busy) return
    setUploading(true)
    setNotice('')
    setError('')
    setUploadError('')
    try {
      const { warnings } = await uploadExpenses(file)
      setHistory([])
      setInput('')
      setReceiptRevision((revision) => revision + 1)
      setNotice([`Now using ${file.name}. Chat history and receipt review cleared.`, ...warnings].join(' '))
    } catch (e) {
      if (e.uncertain) {
        setHistory([])
        setReceiptRevision((revision) => revision + 1)
        setNotice('Upload result uncertain. Chat history and receipt review cleared.')
      }
      setUploadError(e.message)
    }
    setUploading(false)
  }

  function receiptSaved() {
    setHistory([])
    setInput('')
    setError('')
    setUploadError('')
    setNotice('Expense saved. Chat history cleared so new answers use the updated expenses.')
  }

  function receiptSaveUncertain(code) {
    setHistory([])
    setInput('')
    setUploadError('')
    setNotice(code === 'dataset_changed'
      ? 'Active expense dataset changed. Chat history cleared. Process the receipt again.'
      : 'Receipt save status uncertain. Chat history cleared. Retry the same review to check the save.')
  }

  const messages = pending ? [...history, { role: 'user', content: pending }] : history

  return (
    <main className={`app-shell ${activeModule === 'receipts' ? 'app-shell-wide' : ''}`}>
      <header className="app-header">
        <h1>Finance Assistant</h1>
        <div className="actions">
          {activeModule === 'chat' && history.length > 0 && !busy && (
            <button type="button" onClick={() => { setHistory([]); setError('') }}>New chat</button>
          )}
          <label className="upload">
            {uploading ? 'Uploading…' : 'Upload CSV'}
            <input type="file" accept=".csv,text/csv" aria-label="Upload CSV" onChange={upload} disabled={busy} />
          </label>
        </div>
      </header>
      <nav className="module-navigation" aria-label="Application modules">
        <button type="button" aria-pressed={activeModule === 'chat'} disabled={busy} onClick={() => setActiveModule('chat')}>Chatbot</button>
        <button type="button" aria-pressed={activeModule === 'receipts'} disabled={busy} onClick={() => setActiveModule('receipts')}>Receipt processing</button>
      </nav>
      {notice && <p className="app-notice" role="status">{notice}</p>}
      {uploadError && <p className="error" role="alert">{uploadError}</p>}

      <section className="chat-panel" aria-label="Chatbot" hidden={activeModule !== 'chat'}>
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

        <form className="chat-form" onSubmit={(e) => { e.preventDefault(); ask(input) }}>
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Type a question"
            aria-label="Your question"
            autoFocus
          />
          <button disabled={busy || !input.trim()}>Send</button>
        </form>
      </section>
      <section className="receipt-panel" aria-label="Receipt processing" hidden={activeModule !== 'receipts'}>
        <h2 className="module-title">Receipt processing</h2>
        <ReceiptWorkflow key={receiptRevision} disabled={uploading} onSavingChange={setReceiptSaving}
          onSaved={receiptSaved} onSaveUncertain={receiptSaveUncertain} />
      </section>
    </main>
  )
}
