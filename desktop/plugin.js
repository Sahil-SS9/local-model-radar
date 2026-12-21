// Model Radar, the Hermes Desktop half. The browser web app loads the same file (Hermes serves desktop plugins to
// it), so this one page works on the desktop, in a browser tab and in a phone browser.
//
// The radar page never comes from a localhost address: on a phone that would point at the phone itself. Everything
// travels through ctx.rest, the plugin's own backend, carrying the user's session:
//   1. GET /frame gives the frame's first document: a small loader (it lives in the backend, so this file holds no
//      markup).
//   2. The loader posts 'model-radar:ready'; this file fetches GET /page (the whole radar as one document) and
//      posts it back as 'model-radar:boot'. A message, because the page is too big for a data: address (2 MB cap).
//   3. Links in the radar post 'model-radar:open'; this file opens web addresses only, through ctx.os.openExternal.
//
// Inside the SDK surface only (catalog rule 8): the frame is the SDK's SandboxedFrame (opaque origin, scripts only:
// the radar cannot reach the app, its storage or the bridge); messages are trusted only from this plugin's own frame
// and only in the typed shapes above; the message listener and the timer are the plugin-scoped ones the host removes
// on unload. State is the SDK's atom, read with the SDK's useValue, as the SDK's data-layer section shows; no other
// hooks. Children always ride in props.children.

import { SandboxedFrame, atom, useValue } from '@hermes/plugin-sdk'
import { jsx } from 'react/jsx-runtime'

const ROUTES_AREA = 'routes'
const SIDEBAR_NAV_AREA = 'sidebar.nav'
const PATH = '/model-radar'
const READY = 'model-radar:ready'
const BOOT = 'model-radar:boot'
const OPEN = 'model-radar:open'
const REFRESH_MS = 10 * 60 * 1000 // a new daily run shows up within ten minutes
const BACKGROUND = '#111113'

// phase: 'loading' | 'ready' | 'message'. `version` is the data's timestamp: a new one remounts the frame.
const view = atom({ phase: 'loading', src: null, version: null, message: null })

let host = null  // the plugin context: rest, the OS door
let frame = null // the radar's frame while the page is shown

function el(tag, props, ...kids) {
  if (!kids.length) return jsx(tag, props)
  return jsx(tag, { ...props, children: kids.length === 1 ? kids[0] : kids.map((kid, index) =>
    kid && typeof kid === 'object' && kid.key == null ? jsx(kid.type, { ...kid.props }, String(index)) : kid) })
}

function say(message) {
  view.set({ phase: 'message', src: null, version: null, message })
}

async function refresh() {
  if (!host) return
  let loader, status
  try {
    [loader, status] = await Promise.all([host.rest('/frame'), host.rest('/status')])
  } catch {
    say('Model Radar cannot reach its backend. Turn the plugin on for this agent in Capabilities → Plugins, ' +
        'then try again.')
    return
  }
  if (!loader || typeof loader.src !== 'string' || !loader.src.startsWith('data:text/html;')) {
    say('Model Radar\'s backend sent something unexpected. Update the plugin, then try again.')
    return
  }
  if (!status || !status.ready) {
    say((status && status.message) || 'Model Radar has not run yet: the first daily run fills this in.')
    return
  }
  const now = view.get()
  if (now.phase !== 'ready' || now.version !== status.data_at || now.src !== loader.src) {
    view.set({ phase: 'ready', src: loader.src, version: status.data_at, message: null })
  }
}

async function deliver(target) {
  let reply
  try {
    reply = await host.rest('/page')
  } catch {
    reply = { ready: false, message: 'Model Radar cannot reach its backend.' }
  }
  if (!frame || frame.contentWindow !== target) return // the page was left or remounted meanwhile
  const message = reply && reply.ready && typeof reply.html === 'string'
    ? { type: BOOT, html: reply.html }
    : { type: BOOT, message: (reply && reply.message) || 'Model Radar has nothing to show yet.' }
  try { target.postMessage(message, '*') } catch { /* the frame went away */ }
}

function onMessage(event) {
  if (!frame || !host || event.source !== frame.contentWindow) return
  const data = event.data
  if (!data || typeof data.type !== 'string') return
  if (data.type === READY) { deliver(event.source); return }
  if (data.type !== OPEN || typeof data.url !== 'string') return
  let url
  try { url = new URL(data.url) } catch { return }
  if (url.protocol === 'https:' || url.protocol === 'http:') host.os.openExternal(url.href)
}

function Notice(props) {
  return el('div', { style: { margin: '48px auto', maxWidth: '560px', padding: '0 24px', color: '#ece6dc',
                              font: '14px/1.6 system-ui, sans-serif' } },
    el('p', { style: { margin: '0 0 12px' } }, props.text),
    props.retry ? el('button', { type: 'button', onClick: () => { view.set({ phase: 'loading', src: null,
      version: null, message: null }); refresh() }, style: { padding: '6px 14px', borderRadius: '999px', border: 0,
      cursor: 'pointer', background: '#f0b35a', color: '#1d1406', fontWeight: 600 } }, 'Try again') : null)
}

function RadarPage() {
  const state = useValue(view)
  let body
  if (state.phase === 'ready') {
    body = jsx(SandboxedFrame, {
      src: state.src,
      title: 'Model Radar',
      ref: node => { frame = node },
      style: { border: 0, display: 'block', width: '100%', height: '100%', background: BACKGROUND }
    }, state.version || 'radar')
  } else {
    body = el(Notice, { text: state.phase === 'loading' ? 'Loading Model Radar…' : state.message,
                        retry: state.phase === 'message' })
  }
  return el('div', { style: { position: 'relative', height: '100%', width: '100%', background: BACKGROUND,
                              overflow: 'auto' } }, body)
}

// ---- Settings → Plugins → Model Radar: sources, machines, daily run, testing ----
// Plain DOM inside one host-rendered container per sub-page (hook-free), coloured with the app's own theme
// variables. Edits are a draft until Save; Save sends the whole settings object to PUT /settings, which runs the same
// checks as `hermes model-radar ...` and writes nothing when any check fails. Problems show beside their field.

const C = {
  text: 'var(--ui-text-primary, #ece6dc)', dim: 'var(--ui-text-secondary, #bdb6aa)',
  faint: 'var(--ui-text-tertiary, #9a9389)', line: 'var(--ui-stroke-secondary, rgba(255,255,255,.16))',
  card: 'var(--ui-bg-card, rgba(255,255,255,.03))', accent: 'var(--ui-accent, #f0b35a)',
  warn: 'var(--ui-status-warning, #f0a447)',
  // The theme's red is tuned for icons; as text it measured 4.0:1. Blending it a third of the way towards the main
  // text colour darkens it on light themes and lightens it on dark ones, so problems read at AA contrast in both.
  bad: 'color-mix(in srgb, var(--ui-red, #e5484d) 66%, var(--ui-text-primary, #ece6dc))',
  control: 'var(--ui-control-hover-background, rgba(255,255,255,.07))'
}
const HANDLE = /^[A-Za-z0-9_]{1,15}$/
const MACHINE_ID = /^[a-z0-9][a-z0-9-]{0,31}$/
const SCOPE_TEXT = {
  'speed-and-quality': 'Download the candidate, measure its speed and run a short quality check against what the ' +
                       'machine runs now (recommended)',
  'speed-only': 'Download the candidate, measure tokens per second, then delete it',
  'full-suite': 'The full benchmark suite: slower and heavier, more thorough'
}
const prefs = { reply: null, draft: null, message: '', tone: 'info', problems: [], busy: false, loading: null }
const mounts = new Map() // container node -> sub-page

function h(tag, props, ...kids) {
  const node = document.createElement(tag)
  for (const [key, value] of Object.entries(props || {})) {
    if (value == null || value === false) continue
    if (key === 'style') Object.assign(node.style, value)
    else if (key === 'text') node.textContent = String(value)
    else if (key.startsWith('on') && typeof value === 'function') node.addEventListener(key.slice(2).toLowerCase(), value)
    else if (key === 'value' || key === 'checked' || key === 'disabled' || key === 'selected') node[key] = value
    else node.setAttribute(key, value === true ? '' : String(value))
  }
  for (const kid of kids.flat()) {
    if (kid != null && kid !== false) node.append(kid instanceof Node ? kid : document.createTextNode(String(kid)))
  }
  return node
}

function clone(value) { return JSON.parse(JSON.stringify(value)) }

function dirty() { return !!prefs.reply && JSON.stringify(prefs.draft) !== JSON.stringify(prefs.reply.settings) }

function problemsAt(prefix) {
  return prefs.problems.filter(p => p.where === prefix || p.where.startsWith(prefix + '.') ||
                                    p.where.startsWith(prefix + '[')).map(p => p.message)
}

async function loadPrefs() {
  if (!host || prefs.loading) return
  prefs.loading = (async () => {
    try {
      const reply = await host.rest('/settings')
      if (reply && reply.ready) {
        prefs.reply = reply
        prefs.draft = clone(reply.settings)
        prefs.problems = reply.problems || []
      } else {
        prefs.message = (reply && reply.message) || 'Model Radar could not read its settings.'
        prefs.tone = 'bad'
      }
    } catch {
      prefs.message = 'Model Radar cannot reach its backend. Turn the plugin on for this agent in Capabilities → Plugins.'
      prefs.tone = 'bad'
    }
    prefs.loading = null
    paintAll()
  })()
}

async function savePrefs() {
  if (!host || !prefs.draft || prefs.busy) return
  prefs.busy = true
  prefs.message = 'Saving…'
  prefs.tone = 'info'
  paintAll()
  try {
    const reply = await host.rest('/settings', { method: 'PUT', body: prefs.draft })
    if (reply && reply.ok) {
      prefs.reply = reply
      prefs.draft = clone(reply.settings)
      prefs.problems = reply.problems || []
      prefs.message = ['Saved.'].concat(reply.notes || []).join(' ')
      prefs.tone = 'ok'
    } else {
      prefs.problems = (reply && reply.problems) || []
      const n = prefs.problems.length
      prefs.message = 'Not saved: fix the ' + (n === 1 ? 'item' : n + ' items') + ' marked in red.'
      prefs.tone = 'bad'
    }
  } catch {
    prefs.message = 'Not saved: Model Radar cannot reach its backend.'
    prefs.tone = 'bad'
  }
  prefs.busy = false
  paintAll()
}

function discard() {
  if (!prefs.reply) return
  prefs.draft = clone(prefs.reply.settings)
  prefs.problems = prefs.reply.problems || []
  prefs.message = 'Changes discarded.'
  prefs.tone = 'info'
  paintAll()
}

function paintAll() {
  for (const [node, section] of mounts) {
    if (node.isConnected) paint(node, section)
    else mounts.delete(node)
  }
  syncDialog()
}

function mountSection(node, section) {
  if (!node) return
  mounts.set(node, section)
  if (!prefs.reply && !prefs.loading) loadPrefs()
  paint(node, section)
  syncDialog()
}

// ---- small building blocks ----

function intro(text) {
  return h('p', { text, style: { margin: '0 0 18px', fontSize: '13.5px', lineHeight: 1.55, color: C.dim } })
}

function toneColour(tone) {
  return { ok: C.accent, bad: C.bad, info: C.dim }[tone] || C.dim
}

function selectBox(options, value, onChange, label) {
  return h('select', { 'aria-label': label, onChange: e => onChange(e.target.value),
                       style: { width: '100%', padding: '7px 8px', fontSize: '13px', color: C.text,
                                background: C.control, border: '1px solid ' + C.line, borderRadius: '7px' } },
    Object.entries(options).map(([key, text]) => h('option', { value: key, text, selected: key === value })))
}

function fieldNote(messages) {
  return messages.length
    ? h('div', { role: 'alert', style: { marginTop: '6px', fontSize: '13px', lineHeight: 1.45, color: C.bad } },
        messages.join(' '))
    : null
}

function card(...kids) {
  return h('section', { style: { border: '1px solid ' + C.line, borderRadius: '10px', background: C.card,
                                  padding: '14px 16px', marginBottom: '12px' } }, ...kids)
}

function toggleRow(label, help, checked, onChange, disabled, where) {
  const id = 'mr-' + label.toLowerCase().replace(/[^a-z0-9]+/g, '-')
  return card(
    h('div', { style: { display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: '16px' } },
      h('div', { style: { minWidth: 0 } },
        h('label', { for: id, text: label, style: { display: 'block', fontSize: '14px', fontWeight: 600, color: C.text } }),
        h('div', { text: help, style: { marginTop: '4px', fontSize: '12.5px', lineHeight: 1.5, color: C.dim } })),
      h('input', { id, type: 'checkbox', role: 'switch', checked: !!checked, disabled: !!disabled,
                   'aria-checked': String(!!checked), onChange: e => onChange(e.target.checked),
                   style: { width: '20px', height: '20px', marginTop: '2px', accentColor: C.accent,
                            cursor: disabled ? 'not-allowed' : 'pointer', flex: 'none' } })),
    where ? fieldNote(problemsAt(where)) : null)
}

function textInput(value, onInput, placeholder, label, width) {
  return h('input', { type: 'text', value: value == null ? '' : String(value), placeholder: placeholder || '',
                      title: value ? String(value) : null,
                      'aria-label': label, onInput: e => { onInput(e.target.value); syncFooters() },
                      style: { width: width || '100%', boxSizing: 'border-box', padding: '7px 10px', fontSize: '13px',
                               color: C.text, background: C.control, border: '1px solid ' + C.line,
                               borderRadius: '7px', outline: 'none' } })
}

// Typing changes the draft without repainting the page (a repaint would take focus from the field being typed in), so
// only the Save bar and the testing switch are refreshed: Save lights up and the switch waits while there are edits.
function syncFooters() {
  for (const node of mounts.keys()) {
    const bar = node.querySelector('[data-mr-footer]')
    if (bar) bar.replaceWith(fitTheme(footer(), node))
    for (const b of node.querySelectorAll('[data-mr-testing-switch]')) {
      const wait = dirty()
      b.disabled = wait
      b.style.opacity = wait ? 0.55 : 1
      b.style.cursor = wait ? 'not-allowed' : 'pointer'
    }
  }
}

// The sticky Save bar must hide what scrolls under it in every theme: it takes the first solid background colour
// behind it (theme colour variables can be translucent). The theme gives no text colour for its accent, so the Save
// button's text is whichever of near-black and white contrasts more with the accent as this theme resolves it.
let probeCanvas = null

function toRgba(colour) { // any CSS colour the browser can parse, as sRGB bytes; unparseable reads as transparent
  probeCanvas = probeCanvas || Object.assign(document.createElement('canvas'), { width: 1, height: 1 })
  const g = probeCanvas.getContext('2d', { willReadFrequently: true })
  g.clearRect(0, 0, 1, 1)
  g.fillStyle = 'rgba(0, 0, 0, 0)'
  g.fillStyle = colour
  g.fillRect(0, 0, 1, 1)
  return Array.from(g.getImageData(0, 0, 1, 1).data)
}

function luminance([r, g, b]) {
  const lin = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4 }
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)
}

function resolvedColour(node, value) { // a CSS colour (theme variables included) as the browser resolves it here
  const probe = document.createElement('span')
  probe.style.color = value
  node.append(probe)
  const colour = getComputedStyle(probe).color
  probe.remove()
  return colour
}

function inkOnAccent(node) { // near-black or white, whichever contrasts more with the accent this theme resolves
  const L = luminance(toRgba(resolvedColour(node, C.accent)))
  const dark = luminance([20, 20, 20])
  return (L + 0.05) / (dark + 0.05) >= 1.05 / (L + 0.05) ? '#141414' : '#ffffff'
}

function fitTheme(bar, node) {
  bar.style.background = 'Canvas'
  for (let at = node; at && at.nodeType === 1; at = at.parentElement) {
    const colour = getComputedStyle(at).backgroundColor
    if (toRgba(colour)[3] >= 253) { bar.style.background = colour; break }
  }
  const ink = inkOnAccent(node)
  for (const b of bar.querySelectorAll('[data-mr-primary]')) b.style.color = ink
  return bar
}

function button(text, onClick, primary, disabled) {
  return h('button', { type: 'button', text, disabled: !!disabled, onClick, 'data-mr-primary': primary ? '' : null,
                       style: { padding: '7px 14px', fontSize: '13px', fontWeight: 600, borderRadius: '999px',
                                cursor: disabled ? 'not-allowed' : 'pointer', opacity: disabled ? 0.55 : 1,
                                border: primary ? '0' : '1px solid ' + C.line,
                                background: primary ? C.accent : 'transparent', color: primary ? '#1d1406' : C.text } })
}

function labelled(text, control, messages) {
  if (messages && messages.length) { // the field itself is marked, not only the message under it
    control.style.borderColor = C.bad
    control.style.boxShadow = '0 0 0 1px ' + C.bad
    control.setAttribute('aria-invalid', 'true')
  }
  return h('label', { style: { display: 'block', marginTop: '10px' } },
    h('span', { text, style: { display: 'block', marginBottom: '4px', fontSize: '12.5px', color: C.faint } }),
    control, fieldNote(messages || []))
}

function footer() {
  return h('div', { 'data-mr-footer': '', style: { position: 'sticky', bottom: 0, zIndex: 1, display: 'flex',
                                                   alignItems: 'center', gap: '10px', flexWrap: 'wrap',
                                                   padding: '12px 0 12px', marginTop: '8px',
                                                   borderTop: '1px solid ' + C.line,
                                                   boxShadow: '0 -8px 16px -12px rgba(0,0,0,.35)' } },
    button(prefs.busy ? 'Saving…' : 'Save', savePrefs, true, prefs.busy || !dirty()),
    button('Discard changes', discard, false, prefs.busy || !dirty()),
    h('span', { role: 'status', text: prefs.message || (dirty() ? 'Unsaved changes.' : ''),
                style: { fontSize: '13px', color: toneColour(prefs.tone) } }))
}

// ---- the four sub-pages ----

function ago(hours) {
  if (hours == null) return ''
  if (hours < 1) return 'under an hour ago'
  return hours < 48 ? Math.round(hours) + ' hours ago' : Math.round(hours / 24) + ' days ago'
}

function accountLabel(entry) {
  if (!entry) return { text: 'not checked yet', colour: C.faint }
  if (entry.status === 'found') return { text: 'found on X', colour: C.dim }
  if (entry.status === 'not_found') return { text: 'not found on X', colour: C.bad }
  return { text: 'not checked yet', colour: C.faint }
}

function sourcesPage() {
  const d = prefs.draft
  const c = prefs.reply.choices
  const x = d.sources.x
  const checks = c.x_checks || (c.x_checks = {})
  const posts = c.x_posts || {}
  const draftAccount = { value: '' }
  const local = h('div', { 'aria-live': 'polite' })
  const add = async () => {
    const name = draftAccount.value.trim().replace(/^@/, '')
    local.replaceChildren()
    if (!HANDLE.test(name)) {
      local.append(fieldNote(['An X account is 1 to 15 letters, digits or underscores, like @MiaAI_lab.']))
      return
    }
    if (x.accounts.some(a => a.toLowerCase() === name.toLowerCase())) {
      local.append(fieldNote(['@' + name + ' is already listed.']))
      return
    }
    if (inflight.add) return // a check is already under way (the flag outlives repaints)
    inflight.add = true
    local.append(h('div', { role: 'status', text: 'Checking @' + name + ' on X…',
                            style: { marginTop: '6px', fontSize: '13px', color: C.dim } }))
    let result
    try {
      result = await host.rest('/x/check', { method: 'POST', body: { account: name } })
    } catch {
      result = { handle: name, status: 'unchecked',
                 message: 'Model Radar could not reach its backend to check @' + name + ', so it is kept as not ' +
                          'checked yet; the daily run checks it again.' }
    } finally {
      inflight.add = false
    }
    local.replaceChildren()
    if (!result || result.status === 'not_found' || result.status === 'invalid') {
      if (result && result.handle) checks[result.handle.toLowerCase()] = result
      local.append(fieldNote([(result && result.message) || 'X could not check that account.']))
      return
    }
    checks[result.handle.toLowerCase()] = result
    x.accounts.push(result.handle)
    prefs.message = (result.status === 'found' ? '@' + result.handle + ' found on X.' : result.message) +
                    ' Press Save to keep it.'
    prefs.tone = 'info'
    paintAll()
  }
  const input = textInput('', v => { draftAccount.value = v }, '@account', 'X account to add', '220px')
  input.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); add() } })
  const rows = x.accounts.map((name, i) => {
    const handle = String(name).replace(/^@/, '')
    const tag = accountLabel(checks[handle.toLowerCase()])
    return h('li', { style: { display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap', padding: '6px 0',
                              borderTop: i ? '1px solid ' + C.line : '0' } },
      h('span', { text: '@' + handle, style: { fontSize: '13px', color: C.text } }),
      h('span', { text: tag.text, style: { flex: 1, fontSize: '12.5px', color: tag.colour } }),
      fieldNote(problemsAt('sources.x.accounts[' + i + ']')),
      button('Remove', () => { x.accounts.splice(i, 1); paintAll() }))
  })
  const scoutAge = posts.source_age_hours == null ? '' : ' (its last run: ' + ago(posts.source_age_hours) + ')'
  const postsStatus = !posts.source_found
    ? 'The X scout\'s posts were not found: ' + posts.message + '.'
    : (x.enabled ? 'The radar copies the posts your X scout reads, about every 4 hours' + scoutAge + '. '
      : 'When X is on, the radar copies the posts your X scout reads, about every 4 hours' + scoutAge + '. ') +
      posts.posts + ' posts saved so far.'
  return h('div', {},
    intro('Where Model Radar looks for new models. Hugging Face, GitHub and the recipe sites are always read; ' +
          'these can be switched.'),
    toggleRow('X (Twitter)', 'Reads the posts your own X scout already reads: no extra activity on your account and no ' +
              'paid X access. Accounts are checked with X\'s public lookup, which needs no login.', x.enabled,
    v => { x.enabled = v; paintAll() }, false, 'sources.x.enabled'),
    h('div', { role: 'status', 'data-mr-x-posts': '', text: postsStatus,
               style: { margin: '-4px 0 12px', padding: '0 4px', fontSize: '12.5px', lineHeight: 1.5, color: C.dim } }),
    card(
      h('div', { text: 'X accounts to track', style: { fontSize: '14px', fontWeight: 600, color: C.text } }),
      h('div', { text: 'Posts from these accounts count as trusted. Each account is checked on X when you add it, and ' +
                       'an account X doesn\'t know is refused.', style: { margin: '4px 0 10px', fontSize: '12.5px',
                                                                         lineHeight: 1.5, color: C.dim } }),
      h('ul', { 'aria-label': 'X accounts', style: { listStyle: 'none', margin: 0, padding: 0 } }, rows),
      h('div', { style: { display: 'flex', gap: '8px', alignItems: 'center', marginTop: '10px', flexWrap: 'wrap' } },
        input, button('Add', add)),
      local),
    toggleRow('Community lookup', c.discord_available
      ? (c.discord_label || 'Community lookup') + ': models people share there. Only model links and counts are read, ' +
        'never names or messages.'
      : 'No community lookup is set up on this machine.', d.sources.discord.enabled,
    v => { d.sources.discord.enabled = v; paintAll() }, !c.discord_available, 'sources.discord'))
}

function machineValue(id, path, fallback) {
  let node = (prefs.draft.machines || {})[id]
  for (const part of path) node = node && node[part]
  return node === undefined ? fallback : node
}

function setMachine(id, path, value) {
  const machines = prefs.draft.machines
  machines[id] = machines[id] || {}
  let node = machines[id]
  for (const part of path.slice(0, -1)) node = node[part] = node[part] || {}
  if (value === '' && path[0] === 'live') delete node[path[path.length - 1]]
  else node[path[path.length - 1]] = value
}

function hardwareEditors(c) {
  const draft = prefs.draft.boxes
  const factory = c.hardware_defaults || {}
  const hardware = { ...factory, ...draft }
  const kinds = Object.fromEntries((c.hardware_kinds || []).map(k => [k, k]))
  const note = h('div')
  let newId = ''
  const addSize = () => {
    if (!MACHINE_ID.test(newId) || Object.hasOwn(hardware, newId) || ['constructor', 'prototype'].includes(newId)) {
      note.replaceChildren(fieldNote(['Use a new hardware size ID with lower-case letters, digits and dashes.']))
      return
    }
    draft[newId] = { label: newId, usable_gb: 16, weights_gb: 12, kind: 'other' }
    paintAll()
    for (const node of mounts.keys()) {
      const field = node.querySelector('[data-hardware-size="' + newId + '"] input')
      if (field) field.focus()
    }
  }
  return h('div', {},
    h('h3', { text: 'Hardware sizes', style: { marginTop: 0 } }),
    intro('Set available memory and leave room for the system. Save to keep changes. To remove a custom size in use, ' +
          'choose another size for that machine first.'),
    Object.entries(hardware).map(([id, b]) => {
      const where = 'boxes.' + id
      const set = (key, value) => { (draft[id] ||= { ...b })[key] = value }
      const number = (key, label) => labelled(label, textInput(b[key], v => {
        const amount = v.trim() ? Number(v) : null
        set(key, Number.isFinite(amount) ? amount : null)
      }, '', label), problemsAt(where + '.' + key))
      const group = card(
        h('div', { style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px', flexWrap: 'wrap' } },
          h('strong', { text: id, style: { overflowWrap: 'anywhere' } }),
          Object.hasOwn(draft, id) ? button(Object.hasOwn(factory, id) ? 'Reset size' : 'Remove size', () => {
            delete draft[id]
            paintAll()
          }) : null),
        h('div', { style: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 170px), 1fr))', gap: '0 14px' } },
          labelled('Hardware label', textInput(b.label, v => set('label', v), '', 'Hardware label'), problemsAt(where + '.label')),
          number('usable_gb', 'Usable memory (GB)'), number('weights_gb', 'Room for model files (GB)'),
          labelled('Hardware kind', selectBox(kinds, b.kind || (Object.hasOwn(factory, id) ? 'nvidia' : 'other'),
            v => { set('kind', v); syncFooters() }, 'Hardware kind'), problemsAt(where + '.kind'))),
        fieldNote(prefs.problems.filter(p => p.where === where || p.where === where + '.match').map(p => p.message)))
      group.setAttribute('data-hardware-size', id)
      return group
    }),
    card(labelled('New hardware size ID', textInput('', v => { newId = v.trim() }, 'studio-16', 'New hardware size ID')),
      h('div', { style: { marginTop: '12px' } }, button('Add hardware size', addSize)), note))
}

function machinesPage() {
  const c = prefs.reply.choices
  const draftBoxes = { ...c.hardware_defaults, ...prefs.draft.boxes }
  const boxChoices = Object.fromEntries(Object.entries(draftBoxes).map(([id, b]) => [id, b.label || id]))
  const cards = c.machines.map(m => {
    const removed = machineValue(m.id, ['removed'], m.removed) === true
    const where = 'machines.' + m.id
    const body = removed
      ? h('div', { text: 'Removed: the radar ignores this machine.', style: { fontSize: '12.5px', color: C.faint } })
      : h('div', { style: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0 14px' } },
          labelled('Name', textInput(machineValue(m.id, ['label'], m.label), v => setMachine(m.id, ['label'], v),
                                     '', 'Name of ' + m.id), problemsAt(where + '.label')),
          labelled('Model it runs now', textInput(machineValue(m.id, ['incumbent'], m.incumbent),
                                                  v => setMachine(m.id, ['incumbent'], v), '', 'Model on ' + m.id),
                   problemsAt(where + '.incumbent')),
          labelled('Hardware size', selectBox(boxChoices, machineValue(m.id, ['box'], m.box),
            v => { setMachine(m.id, ['box'], v); syncFooters() }, 'Hardware size for ' + m.id), problemsAt(where + '.box')),
          labelled('Model server (ends in /v1/models)', textInput(machineValue(m.id, ['live', 'url'], m.server),
            v => setMachine(m.id, ['live', 'url'], v.trim()), 'http://host:8000/v1/models', 'Server of ' + m.id),
          problemsAt(where + '.live.url')),
          labelled('Key name (environment variable, not the key)', textInput(machineValue(m.id, ['live', 'key_env'],
            m.key_env), v => setMachine(m.id, ['live', 'key_env'], v.trim()), 'none', 'Key name for ' + m.id),
          problemsAt(where + '.live.key_env')))
    return card(
      h('div', { style: { display: 'flex', alignItems: 'baseline', gap: '10px' } },
        h('strong', { text: m.label, style: { fontSize: '14px', color: C.text } }),
        h('span', { text: m.id + ' · ' + (m.modality || '') + (m.added ? ' · added by you' : '') +
                          (m.example ? ' · shipped example' : ''),
                    style: { flex: 1, fontSize: '12px', color: C.faint } }),
        button(removed ? 'Restore' : 'Remove', () => { setMachine(m.id, ['removed'], !removed); paintAll() })),
      body, fieldNote(problemsAt(where).filter(msg => !/server|key|name|model/i.test(msg))))
  })
  const fresh = { id: '', label: '', box: Object.keys(boxChoices)[0] || '', modality: 'llm', purposes: 'overall:1',
                  incumbent: '', url: '', key: '' }
  const note = h('div')
  const addMachine = () => {
    note.replaceChildren()
    if (!MACHINE_ID.test(fresh.id)) {
      note.append(fieldNote(['A machine name uses lower-case letters, digits and dashes, like studio-1.']))
      return
    }
    if (c.machines.some(m => m.id === fresh.id) || prefs.draft.machines[fresh.id]) {
      note.append(fieldNote(['There is already a machine called ' + fresh.id + '.']))
      return
    }
    const purposes = {}
    for (const item of fresh.purposes.split(',')) {
      const [name, weight] = item.split(':').map(s => s.trim())
      if (name) purposes[name] = Number(weight)
    }
    const machine = { label: fresh.label || fresh.id, box: fresh.box, modality: fresh.modality, purposes,
                      incumbent: fresh.incumbent }
    if (fresh.url) machine.live = Object.assign({ url: fresh.url.trim() }, fresh.key ? { key_env: fresh.key.trim() } : {})
    prefs.draft.machines[fresh.id] = machine
    prefs.message = 'Added ' + fresh.id + ': press Save to keep it.'
    prefs.tone = 'info'
    paintAll()
  }
  const pending = Object.keys(prefs.draft.machines).filter(id => !c.machines.some(m => m.id === id) &&
                                                                 !prefs.draft.machines[id].removed)
  return h('div', {},
    intro('The machines Model Radar judges models against, and the model server it checks on each (read ' +
          'only: it asks which models are being served). Keys stay in Hermes; give only the name of the ' +
          'environment variable that holds one.'),
    c.example_setup ? intro(c.example_setup.message) : null,
    hardwareEditors(c),
    cards,
    pending.length ? card(h('div', { text: 'Added, not saved yet: ' + pending.join(', '),
                                     style: { fontSize: '13px', color: C.text } }),
                          pending.map(id => fieldNote(problemsAt('machines.' + id)))) : null,
    card(
      h('div', { text: 'Add a machine', style: { fontSize: '14px', fontWeight: 600, color: C.text } }),
      h('div', { style: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '0 14px' } },
        labelled('Short name (letters, digits, dashes)', textInput('', v => { fresh.id = v.trim() }, 'studio-1', 'New machine short name')),
        labelled('Display name', textInput('', v => { fresh.label = v }, 'Mac Studio', 'New machine display name')),
        labelled('Hardware class', selectBox(boxChoices, fresh.box, v => { fresh.box = v }, 'New machine hardware class')),
        labelled('Type', selectBox(Object.fromEntries(c.modalities.map(m => [m, m])), fresh.modality,
                                v => { fresh.modality = v }, 'New machine type')),
        labelled('Purposes and weights', textInput(fresh.purposes, v => { fresh.purposes = v }, 'coding:0.6, overall:0.4',
                                                   'New machine purposes')),
        labelled('Model it runs now', textInput('', v => { fresh.incumbent = v }, '', 'New machine model')),
        labelled('Model server (optional)', textInput('', v => { fresh.url = v }, 'http://host:8000/v1/models', 'New machine server')),
        labelled('Key name (optional)', textInput('', v => { fresh.key = v }, 'MY_SERVER_KEY', 'New machine key name'))),
      h('div', { style: { marginTop: '12px' } }, button('Add machine', addMachine)), note))
}

async function setPhone(on) {
  let out
  try {
    out = await host.rest('/routine', { method: 'POST', body: { phone: on } })
  } catch {
    out = { ok: false, message: 'Model Radar cannot reach its backend' }
  }
  prefs.message = out && out.ok
    ? (out.changed ? (on ? 'The daily summary now alerts your phone.' : 'The daily summary no longer alerts your phone.')
      : 'Nothing changed.')
    : 'Not changed: ' + ((out && out.message) || 'Hermes did not change the daily job') + '.'
  prefs.tone = out && out.ok ? 'ok' : 'bad'
  if (out && out.job && prefs.reply) prefs.reply.choices.job = out.job
  paintAll()
}

function dailyPage() {
  const d = prefs.draft
  const job = prefs.reply.choices.job || { found: false, message: '' }
  const where = !job.found ? 'Not scheduled yet: ' + job.message + '.'
    : 'Scheduled ' + (job.time ? 'every day at ' + job.time : 'as ' + job.expr) + ' (' + job.timezone + ' time)' +
      (job.enabled ? '' : ', but the job is paused') + '. ' +
      (job.phone ? 'Its summary alerts your phone.' : 'Its summary stays on this machine.')
  return h('div', {},
    intro('Model Radar runs once a day at this time: it reads its sources, judges what is new and ' +
          'refreshes the page. Reporting only: nothing is posted anywhere.'),
    card(labelled('Time (24-hour)', h('input', { type: 'time', value: d.daily_time, 'aria-label': 'Daily run time',
      onInput: e => { d.daily_time = e.target.value; syncFooters() },
      style: { padding: '7px 10px', fontSize: '14px', color: C.text, background: C.control,
               border: '1px solid ' + C.line, borderRadius: '7px' } }), problemsAt('daily_time')),
    h('div', { role: 'status', text: where, style: { marginTop: '8px', fontSize: '12.5px', lineHeight: 1.5, color: C.dim } })),
    toggleRow('Alert my phone', 'Sends each daily summary to the Hermes Mobile app as an alert (Automations & ' +
              'Deliveries). Uses the daily job\'s own delivery; nothing else changes.', !!job.phone,
    v => setPhone(v), !job.found))
}

// ---- Testing: its own switch (asks before stopping a running test), its set-up, results and downloads ----

const testingState = { status: null, loading: null, dialog: null, message: '', tone: 'info' }
// Requests under way, kept outside the pages (a repaint rebuilds them): a second press while one is pending is ignored.
const inflight = { add: false, testing: false, keep: {} }

async function loadTesting() {
  if (!host || testingState.loading) return
  testingState.loading = (async () => {
    try { testingState.status = await host.rest('/testing') } catch { testingState.status = null }
    testingState.loading = null
    paintAll()
  })()
}

async function flipTesting(on, choice) {
  if (inflight.testing) return
  inflight.testing = true
  let out
  try {
    out = await host.rest('/testing', { method: 'POST', body: choice ? { on, choice } : { on } })
  } catch {
    out = { ok: false, problems: [{ where: '', message: 'Model Radar cannot reach its backend.' }] }
  } finally {
    inflight.testing = false
  }
  testingState.dialog = null
  if (out && out.needs_choice) {
    testingState.dialog = out
  } else if (out && out.ok) {
    testingState.message = out.unchanged ? 'Nothing changed: testing stays on.'
      : out.enabled ? 'Testing is on. Tests run only while the test machine is idle, when a testing run is started.'
        : out.stop === 'now' ? 'Testing is off. The running test stops at once.'
          : out.stop === 'after-current' ? 'Testing is off. The running test finishes first.' : 'Testing is off.'
    testingState.tone = 'ok'
    loadPrefs() // the switch changed the saved settings (the switch is disabled while there are unsaved edits)
  } else {
    const askedOff = out && out.wants_off // turn off with an unreadable settings file: it says what is wrong
    testingState.message = askedOff ? 'Testing stayed on (nothing was changed): '
      + ((out.problems || []).map(p => p.message).join(' ') || 'the settings file needs fixing first.')
      : ((out && out.problems) || []).map(p => p.message).join(' ') || 'Testing did not change.'
    testingState.tone = 'bad'
  }
  await loadTesting()
}

async function keepDownload(key) {
  if (inflight.keep[key]) return
  inflight.keep[key] = true
  try {
    const out = await host.rest('/testing/keep', { method: 'POST', body: { key } })
    testingState.message = out && out.ok ? 'Kept: ' + key.replace(/^hf:/, '') + ' is never deleted automatically.'
      : 'That download could not be kept: it is no longer there.'
    testingState.tone = out && out.ok ? 'ok' : 'bad'
  } catch {
    testingState.message = 'Model Radar cannot reach its backend, so the download was not kept.'
    testingState.tone = 'bad'
  } finally {
    delete inflight.keep[key]
  }
  await loadTesting()
}

function stopDialog(d) {
  const running = d.running || {}
  const close = () => flipTesting(false, 'cancel')
  const buttons = d.choices.map((c, i) => h('button', {
    type: 'button', 'data-choice': c.id, onClick: () => flipTesting(false, c.id),
    style: { display: 'block', width: '100%', textAlign: 'left', marginTop: i ? '8px' : '14px', padding: '10px 12px',
             borderRadius: '10px', cursor: 'pointer', border: '1px solid ' + C.line, background: C.card, color: C.text }
  }, h('span', { text: c.label, style: { display: 'block', fontSize: '14px', fontWeight: 600 } }),
  h('span', { text: c.detail, style: { display: 'block', marginTop: '2px', fontSize: '12.5px', color: C.dim } })))
  const box = h('div', { role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'mr-stop-title', tabIndex: -1,
                         onKeydown: e => { if (e.key === 'Escape') { e.preventDefault(); close() } },
                         style: { width: 'min(460px, calc(100vw - 32px))', padding: '20px', borderRadius: '14px',
                                  background: 'var(--ui-bg-elevated, Canvas)', color: C.text,
                                  border: '1px solid ' + C.line, boxShadow: '0 20px 60px rgba(0,0,0,.35)' } },
    h('h3', { id: 'mr-stop-title', text: 'A test is running', style: { margin: 0, fontSize: '17px' } }),
    h('p', { text: (running.key || 'A model') + ' is being tested (' + (running.phase || 'running') + '). What should ' +
                   'happen to it?', style: { margin: '6px 0 0', fontSize: '13px', lineHeight: 1.5, color: C.dim } }),
    buttons)
  const overlay = h('div', { style: { position: 'fixed', inset: 0, zIndex: 50, display: 'flex', alignItems: 'center',
                                       justifyContent: 'center', background: 'rgba(0,0,0,.45)' },
                             onClick: e => { if (e.target === overlay) close() } }, box)
  setTimeout(() => { const first = box.querySelector('button'); if (first) first.focus() }, 0)
  return overlay
}

function testingPage() {
  const t = prefs.draft.testing
  const c = prefs.reply.choices
  const saved = prefs.reply.settings.testing
  const raw = testingState.status
  if (!raw && !testingState.loading) loadTesting()
  const s = raw && raw.ok !== false ? raw : null // ok: false is a settings problem, said in the status line
  const problem = raw && raw.ok === false ? ((raw.problems || []).map(p => p.message).join(' ') ||
                                             'Testing status cannot be read.') : ''
  const machines = { '': 'None chosen' }
  for (const m of c.machines.filter(m => !m.removed)) machines[m.id] = m.label + ' (' + m.id + ')'
  const server = t.server || {}
  const setServer = (field, value) => {
    const next = Object.assign({}, t.server || {}, { [field]: value || undefined })
    if (!next.key_env) delete next.key_env
    t.server = next.url ? next : null
  }
  const on = saved.enabled
  const flip = button(on ? 'Turn testing off' : 'Turn testing on', () => flipTesting(!on), !on, dirty() || inflight.testing)
  flip.setAttribute('data-mr-testing-switch', on ? 'off' : 'on')
  const current = s && s.current
  const results = ((s && s.history) || []).slice(0, 6).map((r, i) => {
    const q = r.quality || {}
    const v = r.versus
    const speed = (r.speed || {}).tokens_per_second
    const parts = [r.kind === 'baseline' ? 'current model, measured' : r.outcome,
                   speed ? speed + ' tok/s' : '', q.total ? 'quality ' + q.passed + '/' + q.total : '',
                   v ? 'current model ' + v.passed + '/' + v.total : '', r.reason || ''].filter(Boolean)
    return h('li', { style: { padding: '6px 0', borderTop: i ? '1px solid ' + C.line : '0', fontSize: '13px' } },
      h('span', { text: r.key.replace(/^hf:/, '') + ' (' + (r.variant || '?') + ')', style: { color: C.text } }),
      h('span', { text: ' · ' + parts.join(' · '), style: { color: r.outcome === 'better' ? C.accent : C.dim } }))
  })
  const downloads = Object.entries((s && s.downloads) || {}).map(([key, d], i) => h('li', {
    style: { display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap', padding: '6px 0',
             borderTop: i ? '1px solid ' + C.line : '0' } },
  h('span', { text: key.replace(/^hf:/, '') + ' · ' + (d.bytes / 1e9).toFixed(1) + ' GB' +
                    (d.kept ? ' · kept' : d.outcome === 'better' || d.outcome === 'baseline' ? ' · kept (' +
                     (d.outcome === 'better' ? 'it won' : 'current model') + ')' : ''),
              style: { flex: 1, fontSize: '13px', color: C.text } }),
  d.kept ? null : button('Keep', () => keepDownload(key), false, !!inflight.keep[key])))
  return h('div', {},
    intro('When testing is on, Model Radar tries promising models itself: it downloads the file that fits the ' +
          'test machine, starts your test server for it, measures speed and a short quality check against the ' +
          'model the machine runs now, then stops it. Only while the machine is idle; the serving model is ' +
          'never touched.'),
    card(
      h('div', { style: { display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap' } },
        h('div', { style: { flex: 1, minWidth: '200px' } },
          h('div', { text: 'Testing is ' + (on ? 'on' : 'off'), style: { fontSize: '14px', fontWeight: 600, color: C.text } }),
          h('div', { text: problem ? problem
                                 : current ? 'Running: ' + current.key.replace(/^hf:/, '') + ' (' + current.phase +
                                    (current.note ? ': ' + current.note : '') + ')'
                                   : dirty() ? 'Save your changes first: the switch uses the saved settings.'
                                     : on ? 'On. A test starts when a testing run is started (hermes model-radar testing ' +
                                            'run); no scheduled job starts one yet.' : 'Off by default.',
                     style: { marginTop: '4px', fontSize: '12.5px', color: problem ? C.bad : C.dim } })),
        flip),
      testingState.message ? h('div', { role: 'status', text: testingState.message,
                                        style: { marginTop: '8px', fontSize: '13px', color: toneColour(testingState.tone) } }) : null),
    card(
      h('fieldset', { style: { border: 0, margin: 0, padding: 0 } },
        h('legend', { text: 'What a test does', style: { fontSize: '14px', fontWeight: 600, color: C.text, padding: 0 } }),
        c.scopes.map(scope => h('label', { style: { display: 'flex', gap: '10px', alignItems: 'flex-start', marginTop: '10px',
                                                     cursor: 'pointer' } },
          h('input', { type: 'radio', name: 'mr-scope', value: scope, checked: t.scope === scope,
                       onChange: () => { t.scope = scope; paintAll() }, style: { accentColor: C.accent, marginTop: '3px' } }),
          h('span', { text: SCOPE_TEXT[scope] || scope, style: { fontSize: '13px', lineHeight: 1.5, color: C.text } }))),
        fieldNote(problemsAt('testing.scope'))),
      labelled('Test machine', selectBox(machines, t.machine || '', v => { t.machine = v || null; syncFooters() },
                                         'Test machine'), problemsAt('testing.machine')),
      labelled('Delete downloads you have not kept after (days)', h('input', { type: 'number', min: 1, max: 30,
        value: String(t.keep_days), 'aria-label': 'Days before unkept downloads are deleted',
        onInput: e => { t.keep_days = Number(e.target.value); syncFooters() },
        style: { width: '90px', padding: '7px 10px', fontSize: '13px', color: C.text, background: C.control,
                 border: '1px solid ' + C.line, borderRadius: '7px' } }), problemsAt('testing.keep_days'))),
    card(
      h('div', { text: 'Test server', style: { fontSize: '14px', fontWeight: 600, color: C.text } }),
      h('div', { text: 'The launch command starts a server for one model; {model} is the downloaded file and {port} ' +
                       'the port from the address below. It runs without a shell and decides where the test runs ' +
                       '(which GPU, or none), so keep it off hardware a serving model needs.',
                 style: { margin: '4px 0 0', fontSize: '12.5px', lineHeight: 1.5, color: C.dim } }),
      labelled('Launch command', textInput(t.launch || '', v => { t.launch = v.trim() || null },
               'llama-server -m {model} --port {port} -ngl 99', 'Test launch command'), problemsAt('testing.launch')),
      h('div', { style: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0 14px' } },
        labelled('Address (ends in /v1/models)', textInput(server.url || '', v => setServer('url', v.trim()),
                 'http://127.0.0.1:18890/v1/models', 'Test server address'), problemsAt('testing.server.url')),
        labelled('Key name (optional)', textInput(server.key_env || '', v => setServer('key_env', v.trim()), 'none',
                 'Test server key name'), problemsAt('testing.server.key_env')),
        labelled('Downloads folder', textInput(t.downloads || '', v => { t.downloads = v.trim() || null },
                 '/srv/model-radar-tests', 'Test downloads folder'), problemsAt('testing.downloads')),
        labelled('Current model\'s GGUF repo (to compare like for like)', textInput(t.baseline_repo || '',
                 v => { t.baseline_repo = v.trim() || null }, 'org/Model-GGUF', 'Current model repo'),
                 problemsAt('testing.baseline_repo')))),
    results.length ? card(h('div', { text: 'Recent results', style: { fontSize: '14px', fontWeight: 600, color: C.text } }),
                          h('ul', { style: { listStyle: 'none', margin: '6px 0 0', padding: 0 } }, results)) : null,
    downloads.length ? card(h('div', { text: 'Downloads', style: { fontSize: '14px', fontWeight: 600, color: C.text } }),
                            h('ul', { style: { listStyle: 'none', margin: '6px 0 0', padding: 0 } }, downloads)) : null)
}

// The stop dialog mounts inside the plugin's own settings section (never the host document, which is outside the
// SDK surface); its fixed backdrop still covers the whole window and blocks the page until a choice is made
// (Escape = close without applying). A repaint replaces the section's children, so it is put back after each one.
let dialogNode = null

function dialogHost() {
  let first = null
  for (const [node, section] of mounts) {
    if (!node.isConnected) continue
    if (section === 'testing') return node
    first = first || node
  }
  return first
}

function syncDialog() {
  if (testingState.dialog) {
    if (!dialogNode) dialogNode = stopDialog(testingState.dialog)
    const at = dialogHost()
    if (at && dialogNode.parentNode !== at) at.append(dialogNode)
  } else if (dialogNode) {
    dialogNode.remove()
    dialogNode = null
  }
}

const PAGES = { sources: sourcesPage, machines: machinesPage, daily: dailyPage, testing: testingPage }

function paint(node, section) {
  const wrap = h('div', { style: { maxWidth: '760px', padding: '4px 2px 0', color: C.text,
                                    font: '14px/1.5 system-ui, sans-serif' } })
  if (!prefs.draft) {
    wrap.append(h('p', { text: prefs.message || 'Loading Model Radar settings…', style: { color: C.dim } }))
    if (prefs.tone === 'bad') wrap.append(button('Try again', () => { prefs.message = ''; loadPrefs() }))
  } else {
    wrap.append(PAGES[section](), fitTheme(footer(), node))
  }
  node.replaceChildren(wrap)
  const ink = inkOnAccent(node) // every accent button on the page, not only Save
  for (const b of node.querySelectorAll('[data-mr-primary]')) b.style.color = ink
}

function SettingsHost(props) {
  return el('div', { ref: node => mountSection(node, props.section), 'data-model-radar-settings': props.section })
}

export default {
  id: 'model-radar',
  name: 'Model Radar',
  description: 'New local AI models judged against your own machines: what is worth testing, and why.',
  register(ctx) {
    host = ctx
    ctx.addEventListener(window, 'message', onMessage)
    ctx.setInterval(refresh, REFRESH_MS)
    ctx.onDispose(() => { host = null; frame = null })
    ctx.registerMany([
      { id: 'radar-page', area: ROUTES_AREA, data: { path: PATH }, render: () => el(RadarPage, {}) },
      { id: 'radar-nav', area: SIDEBAR_NAV_AREA, data: { path: PATH, label: 'Model Radar', codicon: 'radio-tower' } }
    ])
    if (typeof ctx.registerSettingsPage === 'function') {
      ctx.registerSettingsPage({
        id: 'settings', title: 'Model Radar', icon: 'radio-tower', order: 0,
        render: () => el(SettingsHost, { section: 'sources' }),
        children: [
          { id: 'machines', title: 'Machines', render: () => el(SettingsHost, { section: 'machines' }) },
          { id: 'daily', title: 'Daily run', render: () => el(SettingsHost, { section: 'daily' }) },
          { id: 'testing', title: 'Testing', render: () => el(SettingsHost, { section: 'testing' }) }
        ]
      })
    }
    ctx.onDispose(() => {
      mounts.clear()
      testingState.dialog = null
      syncDialog()
    })
    refresh()
  }
}
