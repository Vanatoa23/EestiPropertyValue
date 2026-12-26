# Handoff: two files for a private Site

`npm run build` writes the two files that a private Site with invented data would need. **Nothing is deployed, and this document permits no deployment.** Only the owner can permit one, each time anew.

| File | Bytes | SHA-256 |
|---|---|---|
| `dist/server/index.js` | 354396 | `909cdbc0286d48b7631848d156f7ef2d8fee4480b7f69a88c75b925f1df96986` |
| `dist/.openai/hosting.json` | 58 | `8aeb7068a0f24efc07fd7c95006ce71b6d9d2abc137fc41682d27faac09c4c27` |

The adapter has no protection of its own: no sign-in, no access list, no rate limit.

## Checked here

All tests run without network. T4 to T9 use `workerd` 1.20261217.1, the open-source runtime of Cloudflare Workers, on Linux.

| Test | What it shows |
|---|---|
| T1 | 37 of 37 further requests get the exact answer in Node: 7 foreign origins, 12 unknown fields in both tools, 5 orders with exact ties, `"arguments": null`. 200 generated pairs with exact ties also keep the order of the input |
| T2 | 200 generated and 102 plausible names of unknown fields, each alone and in both tools, give `INVALID_INPUT`. Other names are not tried |
| T3 | Unusable medians give exactly the text `UNAVAILABLE` in both tools |
| T4 | The files in `dist/` and builds in 2 other folders have the bytes above and no third file. A build from changed sources, a changed template or with a Node module fails and leaves nothing |
| T5 | The template has exactly `d1` null, `r2` null and `capabilities` with `mcp`. Git holds no `hosting.json` and nothing under `dist/` |
| T6 | `workerd` gives all 57 and all 37 answers exactly over real HTTP on 127.0.0.1 |
| T7 | A body without `Content-Length` that does not end gets 413 after about 70000 bytes. The next request works |
| T8 | 1000 of 1000 calls with 50 rows, 50 at a time, are correct with a heap of 64 MB. A control Worker with 150 MB fails with this setting and works without it |
| T9 | The Worker has no binding and no way out, tries none during the 94 cases and writes no output. Control Workers show that each of these would be seen |

The peak memory of the whole `workerd` process in T8 was 213 to 231 MB on the author's machine. This includes the runtime itself and is not judged.

**Limits of this evidence.** The local `workerd` sets no limit of 128 MB of its own. The tests show that the bundle works with a heap of 64 MB. They show nothing about Sites itself, its sign-in or its price.

## Read in OpenAI documents, not tried

Read by the project owner's side on 2026-12-26. The author of this file did not check it.

| Statement | Source |
|---|---|
| Hosting is free through 31 January 2027; usage is shown from 1 January; use above the allowance is expected to cost from 1 February | [Usage and cost](https://learn.chatgpt.com/docs/sites/usage-and-cost?site_locale=en) |
| Plus has 125 credits a month, shared with other use; a Site without storage has no base cost; 100000 requests cost 15 credits | the same page |
| A new Site is limited to its owner and workspace admins | [Publishing and sharing](https://learn.chatgpt.com/docs/sites/publishing-and-sharing) |
| `"capabilities": ["mcp"]` in `.openai/hosting.json`; Worker with 128 MB, HTTP only | OpenAI's Sites documentation and tool |
| `dist/server/index.js`, `dist/.openai/hosting.json`, and `null` for unused storage | OpenAI's public code: [openai/sites](https://github.com/openai/sites), [openai/plugins](https://github.com/openai/plugins) |

## Not known

* Whether Sites accepts this template and this bundle.
* Whether ChatGPT speaks MCP 2026-07-28 to it. The adapter answers no other version.
* Whether `request.url` there has the public origin. Otherwise a request with `Origin` gets 403.
* Who really has access.
* What Sites itself logs.
* How much memory the bundle needs there.

## Before a deployment

1. The owner approves this one deployment.
2. The price page is checked on that day.
3. The exact commit is named, and its CI is green.
4. `npm run build` at that commit gives the hash of `dist/server/index.js` above.

The Site is made from a separate private copy. Sites adds a project ID to `.openai/hosting.json`. It never gets into this public repository.

## Proof of access

Directly after the deployment, with invented data only:

* (a) The settings show the owner as the only audience.
* (b) Without sign-in, no path and no method gives an answer of the adapter, not even its 404 or 405.
* (c) A second ordinary account gets none either.
* (d) The owner gets `server/discover`, three tools and one correct assessment.

**If one of them fails, is unclear or cannot be done: unpublish at once.** Do not change a check to get through.

## End

The owner sets a reminder at the deployment. **On 29 January 2027 the Site is unpublished,** unless the owner has approved its continuation in writing after a new check of the price. No paid plan, credit purchase or other service as a substitute.
