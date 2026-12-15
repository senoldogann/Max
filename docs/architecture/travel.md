# Max architecture: travel

- **`flight_search` (task 616):** flight quotes from Kiwi.com's public MCP
  (`https://mcp.kiwi.com`, the read-only `search-flight` method), one way or return, 1 to 9
  adults, economy to first, optional checked bags per adult, prices in an ISO currency code.
  The provider answer is validated at the edge (`maxd/travel/kiwi.py`): only offers whose
  outbound leg (and inbound leg on a return trip) starts and ends at the asked airports on the
  asked dates, with enough checked bags, and whose booking link is HTTPS on `kiwi.com` or
  `www.kiwi.com` are kept, sorted by price. Schema drift, a different currency or an MCP
  error is a short tool error, never a guess; the provider's raw words stay out of the
  message. The MCP client uses `httpx` with redirects off and the environment's proxies
  ignored, an 8 s HTTP/read budget inside a 12 s call budget, and one retry (0.5 s backoff)
  for a pure transport failure; a refused MCP call or HTTP status is not retried.
  The call passes the approval gate as web browsing (a Block refuses it, Ask asks naming only
  the endpoint host, a Block set mid-run refuses the next search). The run's
  `UntrustedContentHook` is awaited before the result returns, and a failed mark withholds
  it; the same `web_content` fence carries the quotes, and `flight_search` is a taint source
  (`maxd.agent.taint_sources`). A tool step records `web_search` with the target
  `mcp.kiwi.com`; the route, the dates and the party never enter a step, a card or an
  approval summary.
- **Result cards:** up to five quotes join the reply as the existing `cards` item
  (`rich_items.cards_item`), the one `present_items` uses, so Mac and iPhone draw them with
  no new wire type: the title names the airports and local departure time of each leg, the
  subtitle names Kiwi.com and the bags, the price shows the currency, and a tap opens the
  quote's Kiwi.com link in the system browser. With no matching offers the tool says so
  with no cards and no taint mark. The tool is deferred behind Claude's `ToolSearch` lookup
  like `web_fetch`. Not built: booking, price alerts, hotel or car search.
