// A small burst of confetti from a button: a full burst when the user says I'll go, a
// smaller, softer one for Maybe and for the ♥ Interested heart (the deck's swipe right).
// Plain DOM and the Web Animations API, no library: the pieces go in one fixed layer over
// the page (over dialogs too), fly out and fade, and the layer removes itself when the
// last one lands. It never blocks clicks.
//
// Skipped for viewers who ask for reduced motion and where element.animate is missing
// (tests run in jsdom).

const STYLES = {
  // Crimson, gold and white, the app's own colors.
  going: { count: 18, distance: 70, size: 7, duration: 750, colors: ['#a51c30', '#c0233b', '#ffc145', '#ffffff', '#ff5c7a'] },
  // Fewer, smaller, closer, in Maybe's amber: Maybe and the heart.
  interested: { count: 9, distance: 42, size: 5, duration: 600, colors: ['#ffc145', '#ffd780', '#fff1cc'] },
}

const reduceMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false

/** Burst confetti from the center of `element`. `kind` is 'going' or 'interested'. */
export function celebrate(element, kind = 'going') {
  const style = STYLES[kind]
  if (!style || !element?.getBoundingClientRect || reduceMotion()) return
  if (typeof document.body.animate !== 'function') return

  const box = element.getBoundingClientRect()
  const layer = document.createElement('div')
  layer.className = 'confetti'
  layer.setAttribute('aria-hidden', 'true')
  layer.style.left = `${box.left + box.width / 2}px`
  layer.style.top = `${box.top + box.height / 2}px`
  document.body.appendChild(layer)

  const flights = []
  for (let i = 0; i < style.count; i++) {
    const piece = document.createElement('span')
    const round = i % 3 === 0
    const size = style.size * (0.7 + Math.random() * 0.6)
    piece.style.width = `${size}px`
    piece.style.height = `${round ? size : size * 0.45}px`
    piece.style.borderRadius = round ? '50%' : '1px'
    piece.style.background = style.colors[i % style.colors.length]
    layer.appendChild(piece)

    // Mostly upward and outward, spread evenly with a little jitter, then a short fall.
    const angle = -Math.PI / 2 + ((i / style.count) * 2 - 1) * (Math.PI * 0.62) + (Math.random() - 0.5) * 0.3
    const distance = style.distance * (0.6 + Math.random() * 0.5)
    const x = Math.cos(angle) * distance
    const y = Math.sin(angle) * distance
    const spin = (Math.random() - 0.5) * 540
    flights.push(
      piece.animate(
        [
          { transform: 'translate(-50%, -50%) scale(0.4)', opacity: 1 },
          { transform: `translate(calc(-50% + ${x}px), calc(-50% + ${y}px)) rotate(${spin / 2}deg) scale(1)`, opacity: 1, offset: 0.55 },
          { transform: `translate(calc(-50% + ${x * 1.15}px), calc(-50% + ${y + 22}px)) rotate(${spin}deg) scale(0.8)`, opacity: 0 },
        ],
        { duration: style.duration * (0.85 + Math.random() * 0.3), easing: 'cubic-bezier(0.2, 0.7, 0.3, 1)', fill: 'forwards' },
      ).finished,
    )
  }
  Promise.allSettled(flights).then(() => layer.remove())
}
