import { useState } from 'react'
import { DailySpending } from './DailySpending.jsx'
import { DropZone } from './DropZone.jsx'
import { day, dayRange, money } from './format.js'
import { Icon } from './Icon.jsx'

const COLORS = ['#4F46E5', '#0EA5E9', '#0F9D74', '#D97706', '#DC2626', '#8B5CF6']
const OTHER_COLOR = '#94A3B8'
const FEW_UNUSUAL = 3
const count = (n, word) => `${n.toLocaleString('en-IN')} ${word}${n === 1 ? '' : 's'}`

function change(row, index) {
  if (row.change_percent === null) return index === 0 ? 'No earlier month' : '–'
  return `${row.change_percent > 0 ? '+' : ''}${row.change_percent}%`
}

function Figure({ icon, label, value, note }) {
  return (
    <div className="card figure">
      <span className="figure-icon"><Icon name={icon} /></span>
      <div><span>{label}</span><strong>{value}</strong>{note && <span>{note}</span>}</div>
    </div>
  )
}

function Donut({ categories, total }) {
  const gap = categories.length > 1 ? 0.5 : 0
  let start = 0
  return (
    <div className="donut" aria-hidden="true">
      <svg viewBox="0 0 160 160">
        <circle cx="80" cy="80" r="62" stroke="#EEF0F3" />
        {categories.map(({ name, share, color }) => {
          const offset = -start
          start += share
          return (
            <circle key={name} cx="80" cy="80" r="62" stroke={color} pathLength="100"
              strokeDasharray={`${Math.max(share - gap, 0)} 100`} strokeDashoffset={offset} />
          )
        })}
      </svg>
      <div><span>Total</span><strong>{money(total)}</strong></div>
    </div>
  )
}

function Summary({ analysis, onAsk }) {
  const [showAll, setShowAll] = useState(false)
  const { total, highest_category: highest, date_range: range, monthly_summary: months } = analysis
  const categories = Object.entries(analysis.by_category).map(([name, amount], i) => ({
    name, amount, share: total ? (amount / total) * 100 : 0, color: COLORS[i] ?? OTHER_COLOR,
  }))
  const unusual = analysis.unusual_expenses
  const tied = highest.categories.length > 1
  const { summary_stats: stats, weekday_spending: weekdays } = analysis
  const highestWeekday = Math.max(...weekdays.map(({ total }) => total))

  return (
    <>
      <section className="figures">
        <Figure icon="wallet" label="Total spending" value={money(total)} note={count(analysis.transactions, 'transaction')} />
        <Figure icon="tag" label={tied ? 'Highest categories (tied)' : 'Highest category'} value={highest.categories.join(', ')}
          note={`${money(highest.amount)}${tied ? ' each' : ''} · ${highest.percent}%`} />
        <Figure icon="calendar" label="Period" value={dayRange(range.start, range.end)} note={count(months.length, 'month')} />
      </section>

      <section className="figures stats">
        <Figure icon="receipt" label="Avg. transaction" value={money(stats.average_per_transaction)} />
        <Figure icon="logo" label="Avg. per day" value={money(stats.average_per_day)} />
        <Figure icon="calendarCheck" label="Days with spending" value={stats.days_with_spending} />
        <Figure icon="bars" label="Busiest day" value={day(stats.busiest_day.date)} />
      </section>

      <section className="card">
        <h2>Spending by category</h2>
        <div className="breakdown">
          <Donut categories={categories} total={total} />
          <ul>
            {categories.map(({ name, amount, share, color }) => (
              <li key={name}>
                <i style={{ background: color }} />
                <span className="name">{name}</span><strong>{money(amount)}</strong><span className="share">{share.toFixed(1)}%</span>
              </li>
            ))}
          </ul>
        </div>
      </section>

      <section className="card">
        <h2>Category details</h2>
        <div className="table-scroll" tabIndex={0}>
          <table>
            <thead><tr><th>Category</th><th>Total</th><th>Expenses</th><th>Average</th><th>Share</th></tr></thead>
            <tbody>
              {analysis.category_details.map((row) => (
                <tr key={row.category}>
                  <td>{row.category}</td><td><strong>{money(row.total)}</strong></td><td>{row.count}</td><td>{money(row.average)}</td><td>{row.percent}%</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <DailySpending daily={analysis.daily_spending} />

      <section className="card">
        <h2>Spending by weekday</h2>
        {weekdays.map(({ day: name, total: spent }) => (
          <div key={name} className="top-category">
            <div><strong>{name}</strong><span>{money(spent)}</span></div>
            <div className="bar"><div style={{ width: `${highestWeekday ? (spent / highestWeekday) * 100 : 0}%`, background: 'var(--accent)' }} /></div>
          </div>
        ))}
      </section>

      <div className="columns">
        <section className="card top-categories">
          <h2>Top 3 categories</h2>
          {analysis.top_3.map(({ category, amount, percent }, i) => (
            <div key={category} className="top-category">
              <div><strong>{category}</strong><span>{money(amount)} · {percent}%</span></div>
              <div className="bar"><div style={{ width: `${percent}%`, background: COLORS[i] }} /></div>
            </div>
          ))}
        </section>
        <section className="card insights">
          <h2><Icon name="spark" />Insights</h2>
          <ul>{analysis.insights.map((text) => <li key={text}>{text}</li>)}</ul>
          <button type="button" className="link" onClick={onAsk}>Ask the assistant about this →</button>
        </section>
      </div>

      <section className="card">
        <h2>Top 5 expenses</h2>
        <div className="table-scroll" tabIndex={0}>
          <table>
            <thead><tr><th>Date</th><th>Category</th><th>Description</th><th>Amount</th></tr></thead>
            <tbody>
              {analysis.top_expenses.map((expense, i) => (
                <tr key={i}>
                  <td>{expense.date}</td><td>{expense.category}</td><td>{expense.description || '–'}</td><td><strong>{money(expense.amount)}</strong></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {unusual.length > 0 && (
        <section className="card unusual">
          <h2><Icon name="warning" />Unusually high expenses</h2>
          {(showAll ? unusual : unusual.slice(0, FEW_UNUSUAL)).map((expense, i) => (
            <div key={i} className="unusual-item">
              <div><strong>{expense.description || expense.category}</strong><span>{expense.date} · {expense.category}</span></div>
              <p>{expense.reason}</p>
              <strong>{money(expense.amount)}</strong>
            </div>
          ))}
          {unusual.length > FEW_UNUSUAL && (
            <button type="button" className="link" aria-expanded={showAll} onClick={() => setShowAll(!showAll)}>
              {showAll ? 'Show fewer' : `Show all ${unusual.length}`}
            </button>
          )}
        </section>
      )}

      <section className="card">
        <h2>Monthly summary</h2>
        <div className="table-scroll" tabIndex={0}>
          <table>
            <thead><tr><th>Month</th><th>Total</th><th>Top category</th><th>Change</th></tr></thead>
            <tbody>
              {months.map((row, i) => (
                <tr key={row.month}>
                  <td>{row.month}</td><td><strong>{money(row.total)}</strong></td><td>{row.top_category}</td><td>{change(row, i)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  )
}

export function Dashboard({
  analysis, loading, error, updatedAt, file, lastFile, busy, uploading, uploadError, notice, onChoose, onAnalyze, onRefresh, onAsk,
}) {
  const empty = analysis?.transactions === 0

  function choose(event) {
    const chosen = event.target.files[0]
    event.target.value = '' // so the same file can be picked again
    if (chosen) onChoose(chosen)
  }

  return (
    <main className="dashboard">
      <header>
        <h1>Spending insights</h1>
        <p>Upload an expense CSV (Date, Category, Amount, Description) to see your spending summary.</p>
      </header>

      <section className="card">
        <DropZone className={empty ? 'prompt' : 'upload-row'} disabled={busy} onFile={onChoose}>
          {empty && (
            <>
              <span className="badge"><Icon name="upload" size={20} /></span>
              <h2>Upload your expenses to get started</h2>
              <p>Drag your CSV file here or choose it, then select Analyze. You can also add a receipt from the chat.</p>
            </>
          )}
          <div>
            <label className="button file-button">
              Choose file
              <input type="file" accept=".csv,text/csv" onChange={choose} disabled={busy} />
            </label>
            {(file || lastFile) && (
              <span className={`file-name ${file ? '' : 'done'}`}><Icon name="file" size={16} />{file?.name ?? lastFile}</span>
            )}
            {!empty && !file && <span className="drop-hint">or drag a CSV here</span>}
          </div>
          <div>
            <button type="button" className="button primary" disabled={busy || !file} onClick={onAnalyze}>
              {uploading ? 'Analyzing…' : 'Analyze'}
            </button>
            <button type="button" className="button outline" disabled={uploading} onClick={onRefresh}>Refresh</button>
          </div>
        </DropZone>
        <p className="hint">
          Analyze replaces your current expenses with this file. Dates without a year (like 01-Nov) are read as 2026.
          {updatedAt && ` · Last updated ${updatedAt.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}`}
        </p>
        {uploadError && <p className="error" role="alert">{uploadError}</p>}
        {notice}
        {analysis?.warnings.length > 0 && (
          <details className="hint">
            <summary>{count(analysis.warnings.length, 'note')} about this data</summary>
            <ul>{analysis.warnings.map((text, i) => <li key={i}>{text}</li>)}</ul>
          </details>
        )}
      </section>

      {error && <p className="card error" role="alert">{error}</p>}
      {!analysis && loading && <p className="card" role="status">Loading your spending…</p>}
      {analysis?.transactions > 0 && <Summary analysis={analysis} onAsk={onAsk} />}
    </main>
  )
}
