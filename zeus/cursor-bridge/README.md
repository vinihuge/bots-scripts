# Cursor usage bridge — review-only prototype (NOT installed)

Chrome MV3 extension + macOS native-messaging host. **Not installed or connected to `quota-report.py` / `/llm-limits`; no live authenticated Cursor request has been verified.** This is not account attestation: a human must confirm the account in each of Profile 2/3/4. No local HTTP server.

## Data and refresh contract

The worker performs only a credentialed GET to `https://cursor.com/api/usage-summary`, with redirects forbidden. It emits only `{used,limit,reset,plan,collectedAt}` to the native host, which validates the shape, bounds and timestamp. The included-plan `used/limit` is not on-demand usage or a verified UI percentage. The response body, account identity and browser cookies are not exported. A profile-local capability persists in `chrome.storage.local` (not sync); it is **a local secret**, not a Cursor/browser login credential. The native host keeps only its SHA-256 digest in a mode-0600 state file under `~/.hermes/profiles/zeus/cache/cursor-bridge/` (directory 0700). The pairing code expires after 10 minutes; the resulting capability has no time-based expiry and remains valid until revoked/reissued. Legacy one-hour pairings are accepted by digest but no longer expire on the host; older `chrome.storage.session` clients must re-pair after the new extension is loaded.

`python3 bridge.py refresh` starts a fresh generation, clears all three old meters and waits at most 45 seconds for a matching response from each profile. The worker checks the native pending generation on each 30-second Chrome alarm and when the popup fetches; it then GETs and returns the generation with the sanitized reading. A response from an older generation cannot satisfy this request. Results are JSON by profile, with `null` for unresponsive/closed Chrome profiles; successful entries include `collectedAt`. The timer starts when the CLI request is made, not when Chrome performs the GET: describe the result as **collected at**, never as an instantaneous reading. Chrome alarms can be delayed when Chrome is closed/suspended, and the worker restores a missing alarm when it starts; the 45-second bound is not a delivery guarantee. `refresh 0` is useful for offline fixture tests; optional timeout must be 0–45 seconds. Concurrent refresh commands supersede earlier generations, so do not run multiple consumers concurrently.

`python3 bridge.py read` is a separate best-effort cache read, suppressing entries older than five minutes; it is **not** a synchronous fetch and must never be labeled as one. The periodic alarm can update cache outside CLI requests. A failed on-demand fetch remains `null` rather than falling back to an old reading. A reset date is only emitted for a current billing cycle.

## Review and physical setup (requires user approval; do not automate here)

1. Review the files and Chrome [native messaging](https://developer.chrome.com/docs/extensions/develop/concepts/native-messaging) / [manifest key](https://developer.chrome.com/docs/extensions/reference/manifest/key) contracts. The unpacked extension public key pins ID `jdahjkaefcnbokomojlachaamccfkimj`; the host manifest pins this origin and absolute executable path. This is not a signed store release.
2. With approval, register `local.cursor_usage_meter.json` under `~/Library/Application Support/Google/Chrome/NativeMessagingHosts/` after confirming `bridge.py` is executable and the absolute path matches. Load the `extension/` folder unpacked in each approved Chrome profile separately; never in other profiles. Verify host permission and extension ID.
3. In each profile confirm the logged-in Cursor account and label, then run `python3 bridge.py issue 'Profile 2'` locally (similarly Profile 3/4) and paste its one-time code in that profile's popup. Do not share codes through chat/Slack. `issue` intentionally revokes that label's previous capability, cache and pending request. Do not print or save the persistent capability.
4. Compare each profile's plan, cycle and included usage with its dashboard, and perform a second authenticated GET per profile before claiming coverage. Neither mocked tests nor cache contents prove authenticated access or account mapping.

## Revoke and re-pair

`python3 bridge.py revoke 'Profile 2'` immediately invalidates the host-side digest, code, cached meter and pending request for that label. Use **Forget local pairing** in that Chrome profile to clear its local capability; host-side revoke is the security-critical step. To re-pair, run `issue` and paste the new code in the verified profile. Chrome profile removal/extension storage clearing also requires a new code. A compromised local user or extension can forge data; the native protocol itself cannot attest Chrome account identity.

## Integration boundary

A future `quota-report.py` consumer can run `python3 <this-dir>/bridge.py refresh` with a subprocess timeout slightly above 45 seconds, parse the exact three profile keys, use only non-null results and show their `collectedAt`; calculate `100*used/limit` as `uso incluído / limite incluído`. Render `não li` for null/error, never old cache as fresh. Production integration intentionally remains untouched until the three real profiles are physically verified.

## Security and tests

Native input is capped at 16 KiB, framed stdout contains only protocol responses, and the executable checks the pinned extension origin. State writes are atomic and locked. No cookies API, content scripts, response logging, or local HTTP listener. The local capability is returned to the extension only over native messaging during pairing; never log it or expose Chrome local storage to unrelated extensions. Local processes running as this user can access/forge state. Tests run only in isolated temporary HOME/state and mocked JS transport:

`python3 -m unittest -v test_bridge.py && node test_worker.cjs && node --check extension/worker.js && node --check extension/popup.js`
