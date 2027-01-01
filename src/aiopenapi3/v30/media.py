import typing
from typing import Any, Union

from pydantic import Field

from ..base import ObjectExtended
from .example import Example
from .general import Reference
from .schemas import Schema

if typing.TYPE_CHECKING:
    from .paths import Header


class Encoding(ObjectExtended):
    """
    A single encoding definition applied to a single schema property.

    .. _Encoding: https://spec.openapis.org/oas/v3.0.3.html#encoding-object
    """

    contentType: str | None = Field(default=None)
    headers: dict[str, Union["Header", Reference]] = Field(default_factory=dict)
    style: str | None = Field(default=None)
    explode: bool | None = Field(default=None)
    allowReserved: bool | None = Field(default=None)


class MediaType(ObjectExtended):
    """
    A `MediaType`_ object provides schema and examples for the media type identified
    by its key.  These are used in a RequestBody object.

    .. _MediaType: https://spec.openapis.org/oas/v3.0.3.html#media-type-object
    """

    schema_: Schema | Reference | None = Field(default=None, alias="schema")
    example: Any | None = Field(default=None)  # 'any' type
    examples: dict[str, Example | Reference] = Field(default_factory=dict)
    encoding: dict[str, Encoding] = Field(default_factory=dict)
