# Max architecture: agent and approvals: `web_fetch`

Part of [Max architecture: agent and approvals](../agent.md).

- **`web_fetch` (task 325):** Max's own read-only fetch, for a page, a PDF or a text file whose text is
  all that is wanted. It reaches public http and https addresses only, on ports 80 and 443, follows at most
  3 redirects, and allows 15 s for one hop and 30 s for the whole call. The body is read raw and decoded here:
  one gzip or deflate layer at most, 5 MB decoded (a longer body is cut, not refused). Every hop is checked
  before a byte is sent, and the socket connects to the address that was checked, never to a name a resolver
  could answer again; the local network, this Mac and site-local IPv6 are refused. A PDF is read by a separate
  worker process: 250 pages, 200,000 characters and 20 s, and the tool waits up to 30 s for it. The page's
  text, its title and its final address reach the model inside the same `web_content` fence the browser tools
  use, so one prompt rule covers both. Two limits stay: the wire bytes of a response are not capped (only the
  deadlines bound them), and the PDF worker's memory is not capped.
