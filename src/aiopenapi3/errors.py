import dataclasses
import typing
from collections.abc import Mapping, Sequence
from typing import Optional, Union

import httpx2
import pydantic

if typing.TYPE_CHECKING:
    from ._types import (
        ExpectedType,
        HeaderType,
        OperationType,
        ReferenceType,
        RequestData,
        RequestParameters,
        ResponseHeadersType,
        SchemaType,
        ServerType,
    )
    from .request import RequestBase


class ErrorBase(Exception):
    pass


class WarningBase(UserWarning):
    pass


class DiscriminatorWarning(WarningBase):
    pass


class SpecError(ErrorBase, ValueError):
    """
    This error class is used when an invalid format is found while parsing an
    object in the spec.
    """

    def __init__(self, message, element=None):
        self.message = message
        self.element = element


class ReferenceResolutionError(SpecError):
    """
    This error class is used when resolving a reference fails, usually because
    of a malformed path in the reference.
    """

    def __init__(self, message, element=None):
        super().__init__(message, element)
        self.document = None


@dataclasses.dataclass
class OperationParameterValidationError(SpecError):
    """
    The operations parameters do not match the path parameters
    """

    path: str
    method: str
    operationid: str
    message: str


@dataclasses.dataclass
class OperationIdDuplicationError(SpecError):
    """
    The OperationId is not unique
    """

    operationid: str
    paths: list[tuple[str, str, object, Sequence["ServerType"] | None]]


class ParameterFormatError(SpecError):
    """
    The specified parameter encoding is invalid for the parameter family
    """


class HTTPError(ErrorBase):
    pass


@dataclasses.dataclass(repr=False)
class RequestError(HTTPError):
    operation: Optional["OperationType"]
    request: Optional["RequestBase"]
    data: Optional["RequestData"]
    parameters: Optional["RequestParameters"]

    def __str__(self):
        if self.request:
            return f"<{self.__class__.__name__} {self.operation.operationId}/{self.request.method}#{self.request.path}>"
        else:
            return f"<{self.__class__.__name__}>"


class ResponseError(HTTPError):
    """the response can not be processed accordingly"""

    def __repr__(self):
        if hasattr(self, "__cause__"):
            return f"<{self.__class__} {self.__cause__.__repr__()}"
        else:
            return super().__repr__()

    def __str__(self):
        return f"<{self.__class__.__name__} {self.response.request.method} '{self.response.request.url.path}' ({self.operation.operationId})>"


@dataclasses.dataclass(repr=False)
class ContentLengthExceededError(ResponseError):
    """The Content-Length exceeds our Limits"""

    operation: "OperationType"
    content_length: int
    message: str
    response: httpx2.Response


@dataclasses.dataclass(repr=False)
class ContentTypeError(ResponseError):
    """The content-type is unexpected"""

    operation: "OperationType"
    content_type: str | None
    message: str
    response: httpx2.Response

    def __str__(self):
        return f"""<{self.__class__.__name__} {self.response.request.method} '{self.response.request.url.path}' ({self.operation.operationId})>
            {self.content_type}"""


@dataclasses.dataclass(repr=False)
class HTTPStatusError(ResponseError):
    """The HTTP Status is unexpected"""

    operation: "OperationType"
    http_status: int
    message: str
    response: httpx2.Response

    def __str__(self):
        return f"""<{self.__class__.__name__} {self.response.request.method} '{self.response.request.url.path}' ({self.operation.operationId})>
            {self.http_status}"""


@dataclasses.dataclass(repr=False)
class ResponseDecodingError(ResponseError):
    """the json decoder failed"""

    operation: "OperationType"
    data: str
    response: httpx2.Response


@dataclasses.dataclass(repr=False)
class ResponseSchemaError(ResponseError):
    """the response data does not match the schema"""

    operation: "OperationType"
    expectation: "ExpectedType"
    schema: Optional["SchemaType"]
    response: httpx2.Response
    exception: Exception | None

    def __str__(self):
        return f"""<{self.__class__.__name__} {self.response.request.method} '{self.response.request.url.path}' ({self.operation.operationId})
        {self.exception}>"""


@dataclasses.dataclass(repr=False)
class HeadersMissingError(ResponseError):
    """the response is missing required header/s"""

    operation: "OperationType"
    missing: Mapping[str, Union["HeaderType", "ReferenceType"]]
    response: httpx2.Response

    def __str__(self):
        return f"""<{self.__class__.__name__} {self.response.request.method} '{self.response.request.url.path}' ({self.operation.operationId})
        {self.missing}>"""


@dataclasses.dataclass(repr=False)
class HTTPStatusIndicatedError(HTTPError):
    """The HTTP Status is 4xx or 5xx"""

    status_code: int
    headers: "ResponseHeadersType"
    data: pydantic.BaseModel

    def __str__(self):
        return f"""<{self.__class__.__name__} {self.status_code} {self.data} {self.headers}>"""


@dataclasses.dataclass(repr=False)
class HTTPClientError(HTTPStatusIndicatedError):
    """response code 4xx"""


@dataclasses.dataclass(repr=False)
class HTTPServerError(HTTPStatusIndicatedError):
    """response code 5xx"""
