"""The probe scripts that find a human check in one frame.

They read the DOM only: what is visible, where it is, what it says and
whether it already passed. Nothing is pressed here. The Python side of the
probe (``check_logic``) turns the findings into checks; the adapter
(``check``) runs these scripts in every frame of the page.
"""

# The probe that finds the checks of one frame.
PROBE_SCRIPT: str = r"""
() => {
  const out = [];
  const seen = new Set();
  const BODY_CAP = 20000;
  const NODE_CAP = 3000;
  const vw = window.innerWidth || 1280;
  const vh = window.innerHeight || 800;
  const rectOf = (el) => {
    const r = el.getBoundingClientRect();
    return [r.left, r.top, r.width, r.height];
  };
  const words = (el, cap = 600) => {
    if (!el) return '';
    if ((el.textContent || '').length > cap) return '';
    return ((el.innerText || el.textContent || '') + '').replace(/\s+/g, ' ').trim();
  };
  const shown = (el) => {
    if (!el || el.nodeType !== 1) return false;
    try {
      const s = getComputedStyle(el);
      if (s.display === 'none' || s.visibility === 'hidden' || Number(s.opacity) < 0.05)
        return false;
      const r = el.getBoundingClientRect();
      return r.width >= 4 && r.height >= 4 && r.right > 0 && r.bottom > 0 &&
        r.left < vw + 60 && r.top < vh + 240;
    } catch (e) {
      return false;
    }
  };
  const push = (kind, role, el, text, state, cols, rows) => {
    if (!shown(el)) return;
    const box = rectOf(el);
    const key = kind + '|' + role + '|' + Math.round(box[0]) + ',' + Math.round(box[1]) + ',' +
      Math.round(box[2]) + ',' + Math.round(box[3]);
    if (seen.has(key)) return;
    seen.add(key);
    out.push({kind, role, box, text: (text || '').slice(0, 200), state: state || '',
              cols: cols || 0, rows: rows || 0});
  };
  const kindOf = (url) => {
    if (!url) return '';
    if (/hcaptcha\.com/i.test(url)) return 'hcaptcha';
    if (/recaptcha/i.test(url) || /google\.com\/recaptcha/i.test(url)) return 'recaptcha';
    if (/challenges\.cloudflare\.com|turnstile/i.test(url)) return 'turnstile';
    return '';
  };
  const here = kindOf(location.href);
  const regex = (patterns) => new RegExp(patterns.join('|'), 'i');
  const HOLD = regex([
    'press\\s*(?:&|and|\\u0026)\\s*hold',
    'hold\\s*(?:to|and)\\s*(?:confirm|verify|continue)',
    '\\bholding\\b', 'bas[ıi]l[ıi]\\s*tut',
  ]);
  const CHECKBOX = regex([
    "i(?:'|\u2019)?m not a robot", 'i am not a robot', 'i am (?:a )?human',
    'verify (?:that )?you are (?:a )?human', 'confirm you are (?:a )?human',
    'are you a human', 'human verification',
  ]);
  const WAIT = regex([
    'checking (?:your browser|the site connection|if the site connection is secure)',
    'just a moment', 'verifying you are human', 'needs to review the security',
    'bir dakika lütfen',
  ]);
  const PROMPT = regex([
    'select all (?:the )?(?:images|squares)', 'click (?:each|on) (?:the )?(?:images|squares|tiles)',
    'please click', 'click the images', 'drag (?:the|this) (?:shape|piece|object)',
    'use the arrows', 'verify there are no',
  ]);
  const VERIFY = regex(['^verify$', '^next$', '^submit$', '^skip$', '^done$', '^continue$',
                        '^confirm$', '^i am human$', "^i'm human$", '^doğrula$']);
  const DONE = regex(['\\bsuccess\\b', '\\bverified\\b', '\\bpassed\\b',
                      '\\bdoğrulandı\\b', '\\bbaşarılı\\b']);
  const NOT_DONE = regex(['unsuccessful', 'not verified', 'unverified', 'not passed', 'failed',
                          'başarısız', 'doğrulanmadı']);
  const BLOCKED = regex(['sorry,?\\s+you have been blocked', 'ray id\\s*:?\\s*[0-9a-f]+']);
  const SIGNIN = regex(['sign in', 'log in', 'sign-in', 'log-in']);
  const clickable = (el) => el.closest('button, [role=button], a, label, input[type=checkbox]');
  const WIDGET_PROMPT = ['.rc-imageselect-desc-no-canonical', '.rc-imageselect-desc',
    '.challenge-example', '[id*=challenge-example]', '[class*=challenge-example]',
    '[class*=prompt-text]', '[class*=challenge-prompt]'].join(',');
  const PRESSABLE = ['button', '[role=button]', 'input[type=checkbox]'].join(',');
  const CANDIDATES = ['button', '[role=button]', 'label', 'input[type=checkbox]', 'span',
                      'div', 'p', 'h1', 'h2', 'h3', 'strong', 'b'].join(',');
  const GRID = ['table[class*=rc-imageselect-table]', '.rc-imageselect-table',
    '[class*=image-wrapper]', '[class*=challenge-container]', '[class*=challenge-grid]',
    '[class*=task-grid]', '[class*=grid-container]'].join(',');

  // A widget iframe: the check lives inside it, in another document.
  for (const el of document.querySelectorAll('iframe')) {
    const src = el.src || el.getAttribute('src') || '';
    const title = el.title || el.getAttribute('aria-label') || '';
    let kind = kindOf(src) || kindOf(title);
    if (!kind && /captcha|human check|verify you are human|are you a robot/i.test(title))
      kind = 'human_check';
    if (!kind) continue;
    push(kind, 'widget', el, title || src.slice(0, 120), '', 0, 0);
  }

  // A page that sets the token the site sends is past its check, whatever the widget still shows.
  const tokens = ['textarea[name="g-recaptcha-response"]', 'textarea[name="h-captcha-response"]',
                  'input[name="cf-turnstile-response"]', 'input[name="h-captcha-response"]'];
  for (const selector of tokens) {
    const field = document.querySelector(selector);
    if (field && typeof field.value === 'string' && field.value.length >= 20) {
      out.push({kind: 'token', role: 'token', box: [0, 0, 1, 1], text: selector,
                state: 'set', cols: 0, rows: 0});
      break;
    }
  }

  // Inside a widget's own document: its checkbox, its challenge, and the button that sends one.
  const embedded = window.top !== window;
  const bodyShort = !!document.body && (document.body.textContent || '').length <= BODY_CAP;
  const said = bodyShort ? words(document.body, BODY_CAP) : '';
  const anchor = document.querySelector('#recaptcha-anchor, #checkbox, [role=checkbox]');
  const promptEl = document.querySelector(WIDGET_PROMPT);
  const widget = here || (embedded && (!!anchor || (bodyShort && said.length < 600 &&
    (CHECKBOX.test(said) || !!promptEl))));
  const kind = here || 'human_check';
  if (widget) {
    const box = anchor || document.querySelector('input[type=checkbox]');
    if (box) {
      const checked = box.getAttribute('aria-checked') === 'true' || box.checked === true ||
        box.classList.contains('checked') ||
        !!document.querySelector('.recaptcha-checkbox-checked');
      push(kind, 'checkbox', box, words(box).slice(0, 80), checked ? 'checked' : '', 0, 0);
    }
    if (said && said.length < 400 && DONE.test(said) && !NOT_DONE.test(said)) {
      out.push({kind, role: 'widget', box: [0, 0, vw, vh], text: said.slice(0, 120), state: 'set',
                cols: 0, rows: 0});
    }
    const grid = document.querySelector(GRID);
    const prompt = promptEl ? words(promptEl).slice(0, 200) : '';
    if (grid || (prompt && PROMPT.test(prompt))) {
      let cols = 0, rows = 0;
      const name = grid ? (grid.className || '') + '' : '';
      const size = name.match(/(?:^|\D)(\d)(\d)(?:\D|$)/);
      if (size) { cols = Number(size[1]); rows = Number(size[2]); }
      push(kind, 'challenge', grid || promptEl, prompt || words(grid).slice(0, 120), '', cols,
        rows);
    }
    for (const el of document.querySelectorAll(['button', '[role=button]', '.button', '.btn',
                                                'input[type=submit]'].join(','))) {
      if (VERIFY.test(words(el))) push(kind, 'verify', el, words(el), '', 0, 0);
    }
  }

  // A check drawn by the site itself: a word on something that can be pressed.
  if (!widget) {
    const all = Array.from(document.querySelectorAll(CANDIDATES));
    const head = Math.floor(NODE_CAP / 3);
    const nodes = all.length > NODE_CAP
      ? all.slice(0, head).concat(all.slice(all.length - (NODE_CAP - head))) : all;
    for (const el of nodes) {
      const text = words(el);
      if (!text || text.length > 120) continue;
      let role = '';
      if (HOLD.test(text)) role = 'hold';
      else if (CHECKBOX.test(text)) role = 'checkbox';
      else if (WAIT.test(text) && bodyShort && said.length < 600) role = 'wait';
      if (!role) continue;
      // The control pressed is the one the words are in or the one they are drawn on. A hold
      // is often a bar beside its own words, so a pressable drawn beside them is taken only
      // when it says nothing of its own or says the same words: a "Pay 49 €" button beside
      // the line is never pressed.
      const beside = role === 'hold' && el.parentElement
        ? el.parentElement.querySelector(PRESSABLE) : null;
      const quiet = beside !== null && (!words(beside) || HOLD.test(words(beside)) ||
        CHECKBOX.test(words(beside)));
      const target = role === 'wait' ? el : clickable(el) || (quiet ? beside : null);
      if (!target) continue;
      push('human_check', role, target, text, '', 0, 0);
    }
  }

  // A block page and a login wall: nothing to press, so they are reported, not worked around.
  if (said && BLOCKED.test(said)) {
    out.push({kind: 'blocked', role: 'blocked', box: [0, 0, vw, vh], text: said.slice(0, 120),
              state: '', cols: 0, rows: 0});
  }
  const password = document.querySelector('input[type=password]');
  if (password && shown(password) && said && SIGNIN.test(said)) {
    out.push({kind: 'login', role: 'login', box: [0, 0, vw, vh], text: said.slice(0, 120),
              state: '', cols: 0, rows: 0});
  }

  return {vw, vh, findings: out};
}
"""

# What is under a pixel of a frame: the element the check is drawn by, with
# nothing above it that is not part of it (a label around a checkbox is).
UNDER_SCRIPT: str = r"""
([x, y, left, top, width, height, slack]) => {
  // A NUL ends text cut here, so Python marks the cut before any redaction (task 639).
  const words = (el) => (el.textContent || '').replace(/\s+/g, ' ').trim();
  const name = (el) => (el.tagName || '').toLowerCase() + (el.id ? '#' + el.id : '') + ' ' +
    (words(el).length > 30 ? words(el).slice(0, 30) + '\u0000' : words(el));
  const stack = document.elementsFromPoint(x, y);
  const near = (r) => Math.abs(r.left - left) <= slack && Math.abs(r.top - top) <= slack &&
    Math.abs(r.width - width) <= slack && Math.abs(r.height - height) <= slack;
  for (let i = 0; i < stack.length; i++) {
    const el = stack[i];
    if (!near(el.getBoundingClientRect())) continue;
    for (let j = 0; j < i; j++) {
      const above = stack[j];
      if (!el.contains(above) && !(above.tagName === 'LABEL' && above.contains(el)))
        return name(above);
    }
    return '';
  }
  return stack.length ? name(stack[0]) : 'nothing';
}
"""

# What is on top at a pixel of the document an <iframe> sits in: the <iframe> or what covers it.
FRAME_ON_TOP_SCRIPT: str = r"""
(frame, [x, y]) => {
  const top = frame.ownerDocument.elementsFromPoint(x, y)[0];
  if (top === frame) return '';
  return top ? (top.tagName || '').toLowerCase() + (top.id ? '#' + top.id : '') : 'nothing';
}
"""
