from typing import Any

from pydantic import Field

from ..base import ObjectExtended


class Example(ObjectExtended):
    """
    A `Example Object`_ holds a reusable set of different aspects of the OAS
    spec.

    .. _Example Object: https://spec.openapis.org/oas/v3.0.3.html#example-object
    """

    summary: str | None = Field(default=None)
    description: str | None = Field(default=None)
    value: Any | None = Field(default=None)
    externalValue: str | None = Field(default=None)
