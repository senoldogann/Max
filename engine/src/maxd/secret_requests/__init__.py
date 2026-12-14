"""Asking the owner for a secret on a private card (task 576).

The model calls ``request_secret`` and the run waits like it waits for
an approval. The owner types the value into the card in chat; the value
travels from the app to the signed vault seam and nowhere else: never
the transcript, the model context, run events, logs or a push. The
model learns only that the secret was saved (with its vault entry ref)
or that the owner cancelled.
"""
