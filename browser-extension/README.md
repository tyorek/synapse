# Synapse Side Panel and browser control (Chrome/Brave extension)

Version 1.1.2. Manifest V3, unpacked, no build step.

The extension does two things:

1. Side panel: opens the real Synapse chat from the toolbar icon, and can put selected text or page text into the Synapse message box for review.
2. Browser control: lets Synapse itself, from the normal Synapse chat, open tabs and drive them, similar to a browser MCP server but only for the browser.

Default Synapse address: http://127.0.0.1:8770.

## Synapse address and port

The extension talks to the Synapse address saved in the side panel. The default is http://127.0.0.1:8770.

On a shared Windows computer, each Windows account runs its own Synapse. The first account usually uses port 8770. Another account uses a different port, shown by that account's Synapse launcher or in that account's Synapse window address.

To use a different port:

1. Open the side panel.
2. Open Settings.
3. Enter that account's address, for example http://127.0.0.1:8771, and save it.

Pair the extension with the token from the same account's Synapse. Do not point one account's browser at another account's Synapse.

## Use browser control

1. Load or reload the extension (steps below).
2. Open the side panel and paste the pairing token into the Pairing token box, then click Pair. The token is created by that account's Synapse and is readable only by that account:

   - Linux: ~/.local/state/local-qwen-agent/browser-bridge.token
   - Windows: %LOCALAPPDATA%\LocalQwenAgent\browser-bridge.token

   It is not stored in a synced folder. Pairing is checked with Synapse immediately, even when Browser control is off. The box clears only if Synapse accepts the token. Double-click the bridge status later to enter a different token.
3. Turn on Browser control in the panel. It is off by default. While it is off, Synapse's browser tool does nothing and says control is off.
4. In the normal Synapse chat, ask for browser work. Example:

       Use Synapse in the browser: open https://example.com and tell me the main heading.

   Synapse uses one tool, browser, with an action: status, tabs, open, switch, close, navigate, back, forward, reload, read, click, type, select, press, scroll, wait, screenshot.

The toolbar badge shows ON while control is on and connected, and RUN while Synapse is driving. The panel status also says Synapse is driving the browser.

Actions that change the browser (open, navigate, click, type, and similar) follow Synapse's existing approval setting. Read actions (tabs, read, wait, screenshot, status) run directly. Stop in Synapse cancels a browser command that is still waiting.

## Side panel

- Toolbar icon opens the side panel with the Synapse UI.
- Right-click: Put selected text into Synapse, and Put this page's text into Synapse.
- Panel buttons Add selection and Add page.
- Captured text is placed in the message box and is not sent. It is marked as untrusted page content.

## Load it

1. Open chrome://extensions in Chrome, or brave://extensions in Brave.
2. Turn on Developer mode.
3. Load unpacked, or click Reload if it is already loaded, and choose this extension folder.
4. If the browser asks for access to all sites, allow it. Browser control needs that to read and operate pages Synapse is asked to use.

## Permissions

- sidePanel, contextMenus, storage, activeTab, scripting: side panel and the review-before-send capture.
- tabs: list, open, switch, and close tabs for browser control.
- alarms: reconnect the bridge if the extension service worker sleeps.
- declarativeNetRequestWithHostAccess: removes X-Frame-Options only when this extension embeds Synapse, and removes the Origin header only on this extension's own calls to /api/browser/. Both rules are limited to requests started by this extension.
- Host access to all http and https pages, and file pages: browser control has to read and act on whatever page you ask Synapse to use, which can be any site. The extension does not read pages on its own. It acts only when Browser control is on and Synapse sends a command, or when you use a capture menu or button.
- A content script on local Synapse pages only fills the side-panel message box.

No remote code, no telemetry.

## Safety

- The bridge is local only (127.0.0.1 or localhost) and requires the pairing token in the X-Synapse-Token header. Requests without the token, or with a wrong token, are rejected. Requests that carry a website Origin are rejected.
- On Windows, Synapse also rejects requests whose client process belongs to a different Windows account.
- Each Windows account's Synapse has its own token in that account's profile, and drives only the browser paired with that token.
- Synapse also rejects requests whose Origin is chrome-extension://. The extension removes that header only for its own calls to /api/browser/, so Synapse's origin check is not loosened for websites.
- Page text returned to Synapse is wrapped as untrusted page content.
- Password field values are not returned.
- The tool refuses Synapse's own UI at the configured local Synapse address, and browser internal pages such as chrome:// and brave://.
- Browser control does nothing while the panel switch is off.

## Limitations

- The side panel shows Synapse in a frame, so its browser storage is separate from the Synapse app window. Chats are stored by Synapse and are shared, but the current chat can differ.
- Key presses are synthetic page events, so some sites that require trusted input may ignore them.
- Screenshot is saved by Synapse and shown to the model when vision is available.
- file:// pages work only if Allow access to file URLs is enabled for the extension.
