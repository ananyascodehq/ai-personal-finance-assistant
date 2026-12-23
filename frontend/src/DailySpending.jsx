import { useState } from 'react'
import { day, everyDay, money } from './format.js'

// Draws daily_spending from analyze_expenses(): [{"date": "2026-11-01", "total": 450.0}, ...], oldest first.
export function DailySpending({ daily }) {
  const [hovered, setHovered] = useState(null)

  if (!daily?.length) {
    return (
      <section className="card">
        <h2>Daily spending</h2>
        <div className="daily-plot placeholder"><p>Daily spending chart coming soon</p></div>
      </section>
    )
  }

  const bars = everyDay(daily)
  const highest = bars.reduce((top, bar) => (bar.total > top.total ? bar : top))
  const shown = hovered ?? highest
  const labelEvery = Math.ceil(bars.length / Math.max(6, Math.floor(bars.length / 10)))

  return (
    <section className="card">
      <div className="card-head">
        <h2>Daily spending</h2>
        <span>{hovered ? '' : 'Highest: '}<strong>{money(shown.total)}</strong> on {day(shown.date)}</span>
      </div>
      <div className="daily-scroll" aria-hidden="true" onMouseLeave={() => setHovered(null)}>
        <div className="daily-plot" style={{ minWidth: bars.length * 14 }}>
          {bars.map((bar, i) => (
            <div key={bar.date} className="daily-day" onMouseEnter={() => setHovered(bar)}>
              <i style={{ height: `${highest.total ? (bar.total / highest.total) * 100 : 0}%` }} />
              {i % labelEvery === 0 && <span>{day(bar.date).replace(/ \d{4}$/, '')}</span>}
            </div>
          ))}
        </div>
      </div>
      <details className="hint">
        <summary>Show as a table</summary>
        <table>
          <thead><tr><th>Date</th><th>Spent</th></tr></thead>
          <tbody>{daily.map(({ date, total }) => <tr key={date}><td>{date}</td><td>{money(total)}</td></tr>)}</tbody>
        </table>
      </details>
    </section>
  )
}
