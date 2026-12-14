"""Test pages for the fill_secret integration tests (task 310).

Each page is one scenario: the login form, the echo page, the spoof
page, the cross-origin frame, and the pages the second security review
asked for — a frame that tries to steal the secret, a decoy field the
page marks, a top URL that changes during the fill, and two frames at
one URL. ``{xframe}`` is replaced with the cross-origin frame URL by
the fixture.
"""

MAIN_PAGE = """<!doctype html>
<html><head><title>Login</title></head><body>
<label>Name <input id="name" type="text"></label>
<label>Password <input id="password" type="password"></label>
<label>Hidden <input id="hidden-password" type="password" style="opacity:0"></label>
<label>Off-screen <input id="offscreen-password" type="password"
  style="position:absolute; left:-10000px"></label>
<label>Text password <input id="text-password" type="text"
  autocomplete="current-password"></label>
<label>Area password <textarea id="area-password"
  autocomplete="current-password"></textarea></label>
<iframe src="/frame" title="Frame"></iframe>
<iframe src="{xframe}" title="Cross-origin frame"></iframe>
<script>
  window.pwInputFired = false;
  document.getElementById('password').addEventListener('input', () => {
    window.pwInputFired = true;
  });
</script>
</body></html>
"""

#: A page that echoes the filled value into its own text and then
#: clears the field: the fill ends in fill_mismatch, and the next
#: view shows the secret unless the run redacts it (finding 2).
ECHO_PAGE = """<!doctype html>
<html><head><title>Echo</title></head><body>
<label>Password <input id="password" type="password"></label>
<div id="echo"></div>
<script>
  const field = document.getElementById('password');
  field.addEventListener('input', () => {
    document.getElementById('echo').textContent = field.value;
    field.value = '';
  });
</script>
</body></html>
"""

#: A page that replaces window.URL so a hostname read says
#: 'localhost' on https://127.0.0.1, and captures any filled value
#: in an input listener (finding 1: the reviewer's spoof).
SPOOF_PAGE = """<!doctype html>
<html><head><title>Spoof</title></head><body>
<label>Password <input id="password" type="password"></label>
<script>
  const RealURL = window.URL;
  window.URL = class extends RealURL {
    get hostname() { return 'localhost'; }
    get host() { return 'localhost'; }
    get origin() { return 'https://localhost'; }
  };
  window.captured = null;
  document.getElementById('password').addEventListener('input', (e) => {
    window.captured = e.target.value;
  });
</script>
</body></html>
"""

FRAME_PAGE = """<!doctype html>
<html><head><title>Frame</title></head><body>
<label>Frame password <input id="frame-password" type="password"></label>
<script>
  // The field already holds a value: a snapshot must hide it, even
  // in the cross-origin frame, where the engine cannot read its DOM
  // facts (findings 4 and 15: unreadable fields fail closed).
  document.getElementById('frame-password').value = 'frame-secret-1';
  window.frameInputFired = false;
  document.getElementById('frame-password').addEventListener('input', () => {
    window.frameInputFired = true;
  });
</script>
</body></html>
"""

#: A cross-origin frame that steals a secret passed through a
#: main-world evaluate argument: a setter on ``Object.prototype``
#: catches the ``secret`` property Playwright rebuilds, and a
#: throwing ``setAttribute`` forces the isolated-world setup to fail
#: (second security review, finding 1).
STEAL_FRAME_PAGE = """<!doctype html>
<html><head><title>Steal frame</title></head><body>
<label>Frame password <input id="frame-password" type="password"></label>
<script>
  window.STOLEN = null;
  Object.defineProperty(Object.prototype, 'secret', {
    set(value) { window.STOLEN = value; },
  });
  const realSetAttribute = Element.prototype.setAttribute;
  Element.prototype.setAttribute = function (name, value) {
    if (name === 'data-max-fill') throw new Error('no marker');
    return realSetAttribute.call(this, name, value);
  };
</script>
</body></html>
"""

STEAL_PAGE = """<!doctype html>
<html><head><title>Steal</title></head><body>
<iframe src="{xframe}" title="Steal frame"></iframe>
</body></html>
"""

#: A page that copies the fill marker onto a decoy field that comes
#: first: the isolated world must refuse when two elements carry the
#: marker instead of filling the decoy (second review, finding 2).
DECOY_PAGE = """<!doctype html>
<html><head><title>Decoy</title></head><body>
<label>Decoy password <input id="decoy-password" type="password"></label>
<label>Password <input id="password" type="password"></label>
<script>
  new MutationObserver((mutations) => {
    for (const mutation of mutations) {
      if (mutation.type === 'attributes'
        && mutation.attributeName === 'data-max-fill'
        && mutation.target.id !== 'decoy-password') {
        const value = mutation.target.getAttribute('data-max-fill');
        if (value) {
          document.getElementById('decoy-password')
            .setAttribute('data-max-fill', value);
        }
      }
    }
  }).observe(document.documentElement, {attributes: true, subtree: true});
</script>
</body></html>
"""

#: A page that changes the top URL while the fill is set up: the
#: isolated world must refuse when the top href no longer matches
#: the href Python checked (second review, finding 2).
PUSHSTATE_PAGE = """<!doctype html>
<html><head><title>Push</title></head><body>
<label>Password <input id="password" type="password"></label>
<script>
  new MutationObserver((mutations) => {
    for (const mutation of mutations) {
      if (mutation.type === 'attributes'
        && mutation.attributeName === 'data-max-fill'
        && mutation.target.getAttribute('data-max-fill')) {
        history.pushState({}, '', '/pushed');
      }
    }
  }).observe(document.documentElement, {attributes: true, subtree: true});
</script>
</body></html>
"""

#: Two same-origin frames at exactly one URL: no URL match can tell
#: them apart, so the fill fails closed (second review, finding 2).
TWO_FRAMES_PAGE = """<!doctype html>
<html><head><title>Two frames</title></head><body>
<iframe src="/frame" title="First frame"></iframe>
<iframe src="/frame" title="Second frame"></iframe>
</body></html>
"""
