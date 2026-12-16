# Max design language: chat

Part of [Max design language](../design.md).

## Screens and components

- **Chat:** which side wears a bubble is the Message bubbles appearance setting (task 805,
  `docs/design/themes.md`). Mine only (the default) is the original look: assistant messages are plain
  left-aligned text on `background` at the column width, no bubble and no avatar (task 682); owner
  messages are right-aligned bubbles in the chat theme's color, soft grey in the default `ink` theme.
  All gives the assistant's text an `assistantBubble` bubble too (radius 20, padding 10 vertical /
  14 horizontal, at most 88% of the column); None leaves the owner's text plain, right-aligned in
  `textPrimary`. Changing the setting restyles the open chat at once. Rich cards never share a line
  with message text in any style: a reply's cards render as their own block under the text, as wide as
  the column, never beside the text or inside the text bubble — on the iPhone a horizontally scrolling
  strip, on the Mac the card row with hover, pointer and arrow-key paging (`docs/design/result-cards.md`).
  Mail cards and questions sit in the same block; a reply's pictures and the other attachments
  ride with the text, and the owner's sent photos are tiles above the bubble (task 903). A longer
  reply shows as two or three parts at the paragraph gap, reading as one continuous text (separate messages sit 12 pt apart),
  each part about one screen, arriving one after another behind the typing dots with the new part's
  top scrolled to the top of the visible area; history and Reduce Motion show every part at once, and
  the menu and VoiceOver act on the whole message. A scheduled run's turn in its home chat is neither: it is one quiet
  centered `caption` line with the `clock-3` glyph, the schedule's prompt first line and when the run fired
  ("Sabah özeti · 08:30", the day named before today), never the owner's bubble, and it offers no edit or
  ask-again. The reply under it is the run's answer. A picture Max drew sits under the reply text,
  with 14 pt corners and a hairline edge, at most 280 pt wide on the iPhone and 360 pt in the Mac
  column. The owner's sent photos are small rounded tiles of their own above the text bubble, aligned
  to the owner's side like Messages, never inside the coloured bubble; the bubble holds only the
  text (and any quote, file, video or location chip), and a photo alone has no bubble at all.
  A tile fits inside a 160 pt square on the iPhone and the Mac alike, without cropping or
  enlarging small photos. Several wrap side by side in a compact row, each row aligned to the
  owner's side. A placeholder keeps the photo's shape while the bytes load (a square when the
  size is unknown), and a picture that cannot load says so with a retry. Placeholder and picture take the same box, narrowed to the column on a
  narrow iPhone, and only a thumbnail sized for that box is decoded. A tap opens it large on black with close
  and share icons (full screen on the iPhone; a window-sized sheet on the Mac that `Esc` closes); sharing
  is how it saves. A long press on the iPhone and a right-click on the Mac offer Open picture and Copy
  picture. VoiceOver names several pictures in one message "Picture 1 of 2". A feed row and a finished run's notification open the
  home chat scrolled to that run's line. Time separators are centered `caption`: the time alone for today, "Dün 11:50"
  for yesterday, "9 Ara 13:26" before that. The typing dots are 7 pt on the background, no bubble, as
  tall as a one-line reply. The first row never touches the top chrome: on the Mac a clear top bar the
  floating pills' height reserves the inset and lets the soft edge fade draw under them; the iPhone's
  chrome bar does the same. A tool call clears provisional reply text, not the live view or a card asking
  the owner. A retry replaces only the current provisional answer and its unfinished speech, leaving the
  surrounding messages, cards and speech already queued in place. The reply shows the final answer;
  when the model ends without one, the app reloads the engine's stored fallback.
  A failure under a message is a 14 pt `textPrimary` `circle-alert` with the sentence in `caption` `textSecondary`, on
  the side of the message it belongs to. A step refused before any approval card (a policy block, an unreadable
  policy, the owner holding control, a hard deny, or a step that cannot be shown safely on a card) is one row where
  it was refused, drawn like a resolved approval card: the `surface` card, the category's bare icon (the shield when
  the refusal carries no category), the step named as its card would have named it — a generic card kind names the action from the
  tool's activity label instead ("Using your Mac stopped"), falling back to the tool name, logged, when no label
  exists yet — and the reason in a `caption`
  `textSecondary` line under it, where a resolved card says "Denied" — a policy block naming its categories. No
  buttons: there is nothing to decide. Equal adjacent rows collapse into one. An empty chat shows a spinner while it loads and, in a new chat, the
  mascot centred above a quiet "Bugün ne yapalım?", bobbing gently while
  it waits; Reduce Motion holds it still, and the first message takes it
  away. Composer is one glass shape: a 48 pt
  capsule while the draft is one line, growing to five lines with the same 24 pt corners and the text at least
  13 pt inside its top and bottom edges; `plus` on the left, placeholder "Message" ("Çevrimdışı. Max dönünce
  gönderilir." while offline in a chat that exists, where the composer stays writable and the message waits to send;
  "Max çevrimdışı" only where it cannot take text), `mic` on the right, and while Max replies a 36 pt stop circle in
  the chat accent after the mic. While dictation starts or downloads its model, the mic's place shows a spinner
  (the stop circle still follows it, and a draft with text still shows send); while it finishes, one full still
  ring. Both are in `textTertiary`, take no tap and name the phase to VoiceOver,
  so a second tap that does nothing has a reason. Every
  control has a 44 pt touch target. It sits 8 pt under the transcript and 10 pt above the tab bar in a bottom
  safe-area bar with no background of its own, so the transcript scrolls under it and softens at the bottom edge
  the same way it does under the top chrome. While the
  chat shows saved history, a `surface` row under the composer says Max on the Mac cannot be reached, why it
  probably is (the phone offline, Tailscale off, the Mac asleep, or the Mac off the network, with the last time it
  answered), when the chat was saved, and offers "Tekrar dene" as a state capsule. Each sentence of that line starts with a capital in the
  language's own casing, so a saved time such as "şimdi" never opens one. Action cards inside the chat (a
  connector added, a scheduled task created) are `surface` cards with a leading bare icon in the 40 pt
  column, title, caption and a
  full-width capsule button. If Max is busy, an owner message still appears immediately with a quiet
  "Waiting in line" caption. The caption disappears when work starts; the current reply stays above
  the waiting turn. Mac and iPhone use the same timeline and send behavior. On the iPhone, a vertical
  drag on a message scrolls immediately; carousels keep their horizontal swipe. Elsewhere, a clearly rightward
  swipe outside the back edge replies on release, never on cancellation: the chip above the composer names who it
  answers with the quoted snippet, and the sent bubble draws the quote inset above its text, a tap on
  which scrolls to the original ("Original message was deleted" when it is gone). A long press on the
  phone and a right click on the Mac open the message menu: "Reply" first, then "Edit" and "Ask again"
  on the owner's message, "Ask again" on a reply; on the Mac ⌘R replies to the most recent message,
  as in Mail, and the menu shows the shortcut. VoiceOver has "Reply" and "Go to original" as custom
  actions, so the swipe is never the only way in. The same actions also sit as plain icons
  with no background in a row under a reply, left-aligned with its text: reply, copy, and
  `…` for the rest (task 796). The row is always in the layout, only faded, so revealing it
  never shifts the text; on the Mac hover or keyboard focus reveals it, on the phone a tap
  on the reply does, and VoiceOver reaches the buttons either way. The owner's bubble
  reserves no such row: on the Mac the same icons overlay beside the bubble on hover or
  keyboard focus, and on the phone the owner's actions stay in the long-press menu and the
  swipe.
  Edit moves the message's text into the composer, which says "Editing your message" in a `surfaceMuted` row
  above it, with a "Cancel" capsule that gives the composer back; sending replaces the message and Max answers
  it again.
  While a run in this chat drives the browser or uses the Mac, the transcript's last item is one live card for the
  picture it used most recently: a bare `textPrimary` globe or monitor in the 40 pt column with the "Browser" or "Desktop" title and
  the current step, the live frame at the stream's aspect ratio, and an "Open browser" / "Open desktop" `surfaceMuted`
  capsule that opens the full live viewer on the same shared stream. The card shows only while the run is active
  or waiting on the owner, and goes away when the reply pops in; a run from another chat never shows its card here.
  The card has no animated transitions, and VoiceOver reads its header as "Browser, \<step\>".
  While such a run is live, the main chrome's right side carries a `circle-play` watch button beside the context
  circle; it opens the full viewer. When the live card is scrolled out of view, a mini player floats over the chat
  instead — never both pictures at once: 184 pt wide with a 16 pt radius, a "Live" badge with a `statusGreen` dot,
  the step as a 13 pt caption. It drags freely anywhere in the safe area above the composer, stays where it is
  dropped, and remembers the place per device. One tap shows a `maximize-2` button, a double tap opens the viewer,
  and the `chevron-down` button folds it to a 44 pt "Live" pill that drags the same way and expands on tap. It hides
  when the run ends, and Reduce Motion stills its animations.
- **Attachments:** the composer's `plus` opens the attach menu and picked pictures and video posters wait
  as square tiles above the field (88 pt iPhone, 96 pt Mac, 16 pt corners, dark close circle, thin
  upload bar; task 803), other files as one glyph, name and size line each under the tiles
  (`docs/composer-attachments.md`); while Max replies the send circle is the `list-ordered` queue glyph
  instead of the arrow, because sending then queues; a stored image draws once, as the picture above, and a photo just sent
  uses the same small bounds before the chat syncs. A video shows as a placeholder 160 pt wide on the
  iPhone and 240 pt on the Mac — its cached poster when
  it has one, else glyph, name and size — with plain play and expand icons, and
  a file as a glyph, name and size row; appearing downloads nothing, the tap downloads the video and
  plays it inline; tapping the just-sent photo opens the full-screen viewer — black, pinch to zoom,
  plain close icon, `pictureBarScrim`
  bar with Save and Share — and expanding the video opens the same black player with Share.
