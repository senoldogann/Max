"""Words, roles, apps and hosts the risk classifier matches on.

Phrases are written in natural Turkish and English; the classifier folds
them (and element names) to lowercase ASCII before matching, so "ÖDE",
"Öde" and "Ode" are the same phrase.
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
    }
)
TYPING_ACTIONS = frozenset({"type", "fill", "set value", "setvalue"})
SUBMIT_ACTIONS = frozenset({"submit", "press enter", "pressenter", "enter"})
SUBMIT_KEYS = frozenset({"enter", "return"})
SETTINGS_CHANGE_ACTIONS = frozenset({"toggle", "set value", "setvalue", "select"})

# Roles that cannot commit anything by themselves. "link" is not here:
# a link styled as a button can pay or send, so the classifier checks
# link names against the payment and send phrases (and only those).
PASSIVE_ROLES = frozenset(
    {
        "heading",
        "text",
        "statictext",
        "paragraph",
        "img",
        "image",
        "searchbox",
        "textbox",
        "combobox",
        "listbox",
        "tab",
    }
)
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

# Full element names that only back out of a flow.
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
)
SEND_PHRASES = (
    "send",
    "gönder",
    "yolla",
)
# Sending a login or verification code goes to the owner, not to a person.
SEND_EXEMPT_TOKENS = frozenset(
    {"code", "otp", "verification", "kod", "kodu", "doğrulama", "dogrulama"}
)
# Link names that contain a payment or send word but only navigate or
# choose: "Pay with PayPal" / "PayPal ile öde" picks a provider whose
# own confirmation follows, and a "Send feedback" / "Geri bildirim
# gönder" link opens the form whose button does the sending. These
# exempt a link (never a button) from the phrases above.
PAYMENT_LINK_NAVIGATION_PHRASES = ("pay with", "ile öde")
SEND_LINK_NAVIGATION_PHRASES = (
    "send feedback",
    "geri bildirim gönder",
    "geri bildirim yolla",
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
    }
)
# Web apps where Return in the compose box sends.
MESSAGE_HOSTS = frozenset(
    {
        "web.whatsapp.com",
        "web.telegram.org",
        "mail.google.com",
        "outlook.live.com",
        "outlook.office.com",
        "outlook.office365.com",
        "app.slack.com",
        "discord.com",
        "www.messenger.com",
        "teams.microsoft.com",
    }
)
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
