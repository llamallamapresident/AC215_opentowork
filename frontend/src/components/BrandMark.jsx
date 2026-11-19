// The Yardbird mark (assets/logo): a crimson bird perched on a branch shaped like a Y,
// drawn inline so it follows the theme. public/logo.svg is the dark-background variant,
// whose cream branch all but vanishes on the light theme's pale bar; here the branch is
// cream on dark and ink on light, and the bird the matching crimson (styles/shell.css,
// colors from assets/logo/README.md). Decorative: the word "Yardbird" sits beside it.
import '../styles/shell.css'

export default function BrandMark({ size = 28 }) {
  return (
    <svg className="brand-mark" width={size} height={size} viewBox="0 0 100 100" aria-hidden="true" focusable="false">
      <path className="brand-mark-branch" d="M56 94V60M56 60Q52 42 26 30M56 60Q60 40 88 24" fill="none" strokeWidth="9" strokeLinecap="round" />
      <g className="brand-mark-bird" transform="translate(7.4 -7) scale(.42)">
        <path d="M34 52 4 62 10 80Z" />
        <ellipse cx="48" cy="58" rx="25" ry="16" transform="rotate(-15 48 58)" />
        <path fillRule="evenodd" d="M55 38a13 13 0 1 0 26 0a13 13 0 1 0-26 0zM69.4 34a2.6 2.6 0 1 0 5.2 0a2.6 2.6 0 1 0-5.2 0z" />
        <path d="M79 33 95 39 79 43Z" />
        <path className="brand-mark-legs" d="M44 73 42 88M54 72 54 88" fill="none" strokeWidth="3" strokeLinecap="round" />
      </g>
    </svg>
  )
}
