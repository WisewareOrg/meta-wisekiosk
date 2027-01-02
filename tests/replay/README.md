# Replay sets

A replay set is two files under `tests/replay/sets/<name>/`, read by a test that
`@replaying(<set>)` marks ([`__init__.py`](__init__.py)). The mark gives the set's HAR to the `proxy` fixture
([`conftest.py`](../conftest.py)), which answers from it with a mitmdump on the test host ([`proxy.py`](proxy.py)):

```
sets/<name>/
  config.json -- the kiosk config this set is recorded against: public coordinates and park
                 IDs only
  flows.har   -- the recorded network traffic itself, in mitmproxy's own HAR dump format
                 (`hardump`): the responses to the URLs the appliance requests under
                 `config.json`, recorded by fetching them through mitmdump
```

A set carries no expiry. What a recording keeps or drops is decided once, at recording time, by
whoever records it — not refreshed on a schedule and not something a tool recomputes later.

## `cards4-live`

Recorded against `config.json`'s four `themeparks.wiki` park IDs and its `open-meteo.com` weather
location: one weather forecast call, and one `/live` plus one `/schedule` call per park.

This set is recorded while all four configured parks are open.

## Re-recording an existing set by hand

There is no recording command in this layer — mitmproxy's own `mitmdump` is the
whole tool, the version `mise.toml` pins. After a one-time `mise trust` in the checkout, point it at a
scratch HAR path:

```sh
mise exec -- mitmdump --listen-host 127.0.0.1 --listen-port <port> --set hardump=<path>.har
```

mitmproxy writes its CA at `~/.mitmproxy/mitmproxy-ca-cert.pem` on first start.

The URLs to record are the ones the instance itself requested in a run of the set's test, served
and killed alike — after an app change, the failing run. That run's flow file,
`proxy.flows` in the directory the `proxy` fixture makes for the test, under pytest's temporary folder on the
board's agent, holds every one of them, and mitmproxy lists them with full URLs:

```sh
mise exec -- mitmdump -nr <the test's directory>/proxy.flows --flow-detail 2
```

Each flow starts with a `<client>: <METHOD> <URL> HTTP/<version>` line; a served one continues
`[replay] << …`, a killed one `<< Connection killed.`. With the recording `mitmdump` listening,
fetch each distinct URL once, verbatim and in the order it first appears, through it as an
HTTP(S) proxy — `curl -sS --proxy http://127.0.0.1:<port> --cacert
~/.mitmproxy/mitmproxy-ca-cert.pem <url>`. mitmproxy matches a replayed request on method, host,
path and query, so the recorded URLs must stay byte-identical to the ones the instance requested.

Stop `mitmdump` cleanly (`SIGINT`) once every URL has been fetched — the HAR is only written out on
a clean exit. Before committing: `jq '.log.entries | length' <path>.har` must equal the number of
distinct URLs fetched, and the recording must still clear the
[organization guide](https://github.com/WisewareOrg/.github/blob/main/CONTRIBUTING.md#public-repositories)'s public-repository rule — read it before assuming a third-party API's own response headers do.

mitmdump's HAR carries each entry's own `serverIPAddress` and, behind Cloudflare, a `cf-ray`
response header whose suffix names the edge location that served the request — a coarse location of
the host doing the recording, not of the appliance. Drop every entry's `serverIPAddress` field and
every response header whose name starts `cf-` (case-insensitive — `cf-ray`, `cf-cache-status`, and
any other Cloudflare header a future recording picks up) before committing, a one-off edit at
recording time, not a kept script:

```sh
jq '.log.entries[] |= (del(.serverIPAddress) |
    .response.headers |= map(select(.name | ascii_downcase | startswith("cf-") | not)))' \
  raw.har > sets/<name>/flows.har
```
