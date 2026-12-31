"""PropWire Backend Services (`src/services`).

Submodules are imported directly (`src.services.qualification`,
`src.services.webhook_dispatcher`, ...). This package init stays empty so a
script that only needs the qualification policy does not pull in `requests`
and the webhook stack.
"""
