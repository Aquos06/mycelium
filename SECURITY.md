# Security

mycelium is a one-person hobby and research project. It is a system that **writes, verifies and runs its own
code**, and it holds a record of what you do. Read this page before you run it anywhere other people can reach.

## Reporting a problem

Please report a vulnerability privately, through
[**Report a vulnerability**](https://github.com/Aquos06/mycelium/security/advisories/new) on this repository's
Security tab. Do not open a public issue for it.

Say what you did, what happened and what you expected, with the commit you were on. There is no bounty and no
promised response time; reports are handled on a best-effort basis, and credited in the fix unless you ask not to be.

Only the `dev` branch gets fixes. There are no supported releases yet.

## What it is built to withstand

| Threat | What stands in the way |
|---|---|
| A grown module misbehaves | It runs on an internal network with no internet, with its own volume and a memory and CPU limit. Its bus login cannot send any `rpc.*` request, and the SDK refuses any subject its manifest does not declare. |
| The builder writes bad or hostile code | The builder never runs what it writes and holds no model keys. The supervisor runs the tests in a sealed container: no network, no environment, all capabilities dropped, read-only filesystem. |
| A module wants to act on the world | `permissions.actuation` modules do not deploy until you list them in `APPROVED_ACTUATORS`. |
| Someone on your network opens the app | Every port is bound to `127.0.0.1`. The web gateway refuses to start without `WEB_TOKEN`, and checks the request's origin. |
| A fresh clone runs on default passwords | There are none: `make env` generates every secret, compose refuses an unset `POSTGRES_PASSWORD` or `NATS_CORE_PASSWORD`, and every service refuses the `change-me` placeholder as the bus password. |

## What it is not built for

- **The open internet.** There is one shared login token, no accounts, no rate limiting and no audit of who did
  what. Do not port-forward it. To reach it from outside, put it behind a private network (Tailscale, WireGuard) or
  an authenticating proxy, and expose only the webhook paths that must be public.
- **More than one user.** Whoever has the token can chat with Main, read memory, type model keys and start builds.
- **Hostile people on the same machine.** Anyone who can read `.env` or talk to the Docker socket owns the stack.
  The supervisor mounts the Docker socket, which is root on the host by another name.

## Known limitations

These are open, and fixes are welcome.

- **Deployed modules are less locked down than the containers their tests ran in.** A running module keeps
  Docker's default capabilities and a writable root filesystem.
- **Coding agents run with internet access and a model key.** They are on Docker's default bridge network, so an
  agent that is misled by what it reads can reach other devices on your LAN and could leak the key it was given.
  Use a key with a spending cap.
- **Connector sign-ins are stored unencrypted unless `CONNECTORS_SECRET` is set.** `make env` sets it; an `.env`
  written by hand may not.
- **The embedding servers in `infra/embed/` have no login** and listen on every interface of the machine they run
  on. Keep them on a network you trust.
- **`WEB_ALLOW_OPEN=true` turns the login off.** It exists for a throwaway stack, such as the one CI starts.

## Running it safely

1. Create `.env` with `make env`, and keep it out of git (it is in `.gitignore`).
2. Leave the ports on `127.0.0.1`. Reach the app from other devices over a private network, not a public address.
3. Give the stack its own model key, with a monthly limit.
4. Read a module's manifest before you add it to `APPROVED_ACTUATORS` or grant it `permissions.network`.
5. If you run the CD workflow on a self-hosted runner in a public repository, require approval for workflow runs
   from all outside contributors first. A fork's pull request can otherwise run its own code on your machine.
