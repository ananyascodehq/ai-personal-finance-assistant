import { Icon } from './Icon.jsx'

// Something the assistant says: a small badge beside a speech bubble.
export function Reply({ className = '', children }) {
  return (
    <div className="reply">
      <span className="reply-badge"><Icon name="spark" size={16} /></span>
      <div className={`bubble ${className}`}>{children}</div>
    </div>
  )
}
