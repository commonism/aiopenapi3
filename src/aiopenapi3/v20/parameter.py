import enum
import io
from typing import Any, ClassVar, Literal, Optional

import pydantic_core
from pydantic import Field

from ..base import ObjectExtended, ParameterBase
from .general import Reference
from .schemas import Schema


class _ParameterCodec:
    SEPERATOR_VALUES: ClassVar = {"csv": ",", "ssv": " ", "tsv": "\t", "pipes": "|"}
    """
    Describing Parameters

    https://swagger.io/docs/specification/2-0/describing-parameters/
    """

    def _encode__collection(self, values):
        if self.collectionFormat == "multi":
            # foo=value&foo=another_value
            return values
        if self.type == "array":
            values = [self.items._encode(None, i) for i in values]
        return self.SEPERATOR_VALUES[self.collectionFormat].join(map(str, values))

    def _encode(self, name, value):
        # format: binary - octets, no JSON form
        binary = isinstance(value, bytes) or (
            isinstance(value, (list, tuple)) and any(isinstance(v, bytes) for v in value)
        )
        if binary and self.in_ not in ("path", "formData"):
            # httpx2 can not send octets in query or header
            raise NotImplementedError(
                f"{self.in_} parameter {name}: format: binary is supported in path and formData only, use format: byte"
            )
        if self.type != "file" and not binary:
            # like a JSON body - RFC 3339 date-time, str for uuid
            value = pydantic_core.to_jsonable_python(value)

        if self.in_ == "path":
            if self.type == "array":
                value = [self._encode_path_param(v) for v in value]
            else:
                value = self._encode_path_param(value)

        if self.type == "array":
            value = self._encode__collection(value)
        elif self.in_ == "formData" and self.type == "file":
            # https://www.python-httpx.org/quickstart/#sending-multipart-file-uploads
            # we expect (filename, data, content-type)
            assert isinstance(value, tuple) and len(value) == 3 and isinstance(value[1], io.IOBase)

        return {name: value}

    def _decode(self, value):
        if self.type == "array":
            # a Header - multi is for a Parameter only
            return value.split(self.SEPERATOR_VALUES[self.collectionFormat])
        return value


class Items(ObjectExtended, _ParameterCodec):
    """
    https://github.com/OAI/OpenAPI-Specification/blob/main/versions/2.0.md#items-object
    """

    type: str = Field(...)
    format: str | None = Field(default=None)
    items: Optional["Items"] = Field(default=None)
    collectionFormat: Literal["csv", "ssv", "tsv", "pipes"] = Field(default="csv")
    default: Any = Field(default=None)
    maximum: int | None = Field(default=None)
    exclusiveMaximum: bool | None = Field(default=None)
    minimum: int | None = Field(default=None)
    exclusiveMinimum: bool | None = Field(default=None)
    maxLength: int | None = Field(default=None)
    minLength: int | None = Field(default=None)
    pattern: str | None = Field(default=None)
    maxItems: int | None = Field(default=None)
    minItems: int | None = Field(default=None)
    uniqueItems: bool | None = Field(default=None)
    enum: Any | None = Field(default=None)
    multipleOf: int | None = Field(default=None)

    def _encode(self, name, value):
        if self.type == "array":
            value = self._encode__collection(value)

        return value


class Empty(ObjectExtended):
    pass


class _In(enum.StrEnum):
    query = "query"
    header = "header"
    path = "path"
    formData = "formData"
    body = "body"


class Parameter(ObjectExtended, _ParameterCodec, ParameterBase):
    """
    Describes a single operation parameter.

    .. _Parameter Object: https://github.com/OAI/OpenAPI-Specification/blob/main/versions/2.0.md#parameter-object
    """

    name: str = Field()
    in_: _In = Field(alias="in")

    description: str | None = Field(default=None)
    required: bool | None = Field(default=None)

    schema_: Schema | Reference | None = Field(default=None, alias="schema")

    type: str | None = Field(default=None)
    format: str | None = Field(default=None)
    allowEmptyValue: bool | None = Field(default=None)
    items: Items | Empty | None = Field(default=None)
    # multi - query and formData only
    collectionFormat: Literal["csv", "ssv", "tsv", "pipes", "multi"] = Field(default="csv")
    default: Any = Field(default=None)
    maximum: int | None = Field(default=None)
    exclusiveMaximum: bool | None = Field(default=None)
    minimum: int | None = Field(default=None)
    exclusiveMinimum: bool | None = Field(default=None)
    maxLength: int | None = Field(default=None)
    minLength: int | None = Field(default=None)
    pattern: str | None = Field(default=None)
    maxItems: int | None = Field(default=None)
    minItems: int | None = Field(default=None)
    uniqueItems: bool | None = Field(default=None)
    enum: Any | None = Field(default=None)
    multipleOf: int | None = Field(default=None)


class Header(ObjectExtended, _ParameterCodec):
    """
    https://github.com/OAI/OpenAPI-Specification/blob/main/versions/2.0.md#headers-object
    """

    description: str | None = Field(default=None)

    type: str = Field(...)
    format: str | None = Field(default=None)
    items: Items | None = Field(default=None)
    collectionFormat: Literal["csv", "ssv", "tsv", "pipes"] = Field(default="csv")
    default: Any = Field(default=None)
    maximum: int | None = Field(default=None)
    exclusiveMaximum: bool | None = Field(default=None)
    minimum: int | None = Field(default=None)
    exclusiveMinimum: bool | None = Field(default=None)
    maxLength: int | None = Field(default=None)
    minLength: int | None = Field(default=None)
    pattern: str | None = Field(default=None)
    maxItems: int | None = Field(default=None)
    minItems: int | None = Field(default=None)
    uniqueItems: bool | None = Field(default=None)
    enum: Any | None = Field(default=None)
    multipleOf: int | None = Field(default=None)

    # private storage for an associated Schema so we can create types from this Header & Header.items
    _schema: Any
