"""Telegram messenger transport."""

import sys

# CPython gh-112281: older typing.Union requires hashable Annotated metadata.
# aiogram uses FailFast() to bound validation of nested Telegram rich text.
if sys.version_info < (3, 11, 9) or (3, 12) <= sys.version_info < (3, 12, 3):
    from importlib import import_module

    import pydantic
    from pydantic import FailFast

    class _HashableFailFast(FailFast):
        def __hash__(self) -> int:
            return hash(self.fail_fast)

    # Scope the compatibility type to aiogram's initial schema construction.
    vars(pydantic)["FailFast"] = _HashableFailFast
    try:
        import_module("aiogram")
    finally:
        vars(pydantic)["FailFast"] = FailFast
