// Injected into every preview document. It only reacts to an explicit "pick"
// message from the parent; without one it has no effect on the application.
;(() => {
  const hostSource = 'byu-preview-host'
  const source = 'byu-preview'
  let picking = false
  let hovered = null
  let box = null

  function setup() {
    if (box) return
    box = document.createElement('div')
    box.setAttribute('aria-hidden', 'true')
    box.style.cssText = 'position:fixed;left:0;top:0;width:0;height:0;pointer-events:none;z-index:2147483646;border:2px solid #6552e4;background:rgba(101,82,228,.14);border-radius:3px;display:none;box-sizing:border-box'
    document.documentElement.appendChild(box)
    const style = document.createElement('style')
    style.textContent = 'html.__byu-picking, html.__byu-picking *{cursor:crosshair !important}'
    document.documentElement.appendChild(style)
  }

  function hide() {
    hovered = null
    if (box) box.style.display = 'none'
  }

  function place(element) {
    if (!box || !element || !element.isConnected) return hide()
    const rect = element.getBoundingClientRect()
    box.style.display = 'block'
    box.style.left = rect.left + 'px'
    box.style.top = rect.top + 'px'
    box.style.width = Math.max(1, rect.width) + 'px'
    box.style.height = Math.max(1, rect.height) + 'px'
  }

  function escape(value) {
    if (window.CSS && typeof window.CSS.escape === 'function') return window.CSS.escape(value)
    return String(value).replace(/[^a-zA-Z0-9_-]/g, character => '\\' + character)
  }

  function selectorFor(element) {
    if (!(element instanceof Element)) return ''
    if (element === document.documentElement) return 'html'
    const parts = []
    let node = element
    while (node && node.nodeType === 1) {
      if (node === document.documentElement) {
        parts.unshift('html')
        break
      }
      if (node === document.body) {
        parts.unshift('body')
        break
      }
      let part = node.tagName.toLowerCase()
      if (node.id) {
        parts.unshift('#' + escape(node.id))
        break
      }
      const classes = []
      for (const name of node.classList) {
        if (classes.length >= 2) break
        if (name.indexOf('data-v-') === 0) continue
        classes.push('.' + escape(name))
      }
      part += classes.join('')
      const parent = node.parentElement
      if (parent) {
        let count = 0
        let index = 0
        for (const child of parent.children) {
          if (child.tagName === node.tagName) {
            count += 1
            if (child === node) index = count
          }
        }
        if (count > 1) part += ':nth-of-type(' + index + ')'
      }
      parts.unshift(part)
      if (parts.length >= 6) break
      node = parent
    }
    return parts.join(' > ')
  }

  function details(element) {
    const text = ((element.innerText || element.textContent || '') + '')
      .replace(/\s+/g, ' ').trim()
    const attrs = {}
    let count = 0
    for (const attr of element.attributes) {
      if (count >= 12) break
      attrs[attr.name] = String(attr.value).slice(0, 200)
      count += 1
    }
    const classes = []
    for (const name of element.classList) {
      if (name.indexOf('data-v-') !== 0) classes.push(name)
    }
    return {
      tag: element.tagName.toLowerCase(),
      id: element.id || '',
      classes: classes.join(' '),
      selector: selectorFor(element),
      text: text.slice(0, 300),
      html: element.outerHTML.slice(0, 1500),
      attrs,
    }
  }

  function finish(element) {
    picking = false
    document.documentElement.classList.remove('__byu-picking')
    hide()
    window.parent.postMessage(
      { source: source, type: 'picked', element: details(element) },
      '*',
    )
  }

  window.addEventListener('message', event => {
    if (event.source !== window.parent) return
    const data = event.data
    if (!data || data.source !== hostSource || data.type !== 'pick') return
    picking = !!data.active
    document.documentElement.classList.toggle('__byu-picking', picking)
    if (picking) setup()
    else hide()
  })

  window.addEventListener('mousemove', event => {
    if (!picking) return
    setup()
    const element = event.target
    if (!(element instanceof Element)) return hide()
    hovered = element
    place(element)
  }, true)

  window.addEventListener('scroll', () => {
    if (picking && hovered) place(hovered)
  }, true)

  window.addEventListener('click', event => {
    if (!picking) return
    const element = event.target
    if (!(element instanceof Element)) return
    event.preventDefault()
    event.stopPropagation()
    event.stopImmediatePropagation()
    finish(element)
  }, true)

  window.addEventListener('keydown', event => {
    if (!picking || event.key !== 'Escape') return
    picking = false
    document.documentElement.classList.remove('__byu-picking')
    hide()
    window.parent.postMessage({ source: source, type: 'pick_cancelled' }, '*')
  }, true)
})()
