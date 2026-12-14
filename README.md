# Origin Auto · Origin Net Doctor

A two-route **Clash Verge Rev profile extension** and an optional macOS menu bar companion. The extension keeps your current selector and adds one choice, `Origin Auto`. Choose it to use two existing nodes with automatic failover. No account, remote conversion service or separate background script is required.

[简体中文](docs/start.md) · [Download script](https://github.com/Furinasd/origin-net-doctor/releases/latest/download/origin-auto.js) · [Verification](docs/release-0.5.0.md) · [Releases](https://github.com/Furinasd/origin-net-doctor/releases) · [Apache-2.0](LICENSE)

![Origin desktop preview with synthetic samples](docs/preview.png)

## Install the extension

1. Keep the original profile and make a local copy. Choose two **existing, distinct node names** and one existing manual selector with an explicit proxy list. Provider-only or dynamically filtered selectors are not supported.
2. Open [origin-auto.js](plugin/origin-auto.js). Set `primary`, `secondary` and `selector` at the top. Use names only. Alternatively, generate the script in the companion under **更多 → 接入双线路**.
3. Put the script in the copy’s [per-profile extension](https://www.clashverge.dev/guide/script.html). Avoid overwriting existing scripts. Activate the copy and select **Origin Auto** in the chosen selector. Check a new connection from an app you use.
4. To roll back, choose the original profile or previous selector value. The extension does not change system settings or download a subscription.

The client reapplies the script to the profile supplied to it. The two nodes must still exist under the configured names when the profile changes. Updating a separate local copy does not happen automatically when a remote profile refreshes. For subscription updates, apply the reviewed extension to that subscription after testing the copy. The script rejects missing names, conflicting groups and built-in direct routes.

## How it works

Mihomo checks the same pair against two HTTPS 204 endpoints. The inner fallback group, `Origin Check`, uses Cloudflare. The outer group, `Origin Auto`, checks that group and the two individual nodes using Google. If every outer check fails, the first member is the independent inner group. It can still choose a reachable route. See [the isolated experiment](resilience/README.md).

The two groups use only the configured pair. Neither adds DIRECT. The first reachable route in the inner group is preferred when its outer check passes. Different probe results may keep the backup active. Existing connections can still break. Two routes sharing a server or ISP can fail together. A selected name by itself does not establish connectivity.

## Optional desktop companion

The Apple Silicon build reads the current user's Clash Verge service socket. Check the menu bar for route status, enable notifications there, or open the window to check two websites. Close the window to keep observing, quit with ⌘Q to stop. The native client continues switching independently. The companion does not install a startup task.

Notifications are opt-in and require macOS permission. An existing notification helper suppresses duplicate alerts. The first sample is silent. Two consecutive changed samples are required. Switch history is kept in memory for the current session. The advanced workbench stores diagnostic records locally and supports baseline comparison and isolated experiments. Treat exported reports as private.

Mac packages use ad-hoc signing and are not Apple-notarized. Other desktop platforms have not been verified. The extension is independent of the Mac build.

## Development

Check the script download against its matching SHA-256 file with `shasum -a 256 -c origin-auto.js.sha256` before editing it.

Use Python 3.12, Node 24, pnpm and Xcode command line tools on Apple Silicon. Frontend assets are built locally.

```sh
node plugin/test.cjs
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.lock -r desktop/requirements-build.txt
.venv/bin/python -m pip install -e '.[dev]'
(cd frontend && pnpm install --frozen-lockfile && pnpm build)
.venv/bin/python -m pytest
.venv/bin/python -B resilience/test_dual.py -v
.venv/bin/ond ui --open-browser
```

For the real failover test, follow [the loopback guide](resilience/README.md). Build a local package with `.venv/bin/python desktop/build.py` followed by `.venv/bin/python desktop/package.py`. Compare the downloaded ZIP with its matching SHA-256 file using `shasum -a 256 -c *.zip.sha256`.

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Local API](docs/ui-contract.md) · [License](LICENSE)
