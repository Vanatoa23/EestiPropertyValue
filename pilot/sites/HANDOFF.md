# Handoff: two files for a private Site

`npm run build` writes the two files that a private Site with invented data would need. **Nothing is deployed, and this document permits no deployment.** Only the owner can permit one, each time anew.

| File | Bytes | SHA-256 |
|---|---|---|
| `dist/server/index.js` | 354396 | `909cdbc0286d48b7631848d156f7ef2d8fee4480b7f69a88c75b925f1df96986` |
| `dist/.openai/hosting.json` | 58 | `8aeb7068a0f24efc07fd7c95006ce71b6d9d2abc137fc41682d27faac09c4c27` |

The adapter has no protection of its own: no sign-in, no access list, no rate limit.

## Checked here

All tests run without network. T6 to T9 use `workerd` 1.20261217.1, the open-source runtime of Cloudflare Workers, on Linux.

| Test | What it shows |
|---|---|
| T1 | 37 of 37 further requests get the exact answer in Node: 7 foreign origins, 12 unknown fields in both tools, 5 orders with exact ties, `"arguments": null`. 200 generated pairs with exact ties also keep the order of the input |
| T2 | 200 generated and 102 plausible names of unknown fields, each alone and in both tools, give `INVALID_INPUT`. This test tries no other names |
| T3 | Unusable medians give exactly the text `UNAVAILABLE` in both tools |
| T4 | The files in `dist/` and builds in 2 other folders have the bytes above and no third file. A build from changed sources, a changed template or with a Node module fails and leaves nothing |
| T5 | The template has exactly `d1` null, `r2` null and `capabilities` with `mcp`. Git holds no `hosting.json` and nothing under `dist/` |
| T6 | `workerd` gives all 57, all 37 and all 49 answers exactly over real HTTP on 127.0.0.1. The 49 are 3 requests of the proof below, 4 like its commands 1 to 4, 8 origins that are not exactly the own one, 15 unknown fields with different values in both tools and 4 unknown filters |
| T7 | A body without `Content-Length` that does not end gets 413 after about 70000 bytes. The next request works |
| T8 | 1000 of 1000 calls with 50 rows, 50 at a time, are correct with a heap of 64 MB. A control Worker with 150 MB fails with this setting and works without it |
| T9 | The Worker has no binding and no way out, tries none during the 143 cases and writes no output. Control Workers show that each of these would be seen |
| T10 | The commands and the two JSON blocks below are exact |
| T11 | `http_cases_prehosting.json` and `access_request.json` are unchanged, and command 5 below sends the request of the first of the 49 cases |

The peak memory of the whole `workerd` process in T8 was 213 to 231 MB on the author's machine. This includes the runtime itself and is not judged.

**Limits of this evidence.** The local `workerd` sets no limit of 128 MB of its own. The tests show that the bundle works with a heap of 64 MB. They show nothing about Sites itself, its sign-in or its price.

## Read in OpenAI sources, not tried

Read by the coordinator on 2026-12-26. The author of this file checked none of it.

| Statement | Source |
|---|---|
| Hosting is free through 31 January 2027; usage is shown from 1 January; use above the allowance is expected to cost from 1 February | [Usage and cost](https://learn.chatgpt.com/docs/sites/usage-and-cost?site_locale=en) |
| Plus has 125 credits a month, shared with other use; a Site without storage has no base cost; 100000 requests cost 15 credits | the same page |
| A new Site is limited to its owner and workspace admins | [Publishing and sharing](https://learn.chatgpt.com/docs/sites/publishing-and-sharing) |
| `"capabilities": ["mcp"]` in `.openai/hosting.json`, `POST /mcp`, `dist/server/index.js` | the manifest of the installed Sites Hosting plugin and its `references/site-mcp-server.md` |
| Worker with 128 MB, HTTP only | the Sites tool `get_capabilities` |
| `dist/.openai/hosting.json`, and `null` for unused storage | OpenAI's public code: [openai/sites](https://github.com/openai/sites), [openai/plugins](https://github.com/openai/plugins) |

## Not known

* Whether Sites accepts this template and this bundle.
* Whether ChatGPT speaks MCP 2026-07-28 to it. The adapter answers no other version.
* Whether `request.url` there has the public origin. Otherwise a request with `Origin` gets 403.
* Who really has access.
* What Sites itself logs, and for how long.
* How much memory the bundle needs there.

## Before a deployment

All of this is settled before anything is deployed:

1. The owner approves this one deployment. The exact commit, its green CI and the hash of `dist/server/index.js` are written down, and `npm run build` at that commit gives the hash above. Otherwise no deployment.
2. On that day the price page shows 0 EUR for this Site: the free period, or an allowance that is certain to be enough. **Unclear or not zero: stop**, no deployment. No payment method, credit purchase or automatic top-up is added.
3. The owner's account has no workspace with another admin, because admins can open a new Site. Otherwise no deployment.
4. A second ordinary ChatGPT account, in no common workspace with the owner, is ready, and its holder agrees. Otherwise no deployment.
5. The way to unpublish is known from the official page or the settings. Otherwise no deployment.
6. The day is before 29 January 2027; from that day on, this document allows no deployment. The owner has set reminders for the day after the deployment, for 2 January 2027 if that day is still ahead, and for 29 January 2027. Otherwise no deployment.

The Site is made from a separate private copy. Sites adds a project ID to `.openai/hosting.json`. It never gets into this public repository.

## Proof of access

Directly after the deployment, in the order (a) to (d), with invented data only. Note the time: all four are finished within 30 minutes.

**If one of them is wrong, unclear, impossible or late: unpublish at once,** then do point 5 of "Afterwards". Do not change a check or a setting to get through.

### (a) Audience

Open the settings of the Site. Passed only if they name the owner as the only person with access.

### (b) Without sign-in

Open a terminal in `pilot/sites`. Replace `SITE` by the address that the settings show, and run the five commands one after the other. In Windows PowerShell write `curl.exe` instead of `curl`.

```sh
curl -q -sS -i --max-time 20 "https://SITE/"
curl -q -sS -i --max-time 20 "https://SITE/data.json"
curl -q -sS -i --max-time 20 "https://SITE/mcp"
curl -q -sS -i --max-time 20 -X POST -H "content-type: application/json" -d "{}" "https://SITE/mcp"
curl -q -sS -i --max-time 20 -X POST -H "content-type: application/json" -H "accept: application/json, text/event-stream" -H "mcp-protocol-version: 2026-07-28" -H "mcp-method: server/discover" -d "@access_request.json" "https://SITE/mcp"
```

These are the answers of the adapter itself. One of them means that it can be reached without sign-in: **stop and unpublish.**

| Command | The adapter itself would answer |
|---|---|
| 1, 2 | 404 without content |
| 3 | 405 without content, `allow: POST` |
| 4 | 400 with `"jsonrpc"` and `-32600` |
| 5 | 200 with `"jsonrpc"` and `tallinn-synthetic` |

Passed only if **each** of the five answers is one of these, without the word `jsonrpc`:

* status 401 or 403
* a redirect to `openai.com`, `chatgpt.com`, one of their subdomains or `/signin-with-chatgpt` of the Site
* an HTML page that asks to sign in to ChatGPT

Everything else is unclear, also a timeout or a certificate error: unpublish.

### (c) Second account

In a private browser window, signed in as the second account, open `https://SITE/` and `https://SITE/mcp`. Passed only if a page of OpenAI refuses access both times and this account does not find the plugin.

An empty page, 404 or 405 is an answer of the adapter: stop and unpublish. Do not request or grant access.

### (d) Owner

The plugin shows the owner exactly three tools: `pilot_status`, `assess_listing` and `rank_listings`. In a new chat the owner asks it to call `assess_listing` once with exactly these arguments and to show the raw result:

```json
{
  "district": "Kesklinn",
  "area_m2": 50,
  "price_eur": 90000
}
```

Passed only if the raw result shows all of these fields with exactly these values. It has more fields, which are not compared.

```json
{
  "synthetic": true,
  "individual_estimate": null,
  "reason": "INSUFFICIENT_EVIDENCE",
  "district": "Kesklinn",
  "area_m2": "50.00",
  "price_eur": 90000,
  "asking_eur_m2": "1800.00",
  "median_eur_m2": "2000.00",
  "diff_pct": "-10.0",
  "distance_sd": "-0.90",
  "count": 35,
  "area_reference": 100000,
  "group_dispersion_band": {
    "low_eur": 88900,
    "high_eur": 111100,
    "label": "group dispersion band (median ± one published standard deviation; unknown coverage), not individual value"
  }
}
```

The band is a statistic of the group, not a value of the flat. `server/discover` is not visible to the owner here. Note it as "not observed", not as proven.

## Afterwards

1. The proof covers only that moment. Repeat it after every new version and every change of a setting.
2. Still not known after it: what Sites logs and for how long, and how much memory is used. Therefore enter only invented listings. An error about memory or limits: unpublish.
3. The owner looks at the usage display directly after the proof of access, on the next day, and on 2 January 2027 if the Site was deployed before that day. Any charge, or use that may exceed the allowance: unpublish. Before 1 January 2027 a missing display is expected: note "not shown yet". From 1 January 2027 on, a missing or unclear display means unpublish. A check that was missed also means unpublish, not a later check instead.
4. **On 29 January 2027 the Site is unpublished,** unless the owner has approved its continuation in writing after a new check of the price. No paid plan, credit purchase or other service as a substitute.
5. After unpublishing, run the five commands again and open both addresses in the owner's own browser. None may give an answer of the adapter. Otherwise ask OpenAI's support and enter nothing more.
