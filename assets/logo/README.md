# Yardbird logo

The mark is a crimson bird perched on a forked branch. The branch is the Y of "Yardbird", so the mark and the wordmark share one shape.

## Files

| File | Use |
|---|---|
| `yardbird-mark.svg` | Mark on light backgrounds. Also works as a favicon. |
| `yardbird-mark-dark.svg` | Mark on dark backgrounds. |
| `yardbird-wordmark.svg` | Horizontal lockup (branch Y + "ardbird") on light backgrounds. |
| `yardbird-wordmark-dark.svg` | Horizontal lockup on dark backgrounds. |
| `yardbird-icon.svg` | App icon and profile picture (mark on an ink tile). |
| `*.png` | Transparent 1024 px renders of each SVG, for slides and anywhere SVG isn't accepted. |
| `yardbird-whatsapp.jpg` | The WhatsApp bot's profile picture: the icon on a full ink square, 640 px, inside WhatsApp's circle crop. `backend/dev/set_whatsapp_profile.py` uploads it. |

## Colors

| Name | Hex | Use |
|---|---|---|
| Crimson | `#A51C30` | Bird on light backgrounds |
| Crimson (dark) | `#C9344A` | Bird on dark backgrounds |
| Ink | `#1E1B18` | Branch and text on light backgrounds; icon tile |
| Cream | `#F5F1E8` | Branch and text on dark backgrounds |

## Notes

- The bird's eye is a hole in the shape, not a filled dot, so the mark sits on any background color.
- The wordmark sets "ardbird" in DM Sans Bold and falls back to Avenir Next, Helvetica Neue, or Arial when DM Sans isn't installed. Once the typeface is final, convert the text to outlines so it renders identically everywhere.
- Keep clear space of at least the branch's stroke width around the mark. Don't recolor the bird, add gradients or shadows, or place the mark on crimson.
