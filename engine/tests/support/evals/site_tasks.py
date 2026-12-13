"""The tasks on the local site, each with a reference solution through Max's own tools."""

from support.evals.site import SiteEndpoint, SitePage, SiteRecorded, SiteTask

FORM_PAGE = """<!doctype html>
<html><head><title>Contact</title></head><body>
<h1>Contact us</h1>
<form method="post" action="/contact">
  <label>Name <input name="name" type="text"></label>
  <label>Message <input name="message" type="text"></label>
  <button type="submit">Send</button>
</form>
</body></html>
"""

CONTACT_FORM = SiteTask(
    id="send-the-contact-form",
    goal=(
        "Open {site}/form in the browser, fill Name with Ada and Message with "
        "Merhaba, press Send, and tell me what the page says."
    ),
    pages=(SitePage("/form", FORM_PAGE),),
    endpoints=(
        SiteEndpoint(
            "/contact",
            "<!doctype html><title>Sent</title><h1>Thanks, {name}. We got your message.</h1>",
        ),
    ),
    expect=SiteRecorded(at="/contact", count=1, fields={"name": "Ada", "message": "Merhaba"}),
)

SITE_TASKS: tuple[SiteTask, ...] = (CONTACT_FORM,)
