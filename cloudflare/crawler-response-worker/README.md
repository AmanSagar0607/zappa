# Response-aware crawler collection

This Worker runs on the proxied `amansagar.in/*` and `www.amansagar.in/*` routes. It forwards the original request to the origin without following redirects, returns the original response, and records that response's actual status asynchronously. A redirect and its destination are distinct observed requests. Ordinary visitors, API routes, and static assets are excluded.

Bindings:

- `ZAPPA_API`: service binding to `crease-api`.
- `ZAPPA_PROJECT_ID`: the tracked Zappa project ID.
- `CRAWLER_API_KEY`: secret project API key restricted to `crawlers:write`. Never commit the value.

The old Next.js proxy collector must be disabled on the same domain to avoid duplicate observations with unknown status. The portfolio production `ZAPPA_CRAWLER_KEY` is now empty; browser analytics and its write key remain independent. The edge credential can be revoked through the project's API-key settings. To roll back, remove the two Cloudflare routes and configure a crawler key for the original Next.js collector again.

Historical status `0` means the final response was not observed. It is not rewritten or guessed. Provider identities remain unverified User-Agent claims. Query strings and request/response bodies are not collected. Collection failures never change a successful origin response.

Run `node --test cloudflare/crawler-response-worker/test.mjs`. Deploy the two modules through Cloudflare with `index.mjs` as the entrypoint, and preserve the private bindings. Do not enable an additional collector on these routes.
