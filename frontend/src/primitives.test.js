// The shared primitives other pages build on: Modal (focus, keys, the page behind),
// Segmented (a radio group driven by the arrow keys), Avatar and FriendsGoing.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, createElement as h, createRef } from 'react'
import { createRoot } from 'react-dom/client'
import Modal, { ModalHeader, isModalOpen } from './components/Modal.jsx'
import Segmented from './components/Segmented.jsx'
import Avatar, { avatarColor } from './components/Avatar.jsx'
import FriendsGoing from './components/FriendsGoing.jsx'

globalThis.IS_REACT_ACT_ENVIRONMENT = true

const mounted = []

/** Render into a container on <body>, as the app's #root is. */
async function render(element) {
  const container = document.createElement('div')
  container.id = 'root'
  document.body.appendChild(container)
  const root = createRoot(container)
  await act(async () => root.render(element))
  const view = {
    container,
    rerender: (next) => act(async () => root.render(next)),
    unmount: async () => {
      await act(async () => root.unmount())
      container.remove()
    },
  }
  mounted.push(view)
  return view
}

afterEach(async () => {
  while (mounted.length) await mounted.pop().unmount()
  document.body.innerHTML = ''
})

function key(target, name, extra = {}) {
  const event = new KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true, ...extra })
  target.dispatchEvent(event)
  return event
}

const wait = (ms) => act(() => new Promise((resolve) => setTimeout(resolve, ms)))

describe('Modal', () => {
  // A page with a button that opened the dialog, and the dialog with two buttons.
  function page({ open, onClose, initialFocusRef, closeOnBackdrop, variant = 'center' }) {
    return h(
      'div',
      null,
      h('button', { id: 'opener' }, 'Open'),
      h(
        Modal,
        { open, onClose, label: 'Filters', variant, initialFocusRef, closeOnBackdrop },
        h(ModalHeader, { title: 'Filters', id: 'filters-title', onClose }),
        h('div', { className: 'modal-body' }, h('button', { id: 'first' }, 'Free'), h('button', { id: 'last' }, 'Show 12 events')),
      ),
    )
  }

  it('opens as a modal dialog, focused, over an inert page that does not scroll', async () => {
    const onClose = vi.fn()
    const view = await render(page({ open: false, onClose }))
    expect(document.querySelector('[role="dialog"]')).toBeNull()
    expect(isModalOpen()).toBe(false)
    document.getElementById('opener').focus()

    await view.rerender(page({ open: true, onClose }))
    const dialog = document.querySelector('[role="dialog"]')
    expect(dialog.getAttribute('aria-modal')).toBe('true')
    expect(dialog.getAttribute('aria-label')).toBe('Filters')
    expect(dialog.parentElement.parentElement).toBe(document.body) // portaled to <body>
    expect(dialog.classList.contains('modal-center')).toBe(true)
    expect(document.activeElement).toBe(dialog) // never a button that commits something
    expect(isModalOpen()).toBe(true)
    expect(view.container.hasAttribute('inert')).toBe(true)
    expect(document.body.style.overflow).toBe('hidden')
  })

  it('focuses initialFocusRef when given', async () => {
    const ref = createRef()
    const view = await render(h(Modal, { open: true, onClose: () => {}, label: 'Pick', initialFocusRef: ref }, h('h2', { ref, tabIndex: -1 }, 'A pick')))
    expect(document.activeElement).toBe(ref.current)
    await view.unmount()
    expect(isModalOpen()).toBe(false)
  })

  it('closes on Escape without the key reaching the page behind', async () => {
    const onClose = vi.fn()
    const behind = vi.fn()
    window.addEventListener('keydown', behind)
    await render(page({ open: true, onClose }))
    key(document.getElementById('first'), 'Escape')
    expect(onClose).toHaveBeenCalledTimes(1)
    expect(behind).not.toHaveBeenCalled()
    // Keys aimed at the page (focus lost to <body>) never act there either.
    key(document.body, 'ArrowRight')
    expect(behind).not.toHaveBeenCalled()
    window.removeEventListener('keydown', behind)
  })

  it('leaves Escape to a menu open inside it', async () => {
    const onClose = vi.fn()
    await render(
      h(Modal, { open: true, onClose, label: 'Sheet' }, h('div', { className: 'dropdown dropdown-open' }, h('button', { id: 'menu' }, 'When'))),
    )
    key(document.getElementById('menu'), 'Escape')
    expect(onClose).not.toHaveBeenCalled()
  })

  it('keeps Tab inside, cycling both ways', async () => {
    await render(page({ open: true, onClose: () => {} }))
    const close = document.querySelector('.modal-close')
    const last = document.getElementById('last')
    last.focus()
    const forward = key(last, 'Tab')
    expect(forward.defaultPrevented).toBe(true)
    expect(document.activeElement).toBe(close) // the header's close button comes first
    const back = key(close, 'Tab', { shiftKey: true })
    expect(back.defaultPrevented).toBe(true)
    expect(document.activeElement).toBe(last)
    // In the middle, Tab is left to the browser.
    const middle = document.getElementById('first')
    middle.focus()
    expect(key(middle, 'Tab').defaultPrevented).toBe(false)
  })

  it('closes on a click on the backdrop, unless told not to', async () => {
    const onClose = vi.fn()
    const view = await render(page({ open: true, onClose }))
    const click = () => {
      const backdrop = document.querySelector('.modal-backdrop')
      backdrop.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true }))
      backdrop.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    }
    click()
    expect(onClose).toHaveBeenCalledTimes(1)
    await view.rerender(page({ open: true, onClose, closeOnBackdrop: false }))
    click()
    expect(onClose).toHaveBeenCalledTimes(1)
    // The close button calls onClose too.
    document.querySelector('.modal-close').click()
    expect(onClose).toHaveBeenCalledTimes(2)
  })

  it('hands the page back the moment it starts closing, and leaves after its exit', async () => {
    const view = await render(page({ open: false, onClose: () => {} }))
    const opener = document.getElementById('opener')
    opener.focus()
    await view.rerender(page({ open: true, onClose: () => {} }))
    await view.rerender(page({ open: false, onClose: () => {} }))
    // Closing: still drawn for its exit animation, but no longer modal.
    expect(document.querySelector('.modal-root.modal-closing')).not.toBeNull()
    expect(isModalOpen()).toBe(false)
    expect(document.activeElement).toBe(opener)
    expect(view.container.hasAttribute('inert')).toBe(false)
    expect(document.body.style.overflow).toBe('')
    await wait(450) // no animations here: the fallback timer ends it
    expect(document.querySelector('.modal-root')).toBeNull()
  })

  it('stacks: the inner dialog is the modal one until it closes', async () => {
    const outerClose = vi.fn()
    const innerClose = vi.fn()
    const tree = (inner) =>
      h(Modal, { open: true, onClose: outerClose, label: 'Outer' }, h('button', { id: 'remove' }, 'Remove'), h(Modal, { open: inner, onClose: innerClose, label: 'Confirm' }, h('button', { id: 'yes' }, 'Yes')))
    // Both open in one commit, where React sets up the inner dialog first.
    const view = await render(tree(true))
    const outerRoot = document.getElementById('remove').closest('.modal-root')
    const innerRoot = document.getElementById('yes').closest('.modal-root')
    expect(outerRoot.hasAttribute('inert')).toBe(true)
    expect(innerRoot.hasAttribute('inert')).toBe(false)
    expect(innerRoot.style.zIndex).toBe('calc(var(--z-modal) + 1)') // painted over the outer one
    expect(document.activeElement).toBe(innerRoot.querySelector('[role="dialog"]'))
    key(document.getElementById('yes'), 'Escape')
    expect(innerClose).toHaveBeenCalledTimes(1)
    expect(outerClose).not.toHaveBeenCalled()
    await view.rerender(tree(false))
    expect(outerRoot.hasAttribute('inert')).toBe(false)
    expect(isModalOpen()).toBe(true)
    key(document.getElementById('remove'), 'Escape')
    expect(outerClose).toHaveBeenCalledTimes(1)
  })

  it("leaves a nested dialog's Tab to the nested dialog", async () => {
    await render(
      h(
        Modal,
        { open: true, onClose: () => {}, label: 'Outer' },
        h('button', { id: 'outer-button' }, 'Outer'),
        h(Modal, { open: true, onClose: () => {}, label: 'Inner' }, h('button', { id: 'a' }, 'A'), h('button', { id: 'b' }, 'B'), h('button', { id: 'c' }, 'C')),
      ),
    )
    const middle = document.getElementById('b')
    middle.focus()
    expect(key(middle, 'Tab').defaultPrevented).toBe(false) // the browser moves on to C
    const last = document.getElementById('c')
    last.focus()
    key(last, 'Tab')
    expect(document.activeElement.id).toBe('a') // cycles inside the inner dialog
  })

  it('keeps focus on a field that took it with autoFocus, and returns it to the opener', async () => {
    const field = (open) =>
      h('div', null, h('button', { id: 'opener' }, 'Search'), h(Modal, { open, onClose: () => {}, label: 'Search' }, h('input', { id: 'q', autoFocus: true })))
    const view = await render(field(false))
    document.getElementById('opener').focus()
    await view.rerender(field(true))
    expect(document.activeElement.id).toBe('q')
    await view.rerender(field(false))
    expect(document.activeElement.id).toBe('opener')
  })

  it('takes its variant and className', async () => {
    await render(h(Modal, { open: true, onClose: () => {}, labelledBy: 't', variant: 'sheet', className: 'cat-sheet' }, h('h2', { id: 't' }, 'Filters')))
    const dialog = document.querySelector('[role="dialog"]')
    expect(dialog.className).toBe('modal modal-sheet cat-sheet')
    expect(dialog.getAttribute('aria-labelledby')).toBe('t')
    expect(dialog.hasAttribute('aria-label')).toBe(false)
    expect(document.querySelector('.modal-root').classList.contains('modal-root-sheet')).toBe(true)
  })
})

describe('Segmented', () => {
  const options = [
    { value: 'all', label: 'All' },
    { value: 'good', label: 'Good matches' },
    { value: 'top', label: 'Top picks', disabled: true, title: 'Rate a few events on Discover to unlock matches' },
  ]

  async function control(value, onChange) {
    await render(h(Segmented, { options, value, onChange, ariaLabel: 'Match' }))
    return [...document.querySelectorAll('[role="radio"]')]
  }

  it('is a radio group with one tab stop, on the chosen option', async () => {
    const radios = await control('good', () => {})
    const group = document.querySelector('[role="radiogroup"]')
    expect(group.getAttribute('aria-label')).toBe('Match')
    expect(radios.map((r) => r.getAttribute('aria-checked'))).toEqual(['false', 'true', 'false'])
    expect(radios.map((r) => r.tabIndex)).toEqual([-1, 0, -1])
    expect(radios[2].getAttribute('aria-disabled')).toBe('true')
    expect(radios[2].title).toMatch(/unlock matches/)
    expect(group.style.getPropertyValue('--seg-index')).toBe('1')
    expect(group.style.getPropertyValue('--seg-count')).toBe('3')
    expect(group.style.viewTransitionName ?? '').toBe('') // no name unless asked for
  })

  it('moves the choice with the arrow keys, skipping what is disabled', async () => {
    const onChange = vi.fn()
    const radios = await control('all', onChange)
    radios[0].focus()
    key(radios[0], 'ArrowRight')
    expect(onChange).toHaveBeenLastCalledWith('good')
    expect(document.activeElement).toBe(radios[1])
    key(radios[0], 'ArrowLeft') // wraps past the disabled one
    expect(onChange).toHaveBeenLastCalledWith('good')
    key(radios[0], 'End')
    expect(onChange).toHaveBeenLastCalledWith('good')
    radios[2].click() // disabled: nothing
    expect(onChange).toHaveBeenCalledTimes(3)
    radios[1].click()
    expect(onChange).toHaveBeenLastCalledWith('good')
  })

  it('offers the first option to Tab when nothing is chosen', async () => {
    const radios = await control('missing', () => {})
    expect(radios.map((r) => r.tabIndex)).toEqual([0, -1, -1])
    expect(document.querySelector('.seg-thumb')).toBeNull()
  })
})

describe('Avatar and FriendsGoing', () => {
  it("draws a username's initials on a color that stays the same", async () => {
    await render(h('div', null, h(Avatar, { username: 'alice_demo' }), h(Avatar, { username: 'alice_demo', label: true, size: 24 })))
    const [plain, labelled] = document.querySelectorAll('.avatar')
    expect(plain.textContent).toBe('AD')
    expect(plain.getAttribute('aria-hidden')).toBe('true')
    expect(labelled.getAttribute('role')).toBe('img')
    expect(labelled.getAttribute('aria-label')).toBe('alice_demo')
    expect(labelled.style.getPropertyValue('--avatar-size')).toBe('24px')
    expect(avatarColor('alice_demo')).toBe(avatarColor('ALICE_demo'))
    expect(plain.style.background).not.toBe('')
  })

  it('shows nothing when no friend is going', async () => {
    const view = await render(h(FriendsGoing, { event: { friends_going: [] } }))
    expect(view.container.innerHTML).toBe('')
  })

  it('shows faces and the sentence, or a count when compact', async () => {
    const event = { friends_going: ['maya', 'sam', 'lee', 'ana', 'bo'].map((username, i) => ({ id: i + 1, username })) }
    await render(h('div', null, h(FriendsGoing, { event }), h(FriendsGoing, { event, compact: true })))
    const [full, compact] = document.querySelectorAll('.friends-going')
    expect(full.querySelectorAll('.avatar:not(.avatar-more)')).toHaveLength(3)
    expect(full.querySelector('.avatar-more').textContent).toBe('+2')
    expect(full.querySelector('.friends-going-text').textContent).toBe('@maya and 4 friends going')
    expect(compact.querySelector('.friends-going-text').textContent).toBe('5 friends going')
    expect(compact.querySelector('.sr-only').textContent).toBe('@maya and 4 friends going')
    expect(compact.title).toBe('@maya and 4 friends going')
  })
})
