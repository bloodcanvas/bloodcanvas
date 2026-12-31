// Included in the built module by build.sh. No imports or network requests.
const canvasImports = new Map([
  ['bc-import/image', 8 * 1024 * 1024],
  ['bc-import/board', 8 * 1024 * 1024],
  ['bc-import/project', 16 * 1024 * 1024],
  ['bc-import/reviews', 1024 * 1024],
  ['bc-now', 0],
])
// The pointer over the canvas, told by the app as the name of an asset: app/pointer_shape.blood.
const POINTERS = { '': '', ew: 'ew-resize', ns: 'ns-resize', nwse: 'nwse-resize', nesw: 'nesw-resize', cross: 'crosshair', text: 'text', hand: 'grab', grab: 'grabbing', copy: 'copy' }
let canvasPointer = ''
for (const name in POINTERS) canvasImports.set(`bc-pointer/${name}`, 0)

function canvasPickFile(image) {
  return new Promise((resolve, reject) => {
    const input = document.createElement('input')
    input.type = 'file'
    input.accept = image ? 'image/png,image/jpeg,image/webp' : '.json,application/json,text/plain'
    const prompt = document.createElement('dialog')
    const cancel = document.createElement('button')
    cancel.textContent = '取消'
    cancel.onclick = () => finish(null)
    prompt.oncancel = () => finish(null)
    prompt.append(input, cancel)
    document.body.append(prompt)
    function finish(file) {
      prompt.remove()
      resolve(file)
    }
    input.onchange = () => finish(input.files[0])
    input.oncancel = () => finish(null)
    try {
      // WebKit can silently ignore showPicker() outside the original click.
      // Keep a visible picker if the WASM request was deferred until another frame.
      prompt.showModal()
      if (navigator.userActivation?.isActive !== false) input.click()
    } catch (error) {
      prompt.remove()
      reject(error)
    }
  })
}

async function canvasImport(name) {
  // The time for the log of changes: milliseconds since 1970, then the minutes east of Greenwich.
  if (name === 'bc-now') return utf8.encode(`${Date.now()} ${-new Date().getTimezoneOffset()}`)
  if (name.startsWith('bc-pointer/')) { canvasPointer = POINTERS[name.slice(11)]; return new Uint8Array(0) }
  const image = name === 'bc-import/image'
  const file = await canvasPickFile(image)
  if (!file) return null
  if (image) {
    const {json} = await rasterPayload(file, 8192)
    return utf8.encode(json)
  }
  if (file.size > canvasImports.get(name)) throw Error('文件超过该类型的大小上限')
  // Refuse malformed UTF-8 rather than quietly replacing the user's text.
  const source = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer())
  return utf8.encode(source)
}

function canvasDownload(source) {
  const url = URL.createObjectURL(new Blob([source], {type:'application/octet-stream'}))
  const link = document.createElement('a')
  // The page says in its first tag what its file should be called: the project's name, made safe by the app.
  link.download = source.match(/^<!doctype html>\n<html [^>]*data-file="([^"]+)"/)?.[1] ?? 'blood-canvas.html'
  link.href = url
  document.body.append(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 30000)
}

// ---- keys, gestures and field styles ----
// Blood's page host sends letters only when nothing is focused, drops every key with ⌘ and says
// nothing about modifiers, trackpads or the right button. The app inside understands them all, so
// they are sent here in the form of its native hosts (ui_host_abi.h).

const EVENT = { move: 3, down: 4, up: 5, scroll: 6, key: 7, text: 8, mods: 14, access: 17, keyUp: 18 }
const MOD = { cmd: 1, shift: 2, opt: 4, ctrl: 8, repeat: 16 }
const PRECISE = 1 << 22, RIGHT_BUTTON = 1 << 16, FIELD = 8, FOCUS = 2, DISABLED = 8
const KEY_CODES = {
  ArrowUp: 0xF700, ArrowDown: 0xF701, ArrowLeft: 0xF702, ArrowRight: 0xF703,
  Delete: 0xF728, Backspace: 127, Escape: 27, Enter: 13, ' ': 32,
}
// The ⌘ keys the canvas takes. Those a browser needs, such as ⌘R, ⌘D, ⌘G and ⌘L, stay with it.
const COMMANDS = new Set(['z', 'shift+z', 'a', 'c', 'x', 'v', 'k', '\\', 'enter', 'alt+enter'])
// Controls that are only there while something is selected.
const SELECTED = new Set(['不再指定', '发送给助手'])
const FIELD_COMMANDS = new Set(['k', '\\', 'enter'])

function canvasControls(app) {
  const mac = /Mac|iPhone|iPad/.test(navigator.platform)
  const surface = document.getElementById('surface')
  if (!surface) return app
  const step = app.step, close = app.close
  const off = new AbortController()
  const styles = canvasFieldStyles()
  let frame = null, held = 0, byPointer = true

  const bits = e => (e.shiftKey ? MOD.shift : 0) | (e.altKey ? MOD.opt : 0)
    | (mac ? (e.metaKey ? MOD.cmd : 0) | (e.ctrlKey ? MOD.ctrl : 0) : (e.ctrlKey ? MOD.cmd : 0))
  const send = (...event) => { app.send?.(...event) }
  const take = e => { e.preventDefault(); e.stopImmediatePropagation() }

  app.step = (now, kind = 0, mods = 0, a = 0, b = 0) => {
    if (!mods && kind >= EVENT.move && kind <= EVENT.up) mods = held
    const last = frame
    frame = step(now, kind, mods, a, b)
    if (!frame.quit) { styles(last, frame); shape() }
    return frame
  }

  // Blood does not tell the page which pointer it wants: a hand over what can be pressed, arrows over
  // the edge that can be dragged, and the usual one over the canvas, over fields and over what is off.
  let at = null, drawn = ''
  function shape() {
    let want = ''
    if (at) {
      const [x, y] = at
      const over = (frame.controls ?? []).filter(c => x >= c.rect[0] && x < c.rect[0] + c.rect[2] && y >= c.rect[1] && y < c.rect[1] + c.rect[3])
      const top = over.filter(c => c.overlay).at(-1) ?? over.at(-1)
      if (top?.role === FIELD) want = 'text'
      else if (top?.name && !(top.flags & DISABLED)) want = 'pointer'
      else if (top && !top.name && top.rect[2] < 8) want = 'ew-resize'
      else if (top && !top.name && top === canvas()) want = canvasPointer
    }
    if (want !== drawn) { drawn = want; surface.style.cursor = want }
  }

  // The canvas is the largest control without a name.
  function canvas() {
    let best = null, most = innerWidth * innerHeight / 5
    for (const c of frame?.controls ?? []) {
      const size = c.rect[2] * c.rect[3]
      if (!c.name && size >= most) { best = c; most = size }
    }
    return best
  }

  // Brings the app's own focus to the canvas, unless a list, a menu or a field has it.
  function reachCanvas() {
    const at = canvas()
    if (!at || frame.modal || frame.controls.some(c => c.overlay)) return !!at
    const now = frame.controls.find(c => c.id === frame.focus)
    if (now && !now.name) return true
    send(EVENT.access, FOCUS, Number(at.id & 0xffffffffn) | 0, Number(at.id >> 32n) | 0)
    return true
  }

  function onKey(e) {
    const mods = bits(e)
    if (['Shift', 'Alt', 'Meta', 'Control'].includes(e.key)) {
      if (held !== mods) { held = mods; send(EVENT.mods, mods) }
      return
    }
    held = mods
    if (e.defaultPrevented || e.isComposing || e.keyCode === 229) return
    const on = e.target
    if (on !== document.body && on !== document.documentElement && !surface.contains(on)) return
    const field = on instanceof HTMLInputElement
    const code = KEY_CODES[e.key] ?? 0
    const again = e.repeat ? MOD.repeat : 0
    const plain = !(mods & (MOD.cmd | MOD.ctrl | MOD.opt)) && !e.metaKey && !e.ctrlKey
    if (mods & MOD.cmd) {
      if (mods & MOD.ctrl) return
      const name = (e.shiftKey ? 'shift+' : '') + (e.altKey ? 'alt+' : '') + e.key.toLowerCase()
      if (!(field ? FIELD_COMMANDS : COMMANDS).has(name)) return
      take(e)
      send(EVENT.key, mods | again, code || e.key.toLowerCase().codePointAt(0))
      return
    }
    if (field) {
      // A field is one line, so up and down belong to the app: the line above, or a number's steps.
      const app_key = e.key === 'ArrowUp' || e.key === 'ArrowDown' || (e.key === 'Backspace' && !on.value)
      if (!plain || !app_key) return
      take(e)
      send(EVENT.key, mods | again, code)
      return
    }
    if (!plain && !(code && !(mods & MOD.ctrl))) return
    // Enter, and Space for people who walk with the keyboard, press the focused button.
    const named = on instanceof HTMLButtonElement && on.ariaLabel
    // On the canvas Tab goes to the layer beside the selected one and Enter into it. With nothing
    // selected, which Escape leads to, Tab walks through the buttons as on any page.
    if (!named && (e.key === 'Tab' || e.key === 'Enter') && !(mods & MOD.opt)) {
      if (!frame?.controls.some(c => SELECTED.has(c.name)) || !reachCanvas()) return
      take(e)
      send(EVENT.key, mods | again, e.key === 'Tab' ? 9 : 13)
      return
    }
    if (e.key === 'Enter' || (e.key === ' ' && named && !byPointer)) return
    if (!code && [...e.key].length !== 1) return
    if (!reachCanvas() && e.key !== 'Escape') return
    take(e)
    if (e.repeat && (e.key === ' ' || !code)) return
    if (code) send(EVENT.key, mods | again, code)
    else send(EVENT.text, mods, 0, e.key.codePointAt(0))
  }

  function onKeyUp(e) {
    held = bits(e)
    if (['Shift', 'Alt', 'Meta', 'Control'].includes(e.key)) send(EVENT.mods, held)
    else if (e.key === ' ' && !(e.target instanceof HTMLInputElement)) {
      const named = e.target instanceof HTMLButtonElement && e.target.ariaLabel
      if (named && !byPointer) return
      take(e)
      send(EVENT.keyUp, held, 32)
    }
  }

  const point = e => {
    const box = surface.getBoundingClientRect()
    return [Math.round(16 * (e.clientX - box.left)), Math.round(16 * (e.clientY - box.top))]
  }

  // Two fingers move the canvas. A pinch, which browsers report as Ctrl and a wheel, and ⌘ zoom it.
  function onWheel(e) {
    const zooms = e.ctrlKey || e.metaKey
    const unit = e.deltaMode === 1 ? 24 : e.deltaMode === 2 ? innerHeight : 1
    let dx = -e.deltaX * unit, dy = -e.deltaY * unit
    if (!Number.isFinite(dx) || !Number.isFinite(dy)) return
    take(e)
    // A pinch comes in small steps, one notch of a mouse wheel in a big one.
    if (zooms) { dx = 0; dy = Math.max(-60, Math.min(60, e.ctrlKey && Math.abs(dy) < 50 ? dy * 2.4 : dy)) }
    else if (e.shiftKey && !dx) { dx = dy; dy = 0 }
    if (!dx && !dy) return
    send(EVENT.move, 0, ...point(e))
    send(EVENT.scroll, PRECISE | (zooms ? MOD.cmd : 0), Math.round(dx * 16) || 0, Math.round(dy * 16) || 0)
  }

  // Safari has events of its own for a pinch.
  let scale = 1
  function onPinch(e) {
    take(e)
    if (e.type === 'gesturestart') scale = 1
    if (e.type !== 'gesturechange' || !(e.scale > 0)) return
    const dy = 240 * (e.scale / scale - 1)
    scale = e.scale
    send(EVENT.move, 0, ...point(e))
    send(EVENT.scroll, PRECISE | MOD.cmd, 0, Math.round(dy * 16))
  }

  function onMenu(e) {
    if (e.target instanceof HTMLInputElement) return
    take(e)
    const at = point(e)
    send(EVENT.move, 0, ...at)
    send(EVENT.down, RIGHT_BUTTON, ...at)
    send(EVENT.up, RIGHT_BUTTON, ...at)
  }

  const early = { capture: true, passive: false, signal: off.signal }
  addEventListener('keydown', e => { onKey(e); if (e.key === 'Tab') byPointer = false }, early)
  addEventListener('keyup', onKeyUp, early)
  addEventListener('blur', () => { held = 0 }, early)
  for (const name of ['pointerdown', 'pointermove', 'pointerup']) {
    surface.addEventListener(name, e => { held = bits(e); if (name === 'pointerdown') byPointer = true }, early)
  }
  surface.addEventListener('pointermove', e => { const r = surface.getBoundingClientRect(); at = [e.clientX - r.left, e.clientY - r.top]; if (frame) shape() }, early)
  surface.addEventListener('pointerleave', () => { at = null; if (frame) shape() }, early)
  surface.addEventListener('wheel', onWheel, early)
  surface.addEventListener('contextmenu', onMenu, early)
  for (const name of ['gesturestart', 'gesturechange', 'gestureend']) surface.addEventListener(name, onPinch, early)
  app.close = () => { off.abort(); close.call(app) }
  return app
}

// Blood does not tell the page how a field's words look. The same words are drawn on the canvas
// before a field takes their place, and while a menu lies over it, so they are remembered from there.
function canvasFieldStyles() {
  const known = new Map()
  const middle = (r, x, y) => x >= r[0] - 1 && x <= r[0] + r[2] + 1 && y >= r[1] - 1 && y <= r[1] + r[3] + 1
  const sheet = document.createElement('style')
  // Two ids, so it wins over the fixed look in index.html.
  sheet.textContent = `
    #surface :is(#access, #access-overlay) input { font: var(--words, 400 13px system-ui, sans-serif); color: var(--ink, #1a1a1a); caret-color: #0d99ff; padding: 0 var(--side, 1px); text-align: var(--lean, left) }
    #surface :is(#access, #access-overlay) input::placeholder { color: #8c8c8c; opacity: 1 }
    @media (forced-colors: none) { #surface :is(#access, #access-overlay) input:focus { outline: none } }`
  document.head.append(sheet)

  // A field that fades in is first seen transparent, and must not stay so.
  const solid = ink => ink.replace(/^rgba\((.*),[^,]*\)$/, 'rgb($1)')

  function look(c, frame) {
    for (const run of frame?.runs ?? []) {
      if (run.text !== c.value || !run.text || !middle(c.rect, run.x + run.w / 2, run.y + run.h / 2)) continue
      return { part: run.size / c.rect[3], weight: run.weight, ink: solid(run.ink), lean: ['left', 'center', 'right'][run.align] ?? 'left', side: Math.max(0, run.x - c.rect[0]) }
    }
    return null
  }

  // How the app draws a field that was never seen drawn: by its height, see `v.field` in app/.
  function usual(c) {
    const h = c.rect[3]
    if (h <= 20.5) return { px: 13, side: 1 }
    if (c.name === '未命名项目') return { px: 13, side: 6, weight: 600 }
    if (c.name === '想怎么改这里') return { px: 13, side: 4 }
    if (h <= 26.5) return { px: 11, side: c.rect[2] > 110 ? 7 : 1 }
    if (c.name === '搜索命令或图层') return { px: 13, side: 16 }
    if (c.name === '编辑文字') return { px: h / 1.2, side: 0, weight: 700 }
    return { px: 15, side: 12 }
  }

  return (last, frame) => {
    const fields = frame.controls.filter(c => c.role === FIELD)
    for (const id of known.keys()) if (!fields.some(c => c.id === id)) known.delete(id)
    if (!fields.length) return
    for (const c of fields) {
      const seen = look(c, frame) ?? (known.has(c.id) ? null : look(c, last))
      if (seen) known.set(c.id, seen)
      else if (!known.has(c.id)) known.set(c.id, null)
    }
    // The page host puts the fields in place right after this step.
    queueMicrotask(() => {
      for (const overlay of [false, true]) {
        const inputs = document.querySelectorAll(overlay ? '#access-overlay input' : '#access input')
        const mine = fields.filter(c => c.overlay === overlay)
        if (inputs.length !== mine.length) continue
        mine.forEach((c, i) => {
          const s = known.get(c.id), u = usual(c)
          const px = s ? s.part * c.rect[3] : u.px
          const set = (name, value) => { if (inputs[i].style.getPropertyValue(name) !== value) inputs[i].style.setProperty(name, value) }
          set('--words', `${s?.weight ?? u.weight ?? 400} ${Math.round(px * 100) / 100}px system-ui, sans-serif`)
          set('--ink', s && c.value ? s.ink : '#1a1a1a')
          set('--side', `${s && s.lean === 'left' ? s.side : s ? 0 : u.side}px`)
          set('--lean', s?.lean ?? 'left')
        })
      }
    })
  }
}
