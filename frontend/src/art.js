// Generative card art for the deck. Most events have no image, so each card gets a
// deterministic "aurora": two or three soft radial blobs in hues analogous to the
// category's base color, over the category gradient. Seeded by the event's id and
// title, so a card looks the same on every visit and no two cards look alike.
// Pure functions, no DOM: the deck passes the result straight to style.background.

// Category base colors, the same pairs as the thumbnails (styles.css .thumb-*).
const CATEGORY_COLORS = {
  career: ['#2b4c7e', '#567ebb'],
  social: ['#a51c30', '#e0607e'],
  academic: ['#1f6f50', '#4caf85'],
  arts: ['#6a3d9a', '#a97fd6'],
  wellness: ['#1f7a7a', '#4fc3c3'],
  community: ['#a85b1a', '#e0944d'],
  other: ['#4a4e57', '#7b808a'],
}

/** A small string hash (FNV-1a), the seed for an event's art. */
export function hashSeed(text) {
  let h = 0x811c9dc5
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i)
    h = Math.imul(h, 0x01000193)
  }
  return h >>> 0
}

// mulberry32: a tiny deterministic PRNG, plenty for picking blob positions.
function prng(seed) {
  let s = seed
  return () => {
    s = (s + 0x6d2b79f5) | 0
    let t = Math.imul(s ^ (s >>> 15), 1 | s)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

function hexToHsl(hex) {
  const n = parseInt(hex.slice(1), 16)
  const r = ((n >> 16) & 255) / 255
  const g = ((n >> 8) & 255) / 255
  const b = (n & 255) / 255
  const max = Math.max(r, g, b)
  const min = Math.min(r, g, b)
  const l = (max + min) / 2
  if (max === min) return [0, 0, l * 100]
  const d = max - min
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min)
  let h
  if (max === r) h = ((g - b) / d + (g < b ? 6 : 0)) / 6
  else if (max === g) h = ((b - r) / d + 2) / 6
  else h = ((r - g) / d + 4) / 6
  return [h * 360, s * 100, l * 100]
}

const hsla = (h, s, l, a) =>
  `hsla(${Math.round((h + 360) % 360)}, ${Math.round(Math.min(100, Math.max(0, s)))}%, ${Math.round(Math.min(92, Math.max(8, l)))}%, ${a})`

/**
 * The CSS `background` for one event's card: 2-3 aurora blobs (hue-shifted a little
 * off the category's own colors, never into another category's), then the base
 * gradient. Stable for a given event.
 */
export function aurora(event) {
  const [c0, c1] = CATEGORY_COLORS[event.category] ?? CATEGORY_COLORS.other
  const rand = prng(hashSeed(`${event.id ?? ''}:${event.title ?? ''}`))
  const [h0, s0, l0] = hexToHsl(c0)
  const [h1, s1, l1] = hexToHsl(c1)

  const layers = []
  const blobs = 2 + (rand() < 0.5 ? 1 : 0)
  for (let i = 0; i < blobs; i++) {
    const [h, s, l] = i % 2 ? [h1, s1, l1] : [h0, s0, l0]
    const hue = h + (rand() * 2 - 1) * 24 // analogous: a nudge, not a new color
    const light = l + 6 + rand() * 14
    const cx = Math.round(10 + rand() * 80)
    const cy = Math.round(5 + rand() * 75)
    const rx = Math.round(34 + rand() * 30)
    const ry = Math.round(26 + rand() * 26)
    const alpha = (0.35 + rand() * 0.3).toFixed(2)
    layers.push(
      `radial-gradient(${rx}% ${ry}% at ${cx}% ${cy}%, ${hsla(hue, s + 8, light, alpha)} 0%, transparent 70%)`,
    )
  }
  const angle = Math.round(150 + rand() * 25)
  layers.push(`linear-gradient(${angle}deg, ${c0}, ${c1})`)
  return layers.join(', ')
}
