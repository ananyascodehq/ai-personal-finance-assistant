import { useState } from 'react'

const hasFiles = (event) => event.dataTransfer.types.includes('Files')

// A box that accepts one dragged file. The file picker inside it stays the keyboard route.
export function DropZone({ className = '', disabled, onFile, children, ...rest }) {
  const [over, setOver] = useState(false)

  function drag(event) {
    if (disabled || !hasFiles(event)) return
    event.preventDefault()
    setOver(true)
  }

  function leave(event) {
    if (!event.currentTarget.contains(event.relatedTarget)) setOver(false)
  }

  function drop(event) {
    setOver(false)
    if (disabled || !hasFiles(event)) return
    event.preventDefault()
    const file = event.dataTransfer.files[0]
    if (file) onFile(file)
  }

  return (
    <div {...rest} className={`drop-zone ${over ? 'over' : ''} ${className}`} onDragEnter={drag} onDragOver={drag} onDragLeave={leave} onDrop={drop}>
      {children}
    </div>
  )
}
