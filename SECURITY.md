# Reporting a security problem

Use the repository's **Security → Report a vulnerability** option when available. If it is unavailable, open an issue asking the maintainer to arrange private contact. Do not include sensitive details in the issue.

Please use synthetic inputs and describe the affected version and impact. Never attach a full profile, token, subscription URL, controller dump, private address list or unfiltered log. Local diagnostic reports can also contain sensitive data.

The profile extension is intended for a single profile. It has no downloads, network calls or credential store. Review any script before adding it to a client. Only test on a copy of your configuration. The desktop app reads local status, and its service listens on loopback. Network checks contact external sites. Inspect the release checksum before using downloaded artifacts.
