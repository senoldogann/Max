# Owner-selected window snapshot

Task 619, design approved for separate capture and composer slices. This note
does not enable capture.

## The owner's path

On Mac, choose **Add an attachment → Capture a window**. The system shows its
window picker; the currently relevant window is a choice, not an automatic
selection. One chosen window yields a single still image. The composer shows
a local preview with Remove; cancel, an unavailable window, or capture failure
leaves the draft unchanged. No hotkey watcher or accessibility text is needed.

An unsent preview is held only in the Mac app. It is not uploaded when picked,
not synced to a phone, not saved to Photos, and never sent to the model on its
own. Only the owner's normal Send uploads it through the existing attachment
flow and associates it with the message. On iPhone the sent message shows the
ordinary photo attachment; there is no remote capture action or special image
transport.

## The capture boundary

Use Apple's [system sharing picker](https://developer.apple.com/documentation/screencapturekit/sccontentsharingpicker)
in single-window mode, with no switch to displays or applications. Accept only
the picker-provided single-window filter after checking its window identity;
use that filter for one ScreenCaptureKit still. Never build a wider filter,
crop a display, enumerate substitute targets, or silently retry another window.
Exclude Max and known protected apps from the choice and reject them again
before capture. A missing owner identity, unusable bounds, vanished window or
unverified filter is a refusal. Capture no pointer or audio. Clamp dimensions
before capture, encode a bounded JPEG without window names or metadata, and
validate the result before exposing it as a preview. Do not retain source
titles, paths, pixels or raw native errors in diagnostics.

One request owns the picker at a time. Discard results from a cancelled,
superseded or closed request; do not attach after a chat, draft, or connection
change. The capture adapter belongs to the Mac app, not the daemon or a model
tool. It is separate from task 606's model-facing capture and does not change
Live or screen-sharing permissions. No new endpoint, capture grant, or device
permission is added.

## Delivery and proof

1. Land a dormant Mac capture adapter with synthetic selection and cancellation
   tests. Before wiring a real action, the lead must run a native Mac fixture:
   choose one of two synthetic windows, overlap it with the other one, and
   check only the selected fixture's pixels are returned. Exercise cancellation,
   a disappearing window, protected selection, and a normal retry. Confirm the
   picker path does not ask for a blanket screen-recording grant.
2. Connect the local preview to the shared composer attachment flow once its
   photo picker, upload, and retry path have landed. Add an end-to-end fixture:
   choosing or removing a preview sends no request; Send uploads exactly one
   ordinary JPEG to the intended chat; failed and retried sends follow the photo
   flow with no duplicate attachment. Verify a late capture cannot cross chat
   or pairing boundaries, and verify an older engine never sends a message
   without its selected image.
3. Build both apps and check that iPhone renders the sent attachment without a
   capture entry point. The lead owns Mac and iPhone acceptance. Use synthetic
   windows and scratch chats only; normal owner data is not a test fixture.
