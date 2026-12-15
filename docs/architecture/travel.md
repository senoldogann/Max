# Max architecture: travel

- **`flight_search` (task 616):** flight quotes from Kiwi.com's public MCP
  (`https://mcp.kiwi.com`, the read-only `search-flight` method), one way or return, 1 to 9
  adults, economy to first, optional checked bags per adult, prices in an ISO currency code.
  The provider answer is validated at the edge (`maxd/travel/kiwi.py`): only offers whose
  outbound leg (and inbound leg on a return trip) starts and ends at the asked airports on the
  asked dates, with enough checked bags, and whose booking link is HTTPS on `kiwi.com` or
  `www.kiwi.com` are kept, sorted by price. A booking link that is not such a link (or carries
  whitespace, a control, DEL, a backslash or a format character such as a bidi override)
  fails the whole answer as schema drift rather than dropping that one offer. Schema drift,
  a different currency, an MCP error, an HTTP status, a redirect, a frame the MCP client
  cannot parse or an answer over the size cap is a short tool error, never a guess; the
  provider's raw words stay out of the message and the log (`maxd/travel/kiwi_http.py` maps
  the MCP client's nested task-group errors, and the SDK's client logger is held to critical
  lines). Log lines name only error types, codes, statuses and drifted field paths, never the
  route. The MCP client uses `httpx` with redirects off, the environment's proxies ignored,
  identity encoding and a 2 MB cap on every response body (a larger declared length is
  refused before reading, a compressed body is refused); an 8 s HTTP/read budget per
  request, and one 12 s budget for the whole search, the one retry (0.5 s backoff) for a pure
  transport failure included. A read timeout, a refused MCP call or an HTTP status is not
  retried, and a timeout is reported as such, not as a refusal.
  The call passes the approval gate as web browsing (a Block refuses it, Ask asks naming only
  the endpoint host, a Block set mid-run refuses the next search). The run's
  `UntrustedContentHook` is awaited before the result returns, and a failed mark withholds
  it; the same `web_content` fence carries the quotes, and `flight_search` is a taint source
  (`maxd.agent.taint_sources`). A tool step, and the approval step of an Ask, record the
  target `mcp.kiwi.com`; the route, the dates and the party never enter a tool step, an
  approval card or an approval summary. The result cards show the airports and local
  departure times by design (below). `flight_search` is read-only for a cut-off run's
  retry (`maxd.agent.tool_effect`).
- **Result cards:** up to five quotes join the reply as the existing `cards` item
  (`rich_items.cards_item`), the one `present_items` uses, so Mac and iPhone draw them with
  no new wire type: the title names the airports and local departure time of each leg, the
  subtitle names Kiwi.com and the bags, the price shows the currency, and a tap opens the
  quote's Kiwi.com link in the system browser. With no matching offers the tool says so
  with no cards and no taint mark. The tool is deferred behind Claude's `ToolSearch` lookup
  like `web_fetch`. Not built: booking, price alerts, hotel or car search.
