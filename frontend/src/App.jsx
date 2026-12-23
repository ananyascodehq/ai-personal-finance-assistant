import { useEffect, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import Markdown from 'react-markdown'
import { getAnalysis, sendMessage, uploadExpenses } from './api.js'
import { Dashboard } from './Dashboard.jsx'
import { dayRange } from './format.js'
import { Icon } from './Icon.jsx'
import { ReceiptWorkflow } from './ReceiptWorkflow.jsx'
import { Reply } from './Reply.jsx'

const EXAMPLES = [
  'How much did I spend in total?',
  'What are my top 3 expense categories?',
  'How much emergency fund should I maintain?',
]
const CHIPS = ['Where did I overspend?', 'Where can I save money?']

export default function App() {
  const [history, setHistory] = useState([])
  const [input, setInput] = useState('')
  const [pending, setPending] = useState(null) // question waiting for an answer
  const [error, setError] = useState('')
  const [file, setFile] = useState(null) // CSV chosen but not analyzed yet
  const [lastFile, setLastFile] = useState('')
  const [uploading, setUploading] = useState(false)
  const [notice, setNotice] = useState('')
  const [uploadError, setUploadError] = useState('')
  const [chatOpen, setChatOpen] = useState(() => window.matchMedia('(min-width: 1100px)').matches)
  const [view, setView] = useState('chat') // what the chat window shows: chat or receipts
  const [receiptRevision, setReceiptRevision] = useState(0)
  const [receiptSaving, setReceiptSaving] = useState(false)
  const [receiptWaiting, setReceiptWaiting] = useState(false)
  const [analysis, setAnalysis] = useState(null)
  const [analysisError, setAnalysisError] = useState('')
  const [loading, setLoading] = useState(true)
  const [updatedAt, setUpdatedAt] = useState(null)
  const latestLoad = useRef(0)
  const messageList = useRef(null)
  const chatInput = useRef(null)
  const backButton = useRef(null)
  const launcher = useRef(null)
  const busy = uploading || Boolean(pending) || receiptSaving

  useEffect(() => { loadAnalysis() }, [])

  useEffect(() => {
    // A file dropped outside a drop box would make the browser leave the app and lose the chat.
    const block = (event) => {
      if (event.defaultPrevented || !event.dataTransfer?.types.includes('Files')) return
      event.preventDefault()
      event.dataTransfer.dropEffect = 'none'
    }
    window.addEventListener('dragover', block)
    window.addEventListener('drop', block)
    return () => {
      window.removeEventListener('dragover', block)
      window.removeEventListener('drop', block)
    }
  }, [])

  useEffect(() => {
    messageList.current.scrollTop = messageList.current.scrollHeight
  }, [chatOpen, view, history, pending, error])

  async function loadAnalysis() {
    const load = ++latestLoad.current
    setLoading(true)
    let data = null
    let message = ''
    try {
      data = await getAnalysis()
    } catch (e) {
      message = e.message
    }
    if (load !== latestLoad.current) return // a newer load has started
    setAnalysis(data) // cleared on failure: old figures may belong to a replaced file
    setAnalysisError(message)
    if (data) setUpdatedAt(new Date())
    setLoading(false)
  }

  function openChat(nextView) {
    flushSync(() => { setChatOpen(true); setView(nextView) })
    const target = nextView === 'chat' ? chatInput : backButton
    target.current.focus()
  }

  function minimizeChat() {
    flushSync(() => setChatOpen(false))
    launcher.current.focus()
  }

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
    loadAnalysis() // the chatbot can add expenses
  }

  function chooseCsv(chosen) {
    const isCsv = /\.csv$/i.test(chosen.name) // a dropped file skips the picker's filter
    setUploadError(isCsv ? '' : `${chosen.name} is not a CSV file. Choose a .csv file.`)
    if (isCsv) setFile(chosen)
  }

  async function upload() {
    if (!file || busy) return
    setUploading(true)
    setNotice('')
    setError('')
    setUploadError('')
    try {
      const { warnings } = await uploadExpenses(file)
      setHistory([])
      setInput('')
      setFile(null)
      setLastFile(file.name)
      setReceiptRevision((revision) => revision + 1)
      await loadAnalysis() // so the notice never sits above the previous file's figures
      setNotice([`Now using ${file.name}. Chat history and receipt review cleared.`, ...warnings].join(' '))
    } catch (e) {
      if (e.uncertain) {
        setHistory([])
        setReceiptRevision((revision) => revision + 1)
        setNotice('Upload result uncertain. Chat history and receipt review cleared.')
        loadAnalysis()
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
    loadAnalysis()
  }

  function receiptSaveUncertain(code) {
    setHistory([])
    setInput('')
    setUploadError('')
    setNotice(code === 'dataset_changed'
      ? 'Active expense dataset changed. Chat history cleared. Process the receipt again.'
      : 'Receipt save status uncertain. Chat history cleared. Retry the same review to check the save.')
    loadAnalysis()
  }

  const messages = pending ? [...history, { role: 'user', content: pending }] : history
  const noticeLine = notice && <p className="app-notice" role="status">{notice}</p>
  const noticeInChat = chatOpen && view === 'receipts'

  return (
    <div className={`app-shell ${chatOpen ? 'chat-open' : ''}`}>
      <aside className="sidebar">
        <div className="brand"><span className="badge"><Icon name="logo" /></span>Finance Assistant</div>
        <nav aria-label="Main">
          <button type="button" aria-current="page" onClick={() => window.scrollTo(0, 0)}><Icon name="analysis" />Analysis</button>
          <button type="button" onClick={() => openChat('chat')}><Icon name="chat" />Chat</button>
          <button type="button" onClick={() => openChat('receipts')}><Icon name="receipt" />Receipts</button>
        </nav>
        {analysis?.transactions > 0 && (
          <div className="dataset">
            <span>Active dataset</span>
            <strong>expenses.csv</strong>
            <span>
              {analysis.transactions.toLocaleString('en-IN')} transactions · {dayRange(analysis.date_range.start, analysis.date_range.end)}
            </span>
          </div>
        )}
      </aside>

      <Dashboard analysis={analysis} loading={loading} error={analysisError} updatedAt={updatedAt}
        file={file} lastFile={lastFile} busy={busy} uploading={uploading} uploadError={uploadError} notice={!noticeInChat && noticeLine}
        onChoose={chooseCsv} onAnalyze={upload} onRefresh={loadAnalysis} onAsk={() => openChat('chat')} />

      <section className="chat-window" role="dialog" aria-label="Finance assistant chat" hidden={!chatOpen}
        onKeyDown={(e) => { if (e.key === 'Escape') minimizeChat() }}>
        <header>
          <span className="badge"><Icon name={view === 'chat' ? 'spark' : 'receipt'} /></span>
          <div className="chat-title">
            <strong>{view === 'chat' ? 'Assistant' : 'Add a receipt'}</strong>
            <span>Using expenses.csv</span>
          </div>
          {view === 'chat' && history.length > 0 && !busy && (
            <button type="button" aria-label="New chat" title="New chat"
              onClick={() => { setHistory([]); setError(''); chatInput.current.focus() }}><Icon name="plus" size={20} /></button>
          )}
          {view === 'receipts' && <button type="button" ref={backButton} onClick={() => openChat('chat')}>Back to chat</button>}
          <button type="button" aria-label="Minimize chat" onClick={minimizeChat}><Icon name="minimize" size={20} /></button>
        </header>

        <div className="chat-panel" hidden={view !== 'chat'}>
          <div className="messages" aria-live="polite" ref={messageList}>
            {messages.length === 0 && (
              <div className="empty">
                <Reply>Hi! Ask me about your expenses or basic personal finance, or attach a receipt. You could start with:</Reply>
                {EXAMPLES.map((q) => (
                  <button type="button" key={q} disabled={busy} onClick={() => ask(q)}>{q}</button>
                ))}
              </div>
            )}
            {messages.map((m, i) => (m.role === 'user'
              ? <div key={i} className="message user"><Markdown>{m.content}</Markdown></div>
              : <Reply key={i} className="message assistant"><Markdown>{m.content}</Markdown></Reply>
            ))}
            {pending && <Reply className="message assistant"><p className="thinking">Thinking…</p></Reply>}
            {error && <p className="error" role="alert">{error}</p>}
          </div>

          <div className="composer">
            <div className="chips">
              {CHIPS.map((q) => <button type="button" key={q} disabled={busy} onClick={() => ask(q)}>{q}</button>)}
            </div>
            <form onSubmit={(e) => { e.preventDefault(); ask(input) }}>
              <button type="button" className="attach" aria-label="Attach a receipt" onClick={() => openChat('receipts')}>
                <Icon name="attach" size={20} />
              </button>
              <input
                ref={chatInput}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder="Ask a question or attach a receipt"
                aria-label="Your question"
              />
              <button className="send" aria-label="Send message" disabled={busy || !input.trim()}><Icon name="send" /></button>
            </form>
          </div>
        </div>

        {/* Hidden, not unmounted, so a half-finished review survives minimizing. */}
        <div className="receipt-panel" hidden={view !== 'receipts'}>
          {noticeInChat && noticeLine}
          <ReceiptWorkflow key={receiptRevision} disabled={uploading || Boolean(pending)} onSavingChange={setReceiptSaving}
            onReviewChange={setReceiptWaiting} onSaved={receiptSaved} onSaveUncertain={receiptSaveUncertain} />
        </div>
      </section>

      {!chatOpen && (
        <button type="button" ref={launcher} className="launcher" onClick={() => openChat(receiptWaiting ? 'receipts' : view)}
          aria-label={receiptWaiting ? 'Ask assistant, 1 receipt waiting for review' : undefined}>
          <span className="badge"><Icon name="chat" size={20} />{receiptWaiting && <i />}</span>Ask assistant
        </button>
      )}
    </div>
  )
}
