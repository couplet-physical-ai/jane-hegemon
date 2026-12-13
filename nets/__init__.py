"""Neural Net Factory (FACTORY v1): the runnable side of the Jane skill-net library.

The canonical data lives in ``docs/reference/factory/`` (one registry, one fact sheet, one card per net); this
package only reads it:

- ``nets.select``       Jane's skill selector over ``docs/reference/factory/REGISTRY.json``.
- ``nets.train_skill``  one-command "train a new skill" entry point (scaffold / validate / dry-run / register / smoke).
- ``nets.cards``        renders a per-net model card from a registry entry.
- ``nets._registry``    repo-root resolution, registry loading, a dependency-free JSON-schema validator.

Standard library only. Paths can be redirected with ``NETS_FACTORY_DIR`` (used by the tests' temp copies).
"""
from nets._registry import (REPO_ROOT, factory_dir, registry_path, schema_path, cards_dir, load_registry,
                            load_schema, validate, STANDIN_BANNER, EVIDENCE_CLASSES)

__all__ = ["REPO_ROOT", "factory_dir", "registry_path", "schema_path", "cards_dir", "load_registry", "load_schema",
           "validate", "STANDIN_BANNER", "EVIDENCE_CLASSES"]
__version__ = "1.0.0"
