# Turnstile widget compatibility

## Source and license

The patched modules are based on [Cloudflyer 1.0.5](https://github.com/zetxtech/cloudflyer)
by jackzzs, distributed under GNU GPL v3. The upstream license is retained in
`LICENSE.cloudflyer`. Changes dated 2026-12-07 cover the DOM locator, token checks,
DNS handling, and browser User-Agent described below. The remaining upstream
package is installed unchanged from PyPI by the Dockerfiles.

## Behavior and deployment

`bypasser.py` replaces the Cloudflyer 1.0.5 module with a locator that searches
ordinary elements and nested shadow roots. Current Turnstile widgets can place
the iframe's shadow host beside the hidden response input; the input's parent
does not necessarily have a shadow root. Missing or partially loaded widgets
return no button and can be retried. Only checkbox inputs are selected.

Live browsers use CDP snapshots of the main page and its cross-origin iframe.
Checkbox coordinates are mapped to the main viewport and clicked with mouse
events. This avoids blocking the task loop on stale iframe element references
after the widget changes its document. `instance.py` also checks the response
input directly before attempting another click, and the HTML callback locates
that input by name instead of assuming a fixed nesting depth.

When a client supplies `userAgent`, the browser receives the same override as
the HTTP proxy. Previously HTTP headers could claim Windows/Chrome 125 while
`navigator.userAgent` reported the host's Linux/Chrome 154. An omitted user agent
resets the browser override to its native identity for the next task.

`instance.py` also preserves the original Cloudflare hostname and TLS SNI.
Cloudflyer 1.0.5's hardcoded `challenges.cf.cname.vvhan.com` override currently
fails DNS resolution; requests now use `challenges.cloudflare.com` directly.

The compatibility layer uses the installed Cloudflyer dependencies. Cross-origin
frame inspection and clicks use CDP directly, so the upstream DrissionPage pin
can remain unchanged. Clients must supply a current, consistent browser identity
or omit `userAgent` to use the solver's native one. The deployed browser is
Chromium 154 on Linux; the old NodeSeek default claimed Windows/Chrome 125 and
failed verification while the native identity succeeded.

The gateway Dockerfile and standalone solver Dockerfile install this module.
`Dockerfile.patch` can apply the same change to an existing gateway image while
preserving its installed recognition models and other backends:

```bash
docker build -f docker/cloudflyer/Dockerfile.patch \
  --build-arg CLOUDFLYER_BASE_IMAGE=existing-gateway-image:tag \
  -t challenge-gateway:turnstile-fixed .
```

The regression fixtures in `tests/test_cloudflyer_bypasser.py` cover the nested
and legacy layouts, a widget that has not loaded, and a managed challenge
without a hidden response input. Run them in an environment with Cloudflyer's
dependencies installed, followed by a real task for the intended site.

The HTTP health endpoint only checks API availability. Successful task creation
and HTTP health do not prove that the browser can complete a verification.
