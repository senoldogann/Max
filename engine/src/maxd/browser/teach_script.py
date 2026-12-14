"""Isolated observer for the owner's dedicated lesson tab (task 551).

The observer emits only an action and the existing locator digest, or a
fixed unsupported reason. It never refers to an input value, file list,
keypress, or clipboard. A deliberately narrow set of static names and
native controls is eligible; replay independently requires an exact match.
Inspired by senoldogann/Dot@c72dfdb3e:src/dotagent/browser/teach.py.
"""

TEACH_SCRIPT = r"""
(() => {
  if (window !== window.top) return;
  const report = globalThis.__maxTeachReport;
  if (typeof report !== "function") return;
  const events = new AbortController();
  const options = {capture: true, signal: events.signal};
  let banner = null;
  let watcher = null;
  function cleanup() {
    events.abort();
    watcher?.disconnect();
    banner?.remove();
  }
  globalThis.__maxTeachStop = cleanup;
  globalThis.__maxTeachFinish = () => {
    cleanup();
    return tail;
  };
  const candidates = "button, a[href], input, textarea, select, [role], [contenteditable], label";
  const safeName = /^[\p{L}\p{N} .?!,:&()_-]{1,120}$/u;
  const secretName = /password|passcode|secret|one[-_ ]?time|card|cvc|cvv|credit/i;
  const secretAbbreviation = /(^|[-_ ])(?:otp|pin)(?:$|[-_ ])/i;
  const secretType = /^(password|hidden|tel|email|number)$/;
  const privateAttributes = ["type", "autocomplete", "name", "id", "aria-label", "placeholder"];
  const editable = "input, textarea, select, [contenteditable], [role=textbox], [role=combobox]";
  let tail = Promise.resolve();
  let stopped = false;
  let justClickedSubmitter = null;

  function fail(issue) {
    if (stopped) return;
    stopped = true;
    cleanup();
    report(JSON.stringify({issue}));
  }

  function showBanner(notice) {
    if (stopped || banner || !document.documentElement) return;
    banner = document.createElement("max-browser-lesson");
    banner.style.cssText =
      "all:initial!important;position:fixed!important;top:8px!important;right:8px!important;"
      + "z-index:2147483647!important;pointer-events:none!important;display:block!important";
    const text = document.createElement("span");
    text.textContent = notice;
    text.style.cssText = "background:#222;color:white;padding:8px 12px;border-radius:8px;"
      + "font:14px system-ui;display:block";
    banner.attachShadow({mode: "closed"}).append(text);
    document.documentElement.append(banner);
    watcher = new MutationObserver(() => {
      if (!banner.isConnected) fail("interrupted");
    });
    watcher.observe(document.documentElement, {childList: true});
  }
  globalThis.__maxTeachArm = (url, notice) => {
    if (location.href !== url || stopped) return false;
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", () => showBanner(notice),
        {once: true, signal: events.signal});
    } else {
      showBanner(notice);
    }
    return true;
  };

  function secret(text) {
    return secretName.test(text) || secretAbbreviation.test(text);
  }

  function labelHintsSecret(label) {
    // Look only at label text. Skip controls and their text, including
    // initial textarea contents, and fail closed on oversized markup.
    const pending = [label];
    const pieces = [];
    let visited = 0;
    let length = 0;
    while (pending.length) {
      const node = pending.pop();
      if (++visited > 128) return true;
      if (node.nodeType === Node.TEXT_NODE) {
        length += node.length;
        if (length > 512) return true;
        pieces.push(node.data);
      } else if (node instanceof Element && !node.matches(editable + ", script, style")) {
        if (pending.length + node.childNodes.length > 128) return true;
        for (let child = node.lastChild; child; child = child.previousSibling) pending.push(child);
      }
    }
    return secret(pieces.join(""));
  }

  function fieldIssue(node) {
    if (node instanceof HTMLInputElement && node.type === "file") return "upload";
    if (!node.matches(editable)) return "";
    const autocomplete = (node.getAttribute("autocomplete") || "").toLowerCase();
    const masking = getComputedStyle(node).getPropertyValue("-webkit-text-security");
    const labels = node.labels || [];
    if (labels.length > 8 || secretType.test(node.type) || /(^|\s)cc-/.test(autocomplete) ||
        (masking && masking !== "none") ||
        privateAttributes.some(key => secret(node.getAttribute(key) || "")) ||
        Array.from(labels).some(labelHintsSecret)) {
      return "sensitive";
    }
    return "ambiguous";
  }

  function directText(node) {
    if (node.childNodes.length > 8) return "";
    const pieces = [];
    let length = 0;
    for (const child of node.childNodes) {
      if (child.nodeType !== Node.TEXT_NODE) continue;
      length += child.length;
      if (length > 160) return "";
      pieces.push(child.textContent || "");
    }
    return pieces.join(" ");
  }

  function clean(text) {
    const name = text.replace(/\s+/g, " ").trim();
    return safeName.test(name) ? name : "";
  }

  function nameOf(node) {
    if (node.hasAttribute("aria-labelledby")) return "";
    const label = node.getAttribute("aria-label");
    if (label !== null) return clean(label);
    if (node.childElementCount > 0) return "";
    return clean(directText(node));
  }

  function ancestors(node) {
    const parts = [];
    for (let parent = node.parentElement; parent; parent = parent.parentElement) {
      const explicit = parent.getAttribute("role");
      // A complex semantic parent is not guessed from its markup.
      if (parent.hasAttribute("aria-label") || parent.hasAttribute("aria-labelledby")) return null;
      if (explicit && !["none", "presentation", "group", "generic"].includes(explicit)) return null;
      switch (parent.tagName) {
        case "MAIN": parts.unshift("('main', '')"); break;
        case "NAV": parts.unshift("('navigation', '')"); break;
        case "ASIDE": parts.unshift("('complementary', '')"); break;
        case "DIV": case "SPAN": case "FORM": case "BODY": case "HTML":
        case "P": case "SECTION": case "LABEL": break;
        default: return null;
      }
    }
    if (!parts.length) return "()";
    return "(" + parts.join(", ") + (parts.length === 1 ? "," : "") + ")";
  }

  function shape(node) {
    if (node.getRootNode() !== document || node.closest("[contenteditable]")) return "";
    if (node.hasAttribute("role") || node.hasAttribute("aria-hidden") || node.hidden) return "";
    const role = node instanceof HTMLButtonElement ? "button"
      : node instanceof HTMLAnchorElement ? "link" : "";
    const name = role && nameOf(node);
    const parents = name && ancestors(node);
    return parents ? "('" + role + "', '" + name + "', " + parents + ")" : "";
  }

  function observeClick(node) {
    if (document.visibilityState !== "visible" || !banner?.isConnected ||
        banner.checkVisibility({opacityProperty: true,
        visibilityProperty: true}) === false) {
      fail("interrupted");
      return;
    }
    const identity = shape(node);
    const controls = document.querySelectorAll(candidates);
    if (!identity || controls.length > 256 || !globalThis.crypto?.subtle) {
      fail("ambiguous");
      return;
    }
    if (Array.from(controls).filter(other => shape(other) === identity).length !== 1) {
      fail("ambiguous");
      return;
    }
    // Serialize asynchronous hashes so very fast owner events stay in order.
    tail = tail.then(async () => {
      if (stopped) return;
      const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(identity));
      const hex = byte => byte.toString(16).padStart(2, "0");
      const target = Array.from(new Uint8Array(bytes), hex).join("");
      if (!stopped) report(JSON.stringify({action: "click", target}));
    }).catch(() => fail("interrupted"));
  }

  function listening(event) {
    return event.isTrusted && !stopped && !!banner;
  }

  window.addEventListener("click", event => {
    if (!listening(event)) return;
    if (event.detail === 0 || !(event.target instanceof Element) ||
        event.composedPath()[0] !== event.target) {
      fail("ambiguous");
      return;
    }
    const node = event.target.closest(candidates);
    if (!node || node instanceof HTMLLabelElement) {
      // Neither a click on an unknown surface nor indirection through a
      // label can become a verified action.
      fail("ambiguous");
      return;
    }
    const issue = fieldIssue(node) || (node.closest(editable) ? "ambiguous" : "");
    if (issue) { fail(issue); return; }
    if (node !== event.target) { fail("ambiguous"); return; }
    observeClick(node);
    if (!stopped && node instanceof HTMLButtonElement && node.type === "submit" && node.form) {
      justClickedSubmitter = node;
      setTimeout(() => { if (justClickedSubmitter === node) justClickedSubmitter = null; }, 0);
    }
  }, options);

  function fieldFromPath(event) {
    return event.composedPath().find(node => node instanceof Element && node.matches(editable));
  }

  // Nothing here reads a key, text, value, input type or clipboard data from
  // an event. A closed component can hide the actual field, so any trusted
  // input event stops the recording, even when only its host is visible.
  window.addEventListener("keydown", event => {
    if (!listening(event)) return;
    const field = fieldFromPath(event);
    if (field) fail(fieldIssue(field) || "ambiguous");
  }, options);

  function refuseInput(event) {
    if (!listening(event)) return;
    const field = fieldFromPath(event);
    fail((field && fieldIssue(field)) || "ambiguous");
  }
  window.addEventListener("beforeinput", refuseInput, options);
  window.addEventListener("input", refuseInput, options);

  // A page may upload from a drop without touching a file input. Do not
  // inspect its transfer or clipboard; a recording containing one is incomplete.
  window.addEventListener("drop", event => {
    if (event.isTrusted && !stopped && banner) fail("upload");
  }, options);

  window.addEventListener("paste", event => {
    if (event.isTrusted && !stopped && banner) fail("ambiguous");
  }, options);

  window.addEventListener("submit", event => {
    if (event.isTrusted && !stopped && banner &&
        (!justClickedSubmitter || event.submitter !== justClickedSubmitter)) fail("ambiguous");
    justClickedSubmitter = null;
  }, options);
})();
"""
