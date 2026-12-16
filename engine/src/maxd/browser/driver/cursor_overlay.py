"""The script that draws Max's pointer overlay in a page (task 843).

Split out of ``cursor.py``: the markup, styles and drawing logic that run
inside the page's isolated world, plus the pure builder that serializes one
draw's state into that script. ``PageCursor`` in ``cursor.py`` owns when it
runs; nothing here touches CDP.
"""

import json

#: The overlay itself. ``state.host`` is the random element name of this
#: session. With ``install`` set the script only fills an empty world, so the
#: install script and a redraw after navigation cannot fight each other.
_OVERLAY = r"""((state) => {
  if (window !== window.top) return null;
  if (state.install && globalThis.__maxCursorRoot) return globalThis.__maxCursor;
  if (!document.documentElement) return null;
  const box = globalThis.__maxCursor || (globalThis.__maxCursor = {
    x: -1, y: -1, label: "", badge: false, visible: false, clicks: 0
  });
  let root = globalThis.__maxCursorRoot || null;
  if (!state.visible && !state.badge) {
    if (root && root.host.isConnected) root.host.remove();
    else {
      const stale = document.documentElement.querySelector(state.host);
      if (stale) stale.remove();
    }
    globalThis.__maxCursorRoot = null;
    box.visible = false;
    box.badge = false;
    return box;
  }
  if (!root || !root.host.isConnected) root = globalThis.__maxCursorRoot = build(state);
  root.wrap.style.transform = "translate(" + state.x + "px, " + state.y + "px)";
  root.label.textContent = state.label;
  root.label.style.opacity = state.label ? "1" : "0";
  root.arrow.style.display = state.visible ? "block" : "none";
  root.halo.style.display = state.visible ? "block" : "none";
  root.badge.style.display = state.badge ? "block" : "none";
  box.host = state.host;
  box.x = state.x;
  box.y = state.y;
  box.label = state.label;
  box.badge = state.badge;
  box.visible = state.visible;
  return box;

  function build(state) {
    const host = document.createElement(state.host);
    host.setAttribute("aria-hidden", "true");
    host.setAttribute("role", "presentation");
    host.style.cssText =
      "all:initial;position:fixed;left:0;top:0;width:0;height:0;margin:0;" +
      "padding:0;border:0;overflow:visible;pointer-events:none;" +
      "z-index:2147483647";
    const shadow = host.attachShadow({mode: "closed"});
    shadow.innerHTML =
      "<style>" +
      ".wrap{position:absolute;left:0;top:0;transform-origin:0 0;" +
      "transition:transform .14s cubic-bezier(.2,.7,.3,1);pointer-events:none}" +
      ".halo{position:absolute;left:-9px;top:-9px;width:34px;height:34px;" +
      "border-radius:50%;pointer-events:none;background:radial-gradient(" +
      "circle,rgba(47,111,222,.38),rgba(47,111,222,0) 70%);" +
      "animation:max-halo 2.4s ease-in-out infinite}" +
      ".arrow{position:absolute;left:0;top:0;pointer-events:none;" +
      "filter:drop-shadow(0 2px 5px rgba(30,79,184,.45));" +
      "animation:max-sway 2.6s ease-in-out infinite}" +
      ".label{position:absolute;left:22px;top:18px;padding:3px 8px;" +
      "border-radius:7px;background:rgba(9,24,48,.92);color:#fff;" +
      "font:600 12px/1.4 -apple-system,system-ui,sans-serif;white-space:nowrap;" +
      "pointer-events:none;opacity:0;transition:opacity .12s ease-out;" +
      "box-shadow:0 2px 8px rgba(9,24,48,.35)}" +
      ".ring{position:absolute;left:-14px;top:-14px;width:28px;height:28px;" +
      "border-radius:50%;border:2px solid rgba(47,111,222,.85);opacity:0;" +
      "pointer-events:none}" +
      ".ring.on{animation:max-ring .38s ease-out}" +
      ".badge{position:fixed;top:12px;right:12px;padding:5px 10px;" +
      "border-radius:999px;background:#F4F8FF;color:#1E4FB8;" +
      "font:600 12px/1.4 -apple-system,system-ui,sans-serif;white-space:nowrap;" +
      "pointer-events:none;display:none;box-shadow:0 2px 10px rgba(31,79,184,.22)," +
      "0 0 0 1px rgba(47,111,222,.12)}" +
      "@keyframes max-sway{0%,100%{transform:rotate(-2deg)}50%{transform:rotate(2deg)}}" +
      "@keyframes max-halo{0%,100%{opacity:.55;transform:scale(.92)}" +
      "50%{opacity:1;transform:scale(1.1)}}" +
      "@keyframes max-ring{0%{opacity:.9;transform:scale(.35)}" +
      "100%{opacity:0;transform:scale(1.7)}}" +
      "@media (prefers-reduced-motion: reduce){.wrap,.arrow,.halo,.ring{" +
      "animation:none!important;transition:none!important}}" +
      "</style>" +
      '<div class="wrap">' +
      '<div class="halo"></div>' +
      '<svg class="arrow" width="20" height="26" viewBox="0 0 20 26">' +
      '<defs><linearGradient id="max-g" x1="0" y1="0" x2="1" y2="1">' +
      '<stop offset="0" stop-color="#7FC0FF"/>' +
      '<stop offset=".55" stop-color="#2F6FDE"/>' +
      '<stop offset="1" stop-color="#1E4FB8"/></linearGradient></defs>' +
      '<path d="M2 2 L2 21 L7 16 L11 24 L14.5 22 L10.5 14.5 L17 14 Z" ' +
      'fill="url(#max-g)" stroke="#fff" stroke-width="1.6" ' +
      'stroke-linejoin="round"/></svg>' +
      '<span class="label"></span><span class="ring"></span></div>' +
      '<div class="badge">Max bu sekmede \u00e7al\u0131\u015f\u0131yor</div>';
    document.documentElement.appendChild(host);
    const pick = (selector) => shadow.querySelector(selector);
    const ring = pick(".ring");
    const arrow = pick(".arrow");
    ring.addEventListener("animationend", () => ring.classList.remove("on"));
    globalThis.__maxCursorRipple = () => {
      ring.classList.remove("on");
      void ring.offsetWidth;
      ring.classList.add("on");
      globalThis.__maxCursor.clicks += 1;
    };
    globalThis.__maxCursorProbe = () => ({
      reduced: matchMedia("(prefers-reduced-motion: reduce)").matches,
      sway: getComputedStyle(arrow).animationName
    });
    return {
      host: host,
      wrap: pick(".wrap"),
      label: pick(".label"),
      badge: pick(".badge"),
      arrow: arrow,
      halo: pick(".halo")
    };
  }
})"""

RIPPLE_SCRIPT = "(() => { if (globalThis.__maxCursorRipple) globalThis.__maxCursorRipple(); })()"


def overlay_script(
    host: str,
    x: float = 0.0,
    y: float = 0.0,
    label: str = "",
    visible: bool = False,
    badge: bool = True,
    install: bool = False,
) -> str:
    """The script that draws or clears the overlay, for one document.

    All values travel as JSON, so no page or step text reaches the script's
    markup; the page cannot name the host element, and its content is set
    with ``textContent``.
    """
    state = {
        "host": host,
        "x": x,
        "y": y,
        "label": label,
        "visible": visible,
        "badge": badge,
        "install": install,
    }
    return f"({_OVERLAY})({json.dumps(state, separators=(',', ':'))})"
