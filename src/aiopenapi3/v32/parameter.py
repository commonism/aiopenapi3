import enum
import typing
from typing import Any, Literal, Union, cast

from pydantic import Field

from ..base import ObjectExtended
from ..base import ParameterBase as _ParameterBase
from ..v30.parameter import _ParameterCodec
from .example import Example
from .general import Reference
from .schemas import Schema

if typing.TYPE_CHECKING:
    from .._types import v3xSchemaType
    from .paths import MediaType


class ParameterBase(ObjectExtended, _ParameterBase):
    """
    4.12 Parameter Object

    Describes a single operation parameter.

    A `Parameter Object`_ defines a single operation parameter.

    .. _here: https://spec.openapis.org/oas/v3.2.0.html#parameter-object
    """

    description: str | None = Field(default=None)
    required: bool | None = Field(default=None)
    deprecated: bool | None = Field(default=None)
    allowEmptyValue: bool | None = Field(default=None)
    example: Any | None = Field(default=None)
    examples: dict[str, Union["Example", Reference]] = Field(default_factory=dict)

    # 4.12.2.2 Fixed Fields for use with schema
    # 4.12.3 Style Values
    style: (
        Literal["matrix", "label", "form", "simple", "spaceDelimited", "pipeDelimited", "deepObject", "cookie"] | None
    ) = Field(default=None)
    explode: bool | None = Field(default=None)
    allowReserved: bool | None = Field(default=None)
    schema_: Schema | None = Field(default=None, alias="schema")

    # 4.12.2.3 Fixed Fields for use with content
    content: dict[str, "MediaType"] | None = None


class _In(enum.StrEnum):
    query = "query"
    querystring = "querystring"
    header = "header"
    path = "path"
    cookie = "cookie"


class Parameter(ParameterBase, _ParameterCodec):
    name: str = Field()
    in_: _In = Field(alias="in")


class Header(ParameterBase, _ParameterCodec):
    """
    4.21 Header Object
    Describes a single header for HTTP responses and for individual parts in multipart representations;
    see the relevant Response Object and Encoding Object documentation for restrictions on which headers
    can be described.

    .. _here: https://spec.openapis.org/oas/v3.2.0.html#header-object
    """

    allowEmptyValue: None = None
    allowReserved: None = None

    style: Literal["simple"] | None = Field(default=None)

    def _codec(self) -> tuple["v3xSchemaType", str, bool, str | None]:
        # a Header has either schema or content
        if (schema := self.schema_) is None:
            assert self.content is not None
            media = self.content.get("application/json")
            assert media is not None
            schema = media.schema_
        # a Reference proxies attribute access to its target Schema
        # "headers_" - from a headers property (Encoding/Response Object), not a Parameter in: header
        explode = self.explode or False
        return cast("v3xSchemaType", schema), "simple", explode, "headers_"
