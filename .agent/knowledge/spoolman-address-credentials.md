# A Spoolman address with user:password

Some users put Spoolman behind a reverse proxy with HTTP Basic auth and enter `http(s)://user:password@host` as the address.

- **REST client** (`spoolman.py`): sends the user and password as an `Authorization: Basic` header; messages and logs show the address through `redact_url`.
- **Spoolman tab** (`pages.py`): OrcaSlicer's Pages host loads the plugin's HTML with `wxWebView::SetPage` and a base URL of its own (`WebPanel::load_page_html` in `src/slic3r/GUI/WebPanel.cpp`), so Spoolman runs in a cross-origin iframe. Chromium (WebView2 on Windows) blocks subframe loads whose URL carries embedded credentials, and the credentials would sit in the page source. The tab therefore loads the address without them and shows a one-line note: sign in if the server asks, or open Spoolman in a browser. The settings window still shows the full address, because the user edits it there.
- **Basic auth over plain `http://`** sends the password in clear text. The plugin adds no warning: the user typed the scheme, the plugin cannot upgrade it, a log line is seen by nobody, and a dialog would nag LAN setups that chose this on purpose. HTTPS is the user's fix.
- **A login that isn't percent-encoded is refused** (`split_address` in `spoolman.py`): an unescaped `/`, `?` or `#` in the password ends the host there, so part of the login would be taken for the host, and Python's own errors (bad port, invalid netloc) quote it. Any `@` after the host is therefore an error that names the characters to encode and never quotes the address. The cost: an address whose path really holds an `@` must write it as `%40`.
- **IPv6 without a port**: `http.client` takes the last group of a bare IPv6 host for the port, so the client always passes the port.
