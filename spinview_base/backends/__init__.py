"""Camera backends. Importing this package registers the built-in backends.

Add a backend: create a module here (and import it below) or register it from
a plugin with `@register_backend` – see README "Adding a camera backend".
"""
from . import spinnaker, simulated  # noqa: F401  (registration side effect)
