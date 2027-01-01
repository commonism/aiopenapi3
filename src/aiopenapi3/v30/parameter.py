import datetime
import decimal
import enum
import json
import typing
import uuid
from collections.abc import Mapping, MutableMapping
from typing import Any, Literal, Union, cast

import more_itertools
import pydantic_core
from pydantic import BaseModel, Field, RootModel, model_validator

from ..base import ObjectExtended, ReferenceBase
from ..base import ParameterBase as ParameterBase_
from ..errors import ParameterFormatError
from ..model import TYPES_SCHEMA_MAP
from .example import Example
from .general import Reference
from .schemas import Schema

if typing.TYPE_CHECKING:
    from .._types import MediaTypeType, ReferenceType, SchemaType, v3xSchemaType
    from .paths import MediaType


# the styles of each location, the default first - querystring has none
LOCATION_STYLES: dict[str, tuple[str, ...]] = {
    "query": ("form", "spaceDelimited", "pipeDelimited", "deepObject"),
    # cookie - v3.2+, the style Literal of earlier versions does not have it
    "cookie": ("form", "cookie"),
    "path": ("simple", "matrix", "label"),
    "header": ("simple",),
    # a Header Object - from a headers property (Encoding/Response Object)
    "headers_": ("simple",),
}


class _ParameterCodec:
    if typing.TYPE_CHECKING:
        # provided by the Parameter/Header classes this is mixed into
        in_: str
        explode: bool | None

        @property
        def style(self) -> str | None: ...

        @property
        def schema_(self) -> v3xSchemaType | ReferenceType | None: ...

        @property
        def content(self) -> Mapping[str, MediaTypeType] | None: ...

    @model_validator(mode="before")
    @classmethod
    def _validate_serdes_params(cls, data: Any) -> Any:
        """fill in the default style and check the style against the location"""
        if not isinstance(data, dict):
            return data
        # a Header Object has no "in" - default to "headers_", as its codec does
        location = data.get("in", "headers_")
        style = data.get("style")
        if (styles := LOCATION_STYLES.get(location)) is not None:
            if style is None:
                style = styles[0]
            elif style not in styles:
                raise ValueError(f"style {style} is not a style of the {location}")
        if style == data.get("style"):
            return data
        # a new dict - a Union tries the same input with its other members
        return data | {"style": style}

    def _codec(self) -> tuple["v3xSchemaType", str, bool, str | None]:
        if self.in_ == "querystring":
            assert self.content is not None
            # a Reference proxies attribute access to its target Schema
            return cast("v3xSchemaType", next(iter(self.content.values())).schema_), "querystring", False, self.in_

        # _validate_serdes_params - filled in and checked against the location
        style = self.style
        assert style is not None
        if self.in_ == "path":
            explode = self.explode or False
        elif self.in_ == "header":
            explode = False
        elif self.in_ == "query":
            explode = self.explode if self.explode is not None else (style == "form")
        elif self.in_ == "cookie":
            explode = self.explode if self.explode is not None else True
        else:
            raise ParameterFormatError(self)

        # a Parameter has either schema or content
        if (schema := self.schema_) is None:
            assert self.content is not None
            media = self.content.get("application/json")
            assert media is not None
            schema = media.schema_
        if isinstance(schema, ReferenceBase):
            schema = schema._target

        return cast("v3xSchemaType", schema), style, explode, self.in_

    def _encode(self, name: str, value: Any) -> dict[str, Any]:
        schema, style, explode, in_ = self._codec()
        # not schema.model(), which returns a RootModel's root - the RootModel's model_dump() below
        # serializes the value as its type does, base64 for format: byte
        model = schema.get_type().model_validate(value)
        # Any, as SchemaBase.model returns it
        value = cast(Any, model.root if isinstance(model, RootModel) else model)
        if isinstance(value, BaseModel):
            type_ = "object"
        elif (t := type(value)) in (
            bytes,
            datetime.datetime,
            datetime.date,
            datetime.time,
            datetime.timedelta,
            uuid.UUID,
        ):
            type_ = "string"
        elif t in TYPES_SCHEMA_MAP:
            type_ = TYPES_SCHEMA_MAP[t]
        else:
            raise TypeError(f"Unsupported type {t}")

        if self.schema_ is None and in_ in frozenset(["query", "header", "cookie", "path", "headers_"]):
            # content - the value is a application/json document, no style applies
            document = self._json_document(value)
            if in_ == "path":
                document = ParameterBase_._encode_path_param(document)
            return {name: document}

        if in_ == "cookie" and type_ == "array" and explode:
            # name=a; name=b - one cookie per name in httpx2, and most servers keep a single value
            raise NotImplementedError(f"cookie parameter {name}: arrays require explode: false")

        # format: binary - octets, no JSON form
        binary = isinstance(value, bytes) or (type_ == "array" and any(isinstance(v, bytes) for v in value))
        if binary and in_ != "path":
            # httpx2 can not send octets in query, header or cookie - and a header has no defined form for them
            raise NotImplementedError(
                f"{in_} parameter {name}: format: binary is supported in the path only, use format: byte"
            )
        if not isinstance(value, BaseModel) and not binary:
            # the type's serialization, like a JSON body - RFC 3339 date-time, ISO 8601 duration, base64 for byte
            # a RootModel dumps its root - any JSON value, not a dict
            value = cast(Any, model.model_dump(mode="json"))

        if in_ == "path":
            if type_ == "string":
                value = ParameterBase_._encode_path_param(value)
            elif type_ == "array":
                value = [ParameterBase_._encode_path_param(v) for v in value]
            elif type_ == "object":
                values = value if isinstance(value, dict) else value.model_dump(mode="json", exclude_unset=True)
                value = {
                    ParameterBase_._encode_path_param(k): ParameterBase_._encode_path_param(v)
                    for k, v in values.items()
                }

        return self._encode_value(name, type_, value, schema, explode, style)

    @staticmethod
    def _json_document(value: Any) -> str:
        """the compact application/json document of a parameter value"""
        data = value.model_dump(mode="json", exclude_unset=True) if isinstance(value, BaseModel) else value
        return json.dumps(pydantic_core.to_jsonable_python(data), separators=(",", ":"))

    def _encode_value(
        self, name: str, type_: str, value: Any, schema: "v3xSchemaType", explode: bool, style: str
    ) -> dict[str, Any]:
        f = getattr(self, f"_encode__{style}")
        return f(name, type_, value, schema, explode)

    def _encode__matrix(
        self, name: str, type_: str, value: Any, schema: "v3xSchemaType", explode: bool
    ) -> dict[str, Any]:
        """
        3.2.7.  Path-Style Parameter Expansion: {;var}

        https://www.rfc-editor.org/rfc/rfc6570#section-3.2.8
        :param type_:
        """
        if type_ in frozenset(["string", "number", "integer"]):
            # ;color=blue
            value = f";{name}={value}"
        elif type_ == "boolean":
            value = f";{name}={json.dumps(value)}"
        elif type_ == "null":
            value = f";{name}"
        elif type_ == "array":
            if explode is False:
                # ;color=blue,black,brown
                value = f";{name}={','.join(value)}"
            else:
                # ;color=blue;color=black;color=brown
                value = "".join([f";{name}={v}" for v in value])
        elif type_ == "object":
            values = value if isinstance(value, dict) else value.model_dump(mode="json", exclude_unset=True)
            if explode is False:
                # ;color=R,100,G,200,B,150
                value = f";{name}={','.join(f'{k},{v}' for k, v in values.items())}"
            else:
                # ;R=100;G=200;B=150
                value = "".join([f";{k}={v}" for k, v in values.items()])
        return {name: value}

    def _encode__label(
        self, name: str, type_: str, value: Any, schema: "v3xSchemaType", explode: bool
    ) -> dict[str, Any]:
        """
        3.2.5.  Label Expansion with Dot-Prefix: {.var}

        https://www.rfc-editor.org/rfc/rfc6570#section-3.2.5
        """
        if type_ == "string":
            # .blue
            value = f".{value}"
        elif type_ in frozenset(["number", "integer"]):
            value = f".{value!s}"
        elif type_ == "boolean":
            value = f".{json.dumps(value)}"
        elif type_ == "null":
            value = "."
        elif type_ == "array":
            # .blue.black.brown
            value = "." + ".".join(value)
        elif type_ == "object":
            values = value if isinstance(value, dict) else value.model_dump(mode="json", exclude_unset=True)
            if explode:
                # .R=100.G=200.B=150
                value = ".".join([f"{k}={v}" for k, v in values.items()])
            else:
                # .R.100.G.200.B.150
                value = ".".join([f"{k}.{v}" for k, v in values.items()])
            value = "." + value
        else:
            raise ValueError(type_)
        return {name: value}

    @staticmethod
    def _form_member(value: Any) -> Any:
        """an object member, formatted like a form-style scalar"""
        if isinstance(value, bool):
            return json.dumps(value)
        if value is None:
            return ""
        if isinstance(value, (int, float)):
            return str(value)
        return value

    # v3.2+ - form with RFC 6265 syntax and no percent-encoding, as httpx2 sends cookies anyway
    def _encode__cookie(
        self, name: str, type_: str, value: Any, schema: "v3xSchemaType", explode: bool
    ) -> dict[str, Any]:
        return self._encode__form(name, type_, value, schema, explode)

    def _encode__form(
        self, name: str, type_: str, value: Any, schema: "v3xSchemaType", explode: bool
    ) -> dict[str, Any]:
        """
        https://spec.openapis.org/oas/v3.1.0#style-examples

        3.2.8.  Form-Style Query Expansion: {?var}
        3.2.9.  Form-Style Query Continuation: {&var}

        https://www.rfc-editor.org/rfc/rfc6570#section-3.2.8
        """

        if type_ == "string":
            # color=blue
            return {name: value}
        elif type_ in frozenset(["number", "integer"]):
            return {name: str(value)}
        elif type_ == "boolean":
            return {name: json.dumps(value)}
        elif type_ == "null":
            return {name: ""}
        elif type_ == "array":
            assert isinstance(value, (list, tuple))
            if explode is False:
                # color=blue,black,brown
                value = ",".join(map(str, value))
            else:
                # color=blue&color=black&color=brown
                pass
            return {name: value}
        elif type_ == "object":
            values = value if isinstance(value, dict) else value.model_dump(mode="json", exclude_unset=True)

            if explode is False:
                # color=R,100,G,200,B,150
                value = ",".join([f"{k},{v}" for k, v in values.items()])
                return {name: value}
            else:
                # R=100&G=200&B=150 - a cookie value has to be a str
                return {k: self._form_member(v) for k, v in values.items()}
        else:
            raise ValueError(type_)

    def _encode__simple(
        self, name: str, type_: str, value: Any, schema: "v3xSchemaType", explode: bool
    ) -> dict[str, Any]:
        """
        3.2.2.  Simple String Expansion: {var}

        https://www.rfc-editor.org/rfc/rfc6570#section-3.2.2
        """

        if type_ == "string":
            return {name: value}
        elif type_ in frozenset(["number", "integer"]):
            return {name: str(value)}
        elif type_ == "boolean":
            return {name: json.dumps(value)}
        elif type_ == "null":
            return {}
        elif type_ == "array":
            assert isinstance(value, (list, tuple))
            # blue,black,brown
            value = ",".join(map(str, value))
            return {name: value}
        elif type_ == "object":
            values = value if isinstance(value, dict) else value.model_dump(mode="json", exclude_unset=True)
            if explode is False:
                # R,100,G,200,B,150
                value = ",".join([f"{k},{v}" for k, v in values.items()])
            else:
                # R=100,G=200,B=150
                value = ",".join([f"{k}={v}" for k, v in values.items()])
            return {name: value}
        else:
            raise ValueError(type_)

    def _encode__spaceDelimited(
        self, name: str, type_: str, value: Any, schema: "v3xSchemaType", explode: bool
    ) -> dict[str, Any]:
        # blue%20black%20brown
        # R%20100%20G%20200%20B%20150
        return self._encode__Delimited(" ", name, type_, value, schema, explode)

    def _encode__pipeDelimited(
        self, name: str, type_: str, value: Any, schema: "v3xSchemaType", explode: bool
    ) -> dict[str, Any]:
        # blue|black|brown
        # R|100|G|200|B|150
        return self._encode__Delimited("|", name, type_, value, schema, explode)

    def _encode__Delimited(
        self, sep: str, name: str, type_: str, value: Any, schema: "v3xSchemaType", explode: bool
    ) -> dict[str, Any]:
        assert explode is False

        if value is None:
            return {}

        if type_ == "array":
            value = sep.join(map(str, value))
        elif type_ == "object":
            values = value if isinstance(value, dict) else value.model_dump(mode="json", exclude_unset=True)
            value = sep.join([f"{k}{sep}{v}" for k, v in values.items()])
        else:
            raise ValueError(type_)

        return {name: value}

    def _encode__deepObject(
        self, name: str, type_: str, value: Any, schema: "v3xSchemaType", explode: bool
    ) -> dict[str, Any]:
        # explode has no effect for deepObject
        assert type_ == "object"

        if not value:
            return {}

        values = value if isinstance(value, dict) else value.model_dump(mode="json")
        # color[R]=100&color[G]=200&color[B]=150

        def _flatten_dict(data, key_):
            for k, v in data.items():
                key = f"{key_}[{k}]"
                if isinstance(v, MutableMapping):
                    yield from flatten_dict(v, key).items()
                else:
                    yield key, v

        def flatten_dict(d: MutableMapping, key: str = ""):
            return dict(_flatten_dict(d, key))

        values = {**flatten_dict(values, name)}
        return values

    def _encode__querystring(
        self, name: str, type_: str, value: Any, schema: "v3xSchemaType", explode: bool
    ) -> dict[str, Any]:
        values: dict[str, Any] = {}
        assert self.content is not None
        ct = next(iter(self.content.keys()))
        media = self.content[ct]
        if ct == "application/x-www-form-urlencoded":
            from .formdata import parameters_from_urlencoded

            values = parameters_from_urlencoded(value, media)
        elif ct == "application/json":
            values[self._json_document(value)] = None
        else:
            if isinstance(value, BaseModel):
                values[value.model_dump_json()] = None
            elif isinstance(value, str):
                values[value] = ""
            else:
                values[str(value)] = ""
        return values

    def _decode(self, value: str) -> str | list[str] | dict[str, str]:
        schema, style, explode, _ = self._codec()
        if style == "simple":
            return self._decode_simple(value, schema, explode)
        else:
            raise ValueError(f"style {style} can not be decoded")

    def _decode_simple(self, value: str, schema: "v3xSchemaType", explode: bool) -> str | list[str] | dict[str, str]:
        if schema.type == "array":
            return value.split(",")
        elif schema.type == "object":
            if explode is False:
                # R,100,G,200,B,150
                return dict(more_itertools.chunked(value.split(","), 2))
            else:
                # R=100,G=200,B=150
                return {y[0]: y[2] for y in (x.partition("=") for x in value.split(","))}
        else:
            # convert basic type
            return value


class ParameterBase(ObjectExtended, ParameterBase_):
    """
    A `Parameter Object`_ defines a single operation parameter.

    .. _Parameter Object: https://github.com/OAI/OpenAPI-Specification/blob/main/versions/3.0.3.md#external-documentation-object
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
    schema_: Schema | Reference | None = Field(default=None, alias="schema")
    example: Any | None = Field(default=None)
    examples: dict[str, Union["Example", Reference]] = Field(default_factory=dict)

    content: dict[str, "MediaType"] = Field(default_factory=dict)


class _In(enum.StrEnum):
    query = "query"
    header = "header"
    path = "path"
    cookie = "cookie"


class Parameter(ParameterBase, _ParameterCodec):
    name: str = Field()
    in_: _In = Field(alias="in")  # TODO must be one of ["query","header","path","cookie"]

    @model_validator(mode="after")
    def validate_Parameter(self):
        assert self.in_ != "path" or self.required is True, (
            f"Parameter '{self.name}' must be required since it is in the path"
        )
        return self


def encode_parameter(
    name: str,
    value: object,
    style: str | None,
    explode: bool | None,
    allowReserved: bool | None,
    in_: str,
    schema_: Union["SchemaType", "ReferenceType"],
) -> str | bytes:
    if isinstance(value, bytes):
        # a file - the body's model validated it, no style applies to octets
        return value
    p = Parameter.model_validate(
        {"name": name, "style": style, "explode": explode, "allowReserved": allowReserved, "in": in_, "schema": None}
    )
    # the codec handles v30/v31/v32 schemas alike
    p.schema_ = cast(Schema, schema_)
    r = p._encode(name, value)[name]
    if isinstance(r, (int, float, decimal.Decimal, datetime.datetime, datetime.date, datetime.time, uuid.UUID)):
        r = str(r)
    assert isinstance(r, (str, bytes))
    return r


class Header(ParameterBase, _ParameterCodec):
    """

    .. _HeaderObject: https://github.com/OAI/OpenAPI-Specification/blob/main/versions/3.0.3.md#header-object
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
