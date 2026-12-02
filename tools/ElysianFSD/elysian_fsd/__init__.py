"""Elysian FSD Workbench public API."""

from .compiler import FsdCompiler
from .cfsd_shadow import integer_root_keys
from .cross_build import (
    CrossBuildMigrationResult,
    transplant_integer_records,
)
from .discovery import discover_build_profile
from .item_encoding import (
    ItemCloneRequest,
    ItemCompileResult,
    ItemFsdEncoder,
    append_manufacturable_type_ids,
    append_type_dogma_attributes,
    append_type_list_values,
)
from .item_verification import ItemEncoderVerifier, ensure_item_encoder_verified
from .models import (
    BuildProfile,
    CompiledResource,
    FsdChangeSet,
    FsdDocument,
    FsdSchema,
    NativeVerificationReport,
)
from .root_profile import RootLayout, infer_root_layout

__all__ = [
    "BuildProfile",
    "CompiledResource",
    "CrossBuildMigrationResult",
    "FsdChangeSet",
    "FsdCompiler",
    "FsdDocument",
    "FsdSchema",
    "ItemCloneRequest",
    "ItemCompileResult",
    "ItemFsdEncoder",
    "append_manufacturable_type_ids",
    "append_type_dogma_attributes",
    "append_type_list_values",
    "ItemEncoderVerifier",
    "NativeVerificationReport",
    "RootLayout",
    "discover_build_profile",
    "ensure_item_encoder_verified",
    "infer_root_layout",
    "integer_root_keys",
    "transplant_integer_records",
]

__version__ = "0.1.0"
