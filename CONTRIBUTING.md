# Contributing

Origin has two independently usable parts. The profile extension belongs in `plugin/`. The optional macOS companion uses `desktop/`, `frontend/` and the Python package under `src/`.

For a bug report include your app and core versions, whether selection was automatic or pinned, and the expected and observed state. Supply **synthetic** examples only. Do not upload profiles, subscription links, controller responses, IP addresses, credentials or unfiltered logs. Report sensitive issues using the procedure in [SECURITY.md](SECURITY.md).

Start a branch from main. Test the exact code you changed. Document any change to routing, privacy, notification behavior or supported clients in the pull request. Keep new profile behavior scoped to the configured group and preserve unrelated routes. The desktop reader has no permission to change an existing controller.

Run the [build and test commands](README.md#development) before requesting review. If routing changes, also run the isolated [Mihomo integration test](resilience/README.md). State which checks you ran and which you could not run. Contributors license their contributions under Apache-2.0.
