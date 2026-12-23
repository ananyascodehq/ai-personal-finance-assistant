// Sends one question to the backend and returns { reply, history }.
export async function sendMessage(message, history) {
  let response
  try {
    response = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message, history }),
    })
  } catch {
    throw new Error("Can't reach the server. Is the backend running?")
  }

  const data = await response.json().catch(() => null)
  if (!response.ok || !data) {
    const detail = data?.detail
    // FastAPI validation errors send a list, not a sentence.
    throw new Error(typeof detail === 'string' ? detail : "Can't get an answer. Is the backend running?")
  }
  return data
}

// Makes a CSV the expense data the chatbot answers from; returns { warnings }.
export async function uploadExpenses(file) {
  const body = new FormData()
  body.append('file', file)
  let response
  try {
    response = await fetch('/api/upload', { method: 'POST', body })
  } catch {
    const error = new Error("Can't reach the server. Is the backend running?")
    error.uncertain = true
    throw error
  }

  const data = await response.json().catch(() => null)
  if (!response.ok || !data) {
    const detail = data?.detail
    const error = new Error(typeof detail === 'string' ? detail : "Can't upload the file. Is the backend running?")
    error.uncertain = response.ok || !data
    throw error
  }
  return data
}

// Returns the spending summary of the active expense data.
export async function getAnalysis() {
  let response
  try {
    response = await fetch('/api/expenses/analysis')
  } catch {
    throw new Error("Can't reach the server. Is the backend running?")
  }

  const data = await response.json().catch(() => null)
  if (!response.ok || !data) {
    const detail = data?.detail
    throw new Error(typeof detail === 'string' ? detail : "Can't load your spending. Is the backend running?")
  }
  return data
}
