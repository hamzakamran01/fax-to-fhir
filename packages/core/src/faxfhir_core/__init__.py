"""FaxToFHIR shared domain package.

Contains only pure types and interfaces. No I/O lives here; adapters that talk to
OCR engines, LLMs, FHIR servers or object storage live in the apps and implement
the Protocols defined in :mod:`faxfhir_core.providers`.
"""

__version__ = "0.0.0"
