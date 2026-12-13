# Tommy Tints Bot mascot integration

Approved visual reference: Option 1, Tommy Tints Bot Concept Board, supplied by the owner 18 November 2026. Standalone transparent recreation keeps the cap, branded hoodie, chrome/black head, white smiling eyes, red trim/headphones and thumbs-up pose. All four optimised WebP variants derive from one image. Company logo and install icons unchanged.

Customer welcome is dismissible with a local preference only (no chat/customer data). Launcher stays outside the hidden intake steps; nonmodal conversation panel supports Escape, visible labels, keyboard focus, small screens and safe areas. One entrance tilt/reveal; no continuous animations. Anatomical waving, natural blinking and processing/reaction animations are deferred rather than faked on a static image.

The customer conversation offers rule-based help with the public services listed in Bookings, with manual handoff to the quote or time-request form and an email fallback. Questions are processed only in the browser, never stored or transmitted, and aren’t included in the enquiry form. No prices, availability, order data, appointments, photo assessment, or payments are provided. Users can still go straight to the existing forms.

Private HQ uses the small mascot next to its existing authenticated assistant. It is not exposed publicly. A generative public assistant would be a separate project with its own vetted public context, privacy notice, abuse protections, spend limit, and no private record tools or history.

Checks: run `node --test tests/test_customer_bot_replies.cjs` and `python -m unittest discover -s tests -p test_bot_mascot.py`. For the optional 390px browser check, start a local app on port 18397 with synthetic, workspace-local HQ storage and public intake disabled, then run `node tests/check_customer_bot_browser.cjs` with Playwright Core and Chromium installed (`PLAYWRIGHT_CORE_PATH` and `CHROMIUM_BIN` may point at existing installations). The browser check refuses non-loopback hosts.
