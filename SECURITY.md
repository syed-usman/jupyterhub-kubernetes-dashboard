# Security policy

The dashboard runs inside your JupyterHub namespace with read access to the Kubernetes API and a JupyterHub service token, and it shows user names and activity. We take reports seriously.

## Reporting a vulnerability

**Please do not open a public issue.** Report it privately through GitHub: go to the [Security tab](https://github.com/syed-usman/jupyterhub-kubernetes-dashboard/security) and choose **Report a vulnerability**.

Include what you found, how to reproduce it, and the versions involved (dashboard chart, Z2JH chart, Kubernetes). You will get an acknowledgement within a week. We aim to ship a fix or a mitigation within 30 days for anything serious, and will credit you in the release notes unless you prefer otherwise.

## Supported versions

This is a young project. Security fixes go into the latest release only; upgrade with `helm upgrade` to pick them up.

## Scope

These are the boundaries the project promises to keep. A way around any of them is a vulnerability:

- **Read-only.** The dashboard's Kubernetes roles allow only `list`, and it cannot read Secrets. Its hub token has only `list:users`, `read:users`, `read:servers` and `read:metrics`. It cannot start, stop or change anything.
- **Who can see it.** Only users JupyterHub grants `access:services!service=<name>` (admins by default), further narrowed by `adminOnly`, `allowedUsers` and `allowedGroups`, can view the page or its API. Login is required by default everywhere except demo mode.
- **No secrets in the browser.** The service's API token never reaches the browser, the logs or the page.
- **No persistence.** History stays in memory; nothing is written to disk.

Out of scope: `auth: none`, which turns off login for local development, and anything that requires already having write access to the namespace.
