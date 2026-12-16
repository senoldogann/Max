"""Words, roles, apps and hosts the risk classifier matches on.

Phrases are written in natural English, Turkish and German; the
classifier folds them (and element names) to lowercase ASCII before
matching, so "ÖDE", "Öde" and "Ode" are the same phrase.
"""

# Actions that only look, move focus or navigate within a page or app.
PASSIVE_ACTIONS = frozenset(
    {
        "read",
        "view",
        "look",
        "open",
        "navigate",
        "scroll",
        "hover",
        "focus",
        "screenshot",
        "snapshot",
        "wait",
        "wait for",
        # Only a file the run downloaded itself, going back to the
        # origin it came from, goes to a page without
        # asking (task 398); a file from ~/Downloads, and a download
        # given to another origin, is a send like any other.
        "upload run file",
    }
)
# Giving a page any other file hands the owner's data to the site: a send.
UPLOAD_ACTIONS = frozenset({"upload"})
# Browser actions that open or read a page (browser_find reads as "look").
PAGE_VISIT_ACTIONS = frozenset({"navigate", "look"})
TYPING_ACTIONS = frozenset({"type", "paste", "fill", "set value", "setvalue"})
SUBMIT_ACTIONS = frozenset({"submit", "press enter", "pressenter", "enter"})
# Actions that press the resolved control (folded spellings).
PRESS_ACTIONS = frozenset({"click", "click at", "drag at"})
SUBMIT_KEYS = frozenset({"enter", "return"})
SETTINGS_CHANGE_ACTIONS = frozenset({"toggle", "set value", "setvalue", "select"})

# Input roles: clicking one only focuses it, and its name labels the
# value, not a commit ("Amount to pay", a search box named "Delete").
INPUT_ROLES = frozenset({"searchbox", "textbox", "combobox", "listbox"})
# Roles that only label something. A custom widget can still wrap a
# commit in one ("Pay now" drawn as a tab or as text), so a label is
# judged by its name alone, and only payment phrases pause: a "Posts"
# tab or a "Reply" heading sends nothing.
LABEL_ROLES = frozenset({"heading", "text", "statictext", "paragraph", "img", "image", "tab"})
# Accessibility role spellings mapped to the ARIA name used above.
ROLE_ALIASES = {
    "textfield": "textbox",
    "textarea": "textbox",
    "searchfield": "searchbox",
    "radiobutton": "radio",
}
# Roles whose press commits a change in System Settings.
MUTATING_ROLES = frozenset(
    {
        "switch",
        "checkbox",
        "radio",
        "slider",
        "stepper",
        "incrementor",
        "menuitem",
        "menuitemcheckbox",
        "menuitemradio",
    }
)

# Full element names that only back out of a flow. They are trusted only
# after the payment checks, and never on a subscription page, where
# "Cancel" may cancel the subscription.
BACK_OUT_NAMES = (
    "cancel",
    "back",
    "close",
    "dismiss",
    "not now",
    "geri",
    "vazgeç",
    "kapat",
    "şimdi değil",
)

PAYMENT_PHRASES = (
    "pay",
    "buy",
    "purchase",
    "place order",
    "place your order",
    "confirm order",
    "complete order",
    "submit order",
    "order now",
    "confirm payment",
    "complete payment",
    "submit payment",
    "make payment",
    "book now",
    "confirm booking",
    "complete booking",
    "donate",
    "öde",
    "ödeme yap",
    "ödemeyi tamamla",
    "ödemeyi onayla",
    "satın al",
    "hemen al",
    "sipariş ver",
    "siparişi ver",
    "siparişinizi verin",
    "siparişi tamamla",
    "siparişi onayla",
    "alışverişi tamamla",
    "rezervasyon yap",
    "rezervasyonu tamamla",
    "bağış yap",
    "transfer funds",
    "transfer money",
    "send money",
    "make a transfer",
    "confirm transfer",
    "para gönder",
    "havale yap",
    "eft yap",
    "transferi onayla",
    "kaufen",
    "bezahlen",
    "bestellen",
    "buchen",
    "spenden",
    "überweisen",
    "geld senden",
)
# Send verbs. An English verb leads its label ("Send message", but not
# "Create post" or "Tweet analytics"); a Turkish or German verb ends it
# ("Mesaj gönder", "Nachricht senden").
SEND_LEADING_VERBS = ("send", "reply", "publish", "post", "tweet", "retweet", "repost")
SEND_TRAILING_VERBS = (
    "gönder",
    "yolla",
    "yanıtla",
    "cevapla",
    "yayınla",
    "senden",
    "absenden",
    "antworten",
    "veröffentlichen",
    "posten",
    "twittern",
)
# After these words a leading send verb is a noun: "Post settings",
# "Tweet analytics" and "Publish date" open a page and send nothing.
SEND_NOUN_TOKENS = frozenset(
    {
        "settings",
        "options",
        "analytics",
        "insights",
        "stats",
        "statistics",
        "date",
        "time",
        "history",
        "details",
        "preview",
        "title",
        "type",
        "status",
        "visibility",
        "privacy",
    }
)
# Sending a login or verification code goes to the owner, not to a person.
SEND_EXEMPT_TOKENS = frozenset(
    {"code", "otp", "verification", "kod", "kodu", "doğrulama", "dogrulama", "bestätigungscode"}
)
# Words that commit a form, a signature or a consent without saying what
# it is. They count as send only in a form with a non-search field or in
# a messaging app or page, and as a setting change in System Settings.
GENERIC_COMMIT_PHRASES = (
    "confirm",
    "submit",
    "sign",
    "onayla",
    "imzala",
    "bestätigen",
    "einreichen",
    "unterschreiben",
    "unterzeichnen",
    "signieren",
)
# "Sign in" / "Sign up" open or close a session; they sign nothing.
GENERIC_COMMIT_EXEMPT_PHRASES = ("sign in", "sign up", "sign out", "sign on")
# Cookie and consent banners confirm a choice about this site only.
GENERIC_COMMIT_EXEMPT_TOKENS = frozenset(
    {
        "choice",
        "choices",
        "selection",
        "cookie",
        "cookies",
        "consent",
        "auswahl",
        "tercih",
        "tercihler",
        "tercihleri",
        "tercihlerimi",
        "çerez",
        "çerezler",
        "çerezleri",
    }
)
# Labels already decided harmless elsewhere, so the form judge does not
# ask about them inside a form either: subscribing pays nothing, signing
# in opens a session, continuing only moves through the form, and
# adding to a cart is undone in the cart. Anything else unreadable in a
# content form asks (gate/judge.py).
SAFE_FORM_PHRASES = (
    "subscribe",
    "abone ol",
    "abonnieren",
    "sign in",
    "sign up",
    "sign out",
    "log in",
    "log out",
    "login",
    "logout",
    "search",
    "ara",
    "suchen",
    "continue",
    "devam et",
    "weiter",
    "next",
    "ileri",
    "previous",
    "add to cart",
    "sepete ekle",
    "in den warenkorb",
    "confirm you are human",
)
# Labels that only open a file chooser or stage a file in the form:
# opening the chooser sends nothing, and the upload itself has its own
# gate, so these stay harmless inside a content form too (task 344).
# The judge still asks when the same label also carries a commit word
# ("Upload and send"), so this list alone never clears a send.
ATTACH_FORM_PHRASES = (
    "attachment",
    "attachments",
    "attach",
    "upload",
    "add file",
    "add files",
    "ekle",
    "dosya ekle",
    "dosya yükle",
    "anhang",
    "anhängen",
    "datei anhängen",
    "hochladen",
)
# Folded tokens that mark a form field as a search box, not content.
SEARCH_FIELD_TOKENS = frozenset(
    {"q", "query", "search", "searchbox", "keyword", "keywords", "ara", "arama", "suche", "suchen"}
)
# Link names that contain a payment or send word but only navigate or
# choose: "Pay with PayPal" / "PayPal ile öde" picks a provider whose
# own confirmation follows, and a "Send feedback" / "Geri bildirim
# gönder" or "Reply" link opens the form whose button does the sending. These
# exempt a link (never a button) from the phrases above.
PAYMENT_LINK_NAVIGATION_PHRASES = ("pay with", "ile öde")
SEND_LINK_NAVIGATION_PHRASES = (
    "send feedback",
    "geri bildirim gönder",
    "geri bildirim yolla",
    "reply",
    "yanıtla",
    "cevapla",
    "antworten",
)
DELETE_PHRASES = (
    "delete",
    "remove",
    "erase",
    "trash",
    "move to trash",
    "cancel order",
    "cancel subscription",
    "clear history",
    "sil",
    "kaldır",
    "çöp kutusuna taşı",
    "siparişi iptal et",
    "aboneliği iptal et",
    "geçmişi temizle",
    "löschen",
    "entfernen",
    "in den papierkorb",
)
# Removing a search filter deletes nothing.
DELETE_EXEMPT_TOKENS = frozenset({"filter", "filters", "filtre", "filtreyi", "filtreleri"})
SETTINGS_PHRASES = (
    "allow",
    "turn on",
    "turn off",
    "enable",
    "disable",
    "apply",
    "save changes",
    "izin ver",
    "aç",
    "kapat",
    "etkinleştir",
    "devre dışı bırak",
    "uygula",
    "değişiklikleri kaydet",
)

# Apps where a send button or Return sends a message or mail to a person.
MESSAGE_APP_BUNDLE_IDS = frozenset(
    {
        "com.apple.mail",
        "com.apple.mobilesms",
        "net.whatsapp.whatsapp",
        "org.telegram.desktop",
        "ru.keepcoder.telegram",
        "com.tinyspeck.slackmacgap",
        "org.whispersystems.signal-desktop",
        "com.hnc.discord",
        "com.microsoft.teams2",
        "com.microsoft.outlook",
        "com.facebook.archon",
    }
)
# Web apps where Return in the compose box sends. A host matches a domain
# here or any subdomain of it ("messenger.com" covers www.messenger.com).
MESSAGE_DOMAINS = (
    "web.whatsapp.com",
    "web.telegram.org",
    "mail.google.com",
    "outlook.live.com",
    "outlook.office.com",
    "outlook.office365.com",
    "slack.com",
    "chat.google.com",
    "discord.com",
    "messenger.com",
    "teams.microsoft.com",
    "teams.live.com",
)
# Sites where only one section is a messenger: (domain, path prefix).
MESSAGE_SECTIONS = (
    ("linkedin.com", "/messaging"),
    ("x.com", "/messages"),
    ("twitter.com", "/messages"),
    ("facebook.com", "/messages"),
    ("instagram.com", "/direct"),
)
# Running code can change anything on the Mac, so it counts as a
# system-settings change. In a terminal, Return runs the command line.
TERMINAL_BUNDLE_IDS = frozenset(
    {
        "com.apple.terminal",
        "com.googlecode.iterm2",
        "dev.warp.warp-stable",
        "com.mitchellh.ghostty",
        "net.kovidgoyal.kitty",
        "org.alacritty",
        "com.github.wez.wezterm",
    }
)
# In a script app, Return only edits or searches; Run or Cmd+R runs.
SCRIPT_APP_BUNDLE_IDS = frozenset(
    {"com.apple.scripteditor2", "com.apple.shortcuts", "com.apple.automator"}
)
# Code editors, where an instant chord could run or edit code unseen
# (task 691): no instant step lands in one, a terminal or a script app.
CODE_EDITOR_BUNDLE_IDS = frozenset(
    {
        "com.microsoft.vscode",
        "com.microsoft.vscodeinsiders",
        "com.todesktop.230313mzl4w4u92",
        "dev.zed.zed",
        "com.apple.dt.xcode",
        "com.sublimetext.4",
        "com.macromates.textmate",
        "com.panic.nova",
    }
)
#: Every bundle an instant command refuses, case-folded for comparison.
INSTANT_REFUSED_BUNDLE_IDS = frozenset(
    bundle.casefold()
    for bundle in TERMINAL_BUNDLE_IDS | SCRIPT_APP_BUNDLE_IDS | CODE_EDITOR_BUNDLE_IDS
)
RUN_PHRASES = ("run", "run script", "run shortcut", "çalıştır", "ausführen")
# Run words count only on these roles: a Terminal tab titled "npm run
# dev" runs nothing.
RUN_ROLES = frozenset({"button", "menuitem"})
# Folded modifier names of a Cmd+R chord, which runs in script apps.
RUN_KEY_MODIFIERS = frozenset({"cmd", "command", "meta"})
SETTINGS_BUNDLE_IDS = frozenset({"com.apple.systempreferences", "com.apple.systemsettings"})

# Autocomplete tokens that only appear on payment forms.
PAYMENT_AUTOCOMPLETE = frozenset(
    {"cc-number", "cc-csc", "cc-exp", "cc-exp-month", "cc-exp-year", "cc-type"}
)
PAYMENT_FIELD_TYPES = frozenset({"ccnumber", "cccsc", "ccexp"})
# Compact (letters and digits only, ASCII-folded) field-name fragments
# that identify card, CVC or IBAN inputs in English and Turkish.
PAYMENT_FIELD_FRAGMENTS = (
    "cardnumber",
    "ccnumber",
    "creditcard",
    "debitcard",
    "kartnumarasi",
    "kredikarti",
    "cvc",
    "cvv",
    "securitycode",
    "guvenlikkodu",
    "iban",
)

# Buttons on a checkout page that edit the order instead of paying.
CHECKOUT_EDIT_PHRASES = (
    "apply coupon",
    "apply promo",
    "coupon",
    "promo code",
    "kupon",
    "indirim kodu",
    "edit",
    "düzenle",
    "change address",
    "adresi değiştir",
)
CHECKOUT_HOST_LABELS = frozenset({"pay", "payment", "checkout", "odeme"})
CHECKOUT_PATH_SEGMENTS = frozenset(
    {"checkout", "checkouts", "payment", "pay", "billing", "odeme", "place-order", "order-payment"}
)
# Cart pages: an unlabelled button there may buy or remove, never back out.
CART_PATH_SEGMENTS = frozenset(
    {"cart", "basket", "bag", "shopping-cart", "sepet", "sepetim", "warenkorb"}
)
# Folded path tokens of subscription pages, where "Cancel" may cancel it.
SUBSCRIPTION_PATH_TOKENS = frozenset(
    {
        "subscription",
        "subscriptions",
        "membership",
        "memberships",
        "cancelplan",
        "abonelik",
        "aboneligi",
        "abonelikler",
        "uyelik",
        "uyeligi",
        "abonnement",
        "abonnements",
        "abo",
        "mitgliedschaft",
    }
)
