const rupees = new Intl.NumberFormat('en-IN', {
  style: 'currency', currency: 'INR', maximumFractionDigits: 2, trailingZeroDisplay: 'stripIfInteger',
})
export const money = (amount) => rupees.format(amount)

const days = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
// Both take ISO dates like 2026-11-01.
export const day = (iso) => days.format(new Date(iso))
export const dayRange = (start, end) => days.formatRange(new Date(start), new Date(end))

const DAY_MS = 24 * 60 * 60 * 1000

// Adds the days without spending, so gaps show as gaps.
export function everyDay(daily) {
  const amounts = new Map(daily.map(({ date, amount }) => [date, amount]))
  const filled = []
  const last = Date.parse(daily.at(-1).date)
  for (let time = Date.parse(daily[0].date); time <= last; time += DAY_MS) {
    const date = new Date(time).toISOString().slice(0, 10)
    filled.push({ date, amount: amounts.get(date) ?? 0 })
  }
  return filled
}
