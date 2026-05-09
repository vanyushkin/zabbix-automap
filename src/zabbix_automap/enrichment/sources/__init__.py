"""Metadata source implementations consumed by ``EnrichmentPipeline``.

Concrete sources (``InventoryFieldSource``, ``MacroSource`` …) are imported
directly from their submodules — there is no package-level registry; the
discriminated dispatch table lives in ``Pipeline._make_metadata_source``.
"""
