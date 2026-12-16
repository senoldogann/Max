# Max architecture: apps: iOS app

Part of [Max architecture: apps](../apps.md).

## Apps

- **iOS app:** the screens in `docs/design.md`. Dictation uses `DictationTranscriber` on device (Turkish is not in
  `SpeechTranscriber`); the locale model downloads during onboarding. Spoken replies use `AVSpeechSynthesizer` with
  an enhanced voice, sentence by sentence. A reply is read aloud only from its Read aloud action, on iPhone and Mac;
  a sent message never reads its reply aloud, dictated or typed (task 880). Push-to-talk in v1. A cold start shows the cached
  chat at once, then refreshes it in one parallel round (version, chat list, the cached chat's messages). When the
  Mac is unreachable the app shows cached history read-only. The cache belongs to one pairing (endpoint and token):
  another pairing's cache is never shown, and unpairing deletes the cache and the pending-message journal.
  Installed through Xcode or TestFlight internal testing; no App Store.
