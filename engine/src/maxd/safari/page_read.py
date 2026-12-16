"""The bounded read inside Safari's synchronous page script."""

PAGE_READ = r"""
  // Clip a same-origin frame's viewport to the part inside its parent.
  function viewport(doc) {
    const view = doc.defaultView;
    const frame = view.frameElement;
    const width = view.innerWidth, height = view.innerHeight;
    if (!frame) return { left: 0, top: 0, right: width, bottom: height };
    const outer = viewport(frame.ownerDocument);
    const box = frame.getBoundingClientRect();
    const x = box.left + frame.clientLeft, y = box.top + frame.clientTop;
    return {
      left: Math.max(0, outer.left - x), top: Math.max(0, outer.top - y),
      right: Math.min(width, outer.right - x), bottom: Math.min(height, outer.bottom - y)
    };
  }

  function intersects(box, area) {
    return Math.max(box.left, area.left) < Math.min(box.right, area.right) &&
      Math.max(box.top, area.top) < Math.min(box.bottom, area.bottom);
  }

  function read(limit, textChars) {
    const first = [], onScreen = new Set();
    let total = 0;
    for (const doc of documents()) {
      const area = viewport(doc);
      for (const element of elementsOf(doc, [])) {
        const role = roleOf(element);
        if (!(role === "heading" || interactive(element, role) || pointerOnly(element))) continue;
        const box = element.getBoundingClientRect();
        if (!visible(element, box)) continue;
        total += 1;
        if (first.length < limit) first.push(element);
        if (onScreen.size < limit && intersects(box, area)) onScreen.add(element);
      }
    }
    // Keep document order when everything fits. Otherwise fill spare slots
    // from the original prefix, without allocating refs for omitted rows.
    if (total > limit) {
      for (const element of first) {
        if (onScreen.size >= limit) break;
        onScreen.add(element);
      }
    }
    const selected = total > limit ? Array.from(onScreen) : first;
    const refs = new Map();
    const items = selected.map(element => describe(element, refs));
    const body = document.body ? document.body.innerText || "" : "";
    state.byRef = refs;
    return {
      url: String(location.href), title: clean(document.title, 300), ready: document.readyState,
      elements: items, more: total - items.length,
      text: body.slice(0, textChars), text_chars: body.length
    };
  }
"""
