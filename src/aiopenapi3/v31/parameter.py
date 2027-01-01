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
    A `Parameter Object`_ defines a single operation parameter.

    .. _Parameter Object: https://github.com/OAI/OpenAPI-Specification/blob/main/versions/3.1.0.md#parameterObject
    """

    description: str | None = Field(default=None)
    required: bool | None = Field(default=None)
    deprecated: bool | None = Field(default=None)
    allowEmptyValue: bool | None = Field(default=None)

    style: Literal["matrix", "label", "form", "simple", "spaceDelimited", "pipeDelimited", "deepObject"] | None = Field(
        default=None
    )
    explode: bool | None = Field(default=None)
    allowReserved: bool | None = Field(default=None)
    schema_: Schema | None = Field(default=None, alias="schema")
    example: Any | None = Field(default=None)
    examples: dict[str, Union["Example", Reference]] = Field(default_factory=dict)

    content: dict[str, "MediaType"] | None = None


class _In(enum.StrEnum):
    query = "query"
    header = "header"
    path = "path"
    cookie = "cookie"


class Parameter(ParameterBase, _ParameterCodec):
    name: str = Field()
    in_: _In = Field(alias="in")


class Header(ParameterBase, _ParameterCodec):
    """

    .. _HeaderObject: https://github.com/OAI/OpenAPI-Specification/blob/main/versions/3.1.0.md#headerObject
    """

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
