// Chat's question box, pinned under the transcript. Enter sends and Shift+Enter starts
// a new line (an IME composing a word keeps its Enter). It grows with the text up to a
// few lines, then scrolls. The counter appears near the 500-character limit. While an
// answer is on its way the user can type, but not send.
import { forwardRef, useLayoutEffect, useRef } from 'react'
import { SendIcon } from '../icons.jsx'
import { COUNTER_FROM, QUESTION_LIMIT } from '../../chat.js'

const MAX_HEIGHT = 140 // px: about five lines, then it scrolls

const Composer = forwardRef(function Composer({ value, onChange, onSend, busy }, ref) {
  const own = useRef(null)
  const area = ref ?? own
  const trimmed = value.trim()
  const canSend = trimmed.length > 0 && !busy

  // Fit the box to its text: shrink to one line, then grow to what it holds.
  useLayoutEffect(() => {
    const el = area.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, MAX_HEIGHT)}px`
  }, [value, area])

  function submit(e) {
    e.preventDefault()
    if (canSend) onSend(trimmed)
  }

  return (
    <form className="chat-composer" onSubmit={submit}>
      <div className="chat-composer-box">
        <label htmlFor="chat-input" className="sr-only">
          Ask about events
        </label>
        <textarea
          id="chat-input"
          ref={area}
          className="chat-input"
          rows={1}
          value={value}
          maxLength={QUESTION_LIMIT}
          placeholder="Ask about events on campus…"
          enterKeyHint="send"
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) submit(e)
          }}
          aria-describedby={value.length >= COUNTER_FROM ? 'chat-counter' : undefined}
        />
        <button type="submit" className="btn btn-primary chat-send" disabled={!canSend} aria-label="Send">
          <SendIcon size={16} />
          <span className="chat-send-label">Send</span>
        </button>
      </div>
      {value.length >= COUNTER_FROM && (
        <p id="chat-counter" className={`chat-counter${value.length >= QUESTION_LIMIT ? ' chat-counter-full' : ''}`} aria-live="polite">
          {value.length} / {QUESTION_LIMIT}
        </p>
      )}
    </form>
  )
})

export default Composer
