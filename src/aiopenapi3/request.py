import abc
import collections
import contextlib
import json
import logging
import typing
from collections.abc import AsyncGenerator, AsyncIterator, Generator, Iterator, Sequence
from contextlib import aclosing, closing
from typing import Any, NamedTuple, Optional, Union, cast

import httpx2
import pydantic
import yarl

from aiopenapi3.errors import ContentLengthExceededError

from .base import HTTP_METHODS, ReferenceBase
from .errors import OperationIdDuplicationError, RequestError
from .version import __version__

if typing.TYPE_CHECKING:
    from aiopenapi3 import OpenAPI

    from ._types import (
        JSON,
        AuthTypes,
        HTTPMethodType,
        MediaTypeType,
        OperationType,
        ParameterType,
        PathItemType,
        RequestContent,
        RequestData,
        RequestFiles,
        RequestParameters,
        RequestType,
        ResponseDataType,
        ResponseHeadersType,
        RootType,
        SchemaType,
        ServerType,
        TagType,
        v3xPathItemType,
    )

log = logging.getLogger("aiopenapi3.request")


class RequestParameter:
    def __init__(self, url: yarl.URL | str):
        self.url: str = str(url)
        self.auth: AuthTypes | None = None
        self.cookies: dict[str, str] = {}
        #        self.path = {}
        self.params: dict[str, str] = {}
        self.content: RequestContent | None = None
        self.headers: dict[str, str] = {}
        self.data: dict[str, str] = {}  # form-data
        self.files: RequestFiles | None = {}  # form-data files
        self.cert: Any = None


class RequestBase:
    class StreamResponse(NamedTuple):
        headers: "ResponseHeadersType"
        schema: Optional["SchemaType"]
        session: httpx2.Client
        result: httpx2.Response

    class Sequencer:
        def __init__(
            self, headers: "ResponseHeadersType", stream: Iterator["JSON"], model: type[pydantic.BaseModel]
        ) -> None:
            self.headers: ResponseHeadersType = headers
            self.stream: Iterator[JSON] = stream
            self.model = model

        def __iter__(self) -> Iterator:
            return self

        def __next__(self) -> pydantic.BaseModel:
            data: JSON
            for data in self.stream:
                obj = self.model.model_validate(data)
                return obj
            raise StopIteration

    class Response(NamedTuple):
        headers: "ResponseHeadersType"
        data: Any
        result: httpx2.Response

    class Vars(NamedTuple):
        parameters: Optional["RequestParameters"]
        data: Any | None
        context: Any | None
        """
        call provided context data for use in :func:`aiopenapi3.plugin.Message`
        """

    """
    A Request compiles all required information to call an Operation

    Created by :meth:`aiopenapi3.OpenAPI.createRequest`.

    Run a Request via

        - :meth:`~aiopenapi3.request.RequestBase.__call__`
        - :meth:`~aiopenapi3.request.RequestBase.request`
    """

    def __init__(
        self,
        api: "OpenAPI",
        method: "HTTPMethodType",
        path: str,
        operation: "OperationType",
        servers: Sequence["ServerType"] | None,
    ):
        self.api: OpenAPI = api
        """
        OpenAPI object
        """

        self.root = api._root  # pylint: disable=W0212
        """
        API document root
        """

        self.method: HTTPMethodType = method
        """
        HTTP method
        """

        self.path: str = path
        """
        HTTP path
        """

        self.vars: RequestBase.Vars | None = None
        """
        Parameter & Data
        """

        self.operation: OperationType = operation
        """
        associated OpenAPI Operation
        """

        self.req: RequestParameter = RequestParameter(self.path)
        """
        RequestParameter
        """

        self.servers: Sequence[ServerType] | None = servers
        """
        Servers to use for this request
        """

    def __call__(
        self, *args, return_headers: bool = False, context=None, **kwargs
    ) -> Union["JSON", tuple["ResponseHeadersType", "JSON"]]:
        """
        :param args:
        :param return_headers:  if set return a tuple (header, body)
        :param kwargs:
        :return: body or (header, body)
        """
        headers, data, _result = self.request(*args, context=context, **kwargs)  # type: ignore[misc]
        if return_headers:
            return headers, data
        return data

    @property
    def _session_factory_default_args(self) -> dict[str, Any]:
        """
        this is the session factory default arguments,
        the arguments passed to httpx2.Async/Client()

        if you need to pass your own parameters to httpx2.Async/Client use a session factory
        and pass your pararmters to the constructor in addition to these default arguments
        """
        return {"cert": self.req.cert, "auth": self.req.auth, "headers": {"user-agent": f"aiopenapi3/{__version__}"}}

    def _new_session(self) -> httpx2.Client:
        # OpenAPI._init_session_factory pairs Request with a httpx2.Client factory
        return cast(httpx2.Client, self.api._session_factory(**self._session_factory_default_args))

    def _send(
        self, session: httpx2.Client, data: Optional["RequestData"], parameters: Optional["RequestParameters"]
    ) -> httpx2.Response:
        req = self._build_req(session)
        try:
            result = session.send(req, stream=True)
        except Exception as e:
            raise RequestError(self.operation, self, data, parameters) from e
        return result

    @abc.abstractmethod
    def _process_stream(self, result: httpx2.Response) -> tuple["ResponseHeadersType", Optional["SchemaType"]]:
        """
        process response headers
        lookup the schema for the stream
        """
        ...

    @abc.abstractmethod
    def _process_request(self, result: httpx2.Response) -> tuple["ResponseHeadersType", Optional["ResponseDataType"]]:
        """
        process response headers
        lookup Model
        """
        ...

    @abc.abstractmethod
    def _process_sequence(self, result: httpx2.Response) -> tuple["ResponseHeadersType", "MediaTypeType", str]:
        """
        process response headers
        lookup Model
        """
        ...

    @abc.abstractmethod
    def _prepare(self, data: Optional["RequestData"], parameters: Optional["RequestParameters"]) -> None: ...

    @staticmethod
    def _encode_path_params(params: dict[str, Any]) -> dict[str, str]:
        # values are quoted by the parameter codecs, a dot segment would still be removed
        return {k: "%2E" * len(v) if v in (".", "..") else v for k, v in params.items()}

    @staticmethod
    def _sequence_item_schema(media: "MediaTypeType", content_type: str) -> "SchemaType":
        from . import v32

        if not isinstance(media, v32.MediaType) or media.itemSchema is None:
            raise ValueError(f"{content_type} requires an OpenAPI 3.2 Media Type Object with itemSchema")
        return media.itemSchema

    @staticmethod
    def _sequence_array_items(media: "MediaTypeType") -> "SchemaType":
        if (schema := media.schema_) is None or (items := schema.items) is None or isinstance(items, list):
            raise ValueError("application/json requires an array schema with items")
        # a Reference proxies attribute access to its target Schema
        return cast("SchemaType", items)

    def _build_req(self, session: httpx2.Client | httpx2.AsyncClient) -> httpx2.Request:
        url: yarl.URL = self.api.url

        if self.servers:
            server: ServerType = self.api._server_select(self.servers)
            url = self.api._base_url.join(yarl.URL(server.createUrl(self.api._server_variables)))

        req = session.build_request(
            self.method,
            str(url.with_path(url.raw_path.rstrip("/") + self.req.url, encoded=True)),
            headers=self.req.headers,
            cookies=self.req.cookies,
            params=self.req.params,
            content=self.req.content,
            data=self.req.data,
            files=self.req.files,
        )
        return req

    def _raise_on_http_status(self, status_code: int, headers: "ResponseHeadersType", data: pydantic.BaseModel | bytes):
        for exc, (start, end) in self.api.raise_on_http_status:
            if start <= status_code <= end:
                raise exc(status_code, headers, data)

    def request(
        self,
        data: Optional["RequestData"] = None,
        parameters: Optional["RequestParameters"] = None,
        context: Any = None,
    ) -> "RequestBase.Response":
        """
        Sends an HTTP request as described by this Path

        :param data: The request body to send.
        :type data: any, should match content/type
        :param parameters: The path/header/query/cookie parameters required for the operation
        :type parameters: dict{str: str}
        :param context: The request context for use in aiopenapi3.plugin.Message
        :type context: Any
        :return: headers, data, response
        """
        self.vars = RequestBase.Vars(parameters, data, context)
        self._prepare(data, parameters)
        with closing(self._new_session()) as session:
            result = self._send(session, data, parameters)

            if (cl := int(result.headers.get("Content-Length", 0))) > (m := self.api._max_response_content_length):
                raise ContentLengthExceededError(
                    self.operation, cl, f"Content-Length ({cl}) exceeds maximum ({m})", result
                )

            result.read()

        headers, data = self._process_request(result)
        return RequestBase.Response(headers, data, result)

    def stream(
        self,
        data: Optional["RequestData"] = None,
        parameters: Optional["RequestParameters"] = None,
        context: Any = None,
    ) -> "RequestBase.StreamResponse":
        """
        Sends an HTTP request as described by this Path - but do not process the result
          * returns a tuple of Schema, httpx2.Client, httpx2.Response
          * requires closing the Client when done processing the response
          * requires manual processing of the data
          * intended for use with of large results
          * httpx response streaming via Response.iter_bytes()
          * combine with ijson coroutines

        :param data: The request body to send.
        :type data: any, should match content/type
        :param parameters: The path/header/query/cookie parameters required for the operation
        :type parameters: dict{str: str}
        :return: schema, session, response
        """

        self.vars = RequestBase.Vars(parameters, data, context)
        self._prepare(data, parameters)
        session = self._new_session()
        result = self._send(session, data, parameters)
        headers, schema_ = self._process_stream(result)
        return RequestBase.StreamResponse(headers, schema_, session, result)

    @contextlib.contextmanager
    def sequence(  # type: ignore[override]
        self,
        data: Optional["RequestData"] = None,
        parameters: Optional["RequestParameters"] = None,
        context: Any = None,
    ) -> Generator["RequestBase.Sequencer", None, None]:
        self.vars = RequestBase.Vars(parameters, data, context)
        self._prepare(data, parameters)
        session = self._new_session()
        result = self._send(session, data, parameters)
        headers, expected_media, content_type = self._process_sequence(result)

        if content_type in ["application/jsonl", "application/x-ndjson"]:
            """
            https://jsonlines.org/
            https://github.com/ndjson/ndjson-spec
            """
            schema_ = self._sequence_item_schema(expected_media, content_type)

            def iter_json(response: httpx2.Response) -> Iterator["JSON"]:
                for i in response.iter_lines():
                    yield json.loads(i)

        elif content_type == "application/json-seq":
            """
            JSON Text Sequence
            https://datatracker.ietf.org/doc/html/rfc7464
            """
            schema_ = self._sequence_item_schema(expected_media, content_type)
            import jsonseq.decode

            def iter_json(response: httpx2.Response) -> Iterator["JSON"]:
                decoder = jsonseq.decode.JSONSeqDecoder()
                for text in response.iter_text():
                    yield from decoder.decode(text)

        elif content_type == "text/event-stream":
            """
            Server-Sent Events (SSE)
            https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events
            """
            schema_ = self._sequence_item_schema(expected_media, content_type)

            def iter_json(response: httpx2.Response) -> Iterator["JSON"]:
                for chunk in response.iter_text():
                    data_ = ""
                    for line in chunk.splitlines(keepends=True):
                        data_ += line
                        if not data_.endswith(("\r\r", "\n\n", "\r\n\r\n")):
                            continue

                        v: dict[str, JSON] = {}
                        for l in data_.splitlines(keepends=False):
                            if l == "":
                                continue
                            cmd, _, value = l.partition(":")
                            if cmd not in ("event", "data", "id", "retry", ""):
                                # ignore
                                continue
                            v[cmd or "comment"] = value.lstrip()
                        data_ = ""
                        yield v
        elif content_type == "application/json":
            """
            this will iter arrays for OpenAPI 3.x
            """
            schema_ = self._sequence_array_items(expected_media)
            import ijson

            class ReadEventStream:
                """
                Using a AsyncIterator input to feed a coroutine
                """

                def __init__(self, response: httpx2.Response) -> None:
                    self._iter_bytes = response.iter_bytes()

                def read(self, num_bytes: int) -> bytes:
                    if num_bytes == 0:
                        return b""

                    try:
                        return next(self._iter_bytes)
                    except StopIteration:
                        return b""

            def iter_json(response: httpx2.Response) -> Iterator["JSON"]:
                reader = ReadEventStream(response)
                yield from ijson.items(reader, "item")
        else:
            raise NotImplementedError(content_type)

        try:
            """__enter__"""
            stream = iter_json(result)
            yield RequestBase.Sequencer(headers, stream, schema_.get_type())
        finally:
            """__exit__"""
            if not result.is_closed:
                result.close()

    @property
    @abc.abstractmethod
    def data(self) -> Optional["SchemaType"]:
        """
        :return: the Schema for the body
        """
        ...

    @property
    @abc.abstractmethod
    def parameters(self) -> Sequence["ParameterType"]:
        """
        :return: list of :class:`aiopenapi3.base.ParameterBase` which can be used to inspect the required/optional parameters of the requested Operation
        """
        ...


class AsyncRequestBase(RequestBase):
    class StreamResponse(NamedTuple):
        headers: "ResponseHeadersType"
        schema: Optional["SchemaType"]
        session: httpx2.AsyncClient
        result: httpx2.Response

    class Sequencer:
        def __init__(
            self, headers: "ResponseHeadersType", stream: AsyncIterator["JSON"], model: type[pydantic.BaseModel]
        ) -> None:
            self.headers: ResponseHeadersType = headers
            self.stream: AsyncIterator[JSON] = stream
            self.model = model

        def __aiter__(self) -> AsyncIterator:
            return self

        async def __anext__(self) -> pydantic.BaseModel:
            data: JSON
            async for data in self.stream:
                obj = self.model.model_validate(data)
                return obj
            raise StopAsyncIteration

    async def __call__(  # type: ignore[override]
        self, *args, return_headers: bool = False, context: Any = None, **kwargs
    ) -> Union["JSON", tuple["ResponseHeadersType", "JSON"]]:
        headers, data, _result = await self.request(*args, context=context, **kwargs)  # type: ignore [misc]
        if return_headers:
            return headers, data
        return data

    def _new_session(self) -> httpx2.AsyncClient:  # type: ignore[override]
        # OpenAPI._init_session_factory pairs AsyncRequest with a httpx2.AsyncClient factory
        return cast(httpx2.AsyncClient, self.api._session_factory(**self._session_factory_default_args))

    async def _send(  # type: ignore[override]
        self, session: httpx2.AsyncClient, data: Optional["RequestData"], parameters: Optional["RequestParameters"]
    ) -> httpx2.Response:
        req = self._build_req(session)
        try:
            result = await session.send(req, stream=True)
        except Exception as e:
            raise RequestError(self.operation, self, data, parameters or {}) from e
        return result

    async def request(  # type: ignore[override]
        self,
        data: Optional["RequestData"] = None,
        parameters: Optional["RequestParameters"] = None,
        context: Any = None,
    ) -> "RequestBase.Response":
        self.vars = RequestBase.Vars(parameters, data, context)
        self._prepare(data, parameters)
        async with aclosing(self._new_session()) as session:
            result = await self._send(session, data, parameters)

            if (cl := int(result.headers.get("Content-Length", 0))) > (m := self.api._max_response_content_length):
                raise ContentLengthExceededError(
                    self.operation, cl, f"Content-Length ({cl}) exceeds maximum ({m})", result
                )

            await result.aread()

        headers, data = self._process_request(result)
        return RequestBase.Response(headers, data, result)

    async def stream(  # type: ignore[override]
        self,
        data: Optional["RequestData"] = None,
        parameters: Optional["RequestParameters"] = None,
        context: Any = None,
    ) -> "AsyncRequestBase.StreamResponse":
        self.vars = RequestBase.Vars(parameters, data, context)
        self._prepare(data, parameters)
        session = self._new_session()
        result = await self._send(session, data, parameters)
        headers, schema_ = self._process_stream(result)
        return AsyncRequestBase.StreamResponse(headers, schema_, session, result)

    @contextlib.asynccontextmanager
    async def sequence(  # type: ignore[override]
        self,
        data: Optional["RequestData"] = None,
        parameters: Optional["RequestParameters"] = None,
        context: Any = None,
    ) -> AsyncGenerator["AsyncRequestBase.Sequencer", None]:
        self.vars = RequestBase.Vars(parameters, data, context)
        self._prepare(data, parameters)
        session = self._new_session()
        result = await self._send(session, data, parameters)
        headers, expected_media, content_type = self._process_sequence(result)

        if content_type in ["application/jsonl", "application/x-ndjson"]:
            """
            https://jsonlines.org/
            https://github.com/ndjson/ndjson-spec
            """
            schema_ = self._sequence_item_schema(expected_media, content_type)

            async def aiter_json(response: httpx2.Response) -> AsyncIterator["JSON"]:
                async for i in response.aiter_lines():
                    yield json.loads(i)

        elif content_type == "application/json-seq":
            """
            JSON Text Sequence
            https://datatracker.ietf.org/doc/html/rfc7464
            """
            schema_ = self._sequence_item_schema(expected_media, content_type)
            import jsonseq.decode

            async def aiter_json(response: httpx2.Response) -> AsyncIterator["JSON"]:
                decoder = jsonseq.decode.JSONSeqDecoder()
                async for text in response.aiter_text():
                    for obj in decoder.decode(text):
                        yield obj

        elif content_type == "text/event-stream":
            """
            Server-Sent Events (SSE)
            https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events
            https://html.spec.whatwg.org/multipage/server-sent-events.html#parsing-an-event-stream
            https://github.com/mpetazzoni/sseclient/blob/main/sseclient/__init__.py#L36
            """
            schema_ = self._sequence_item_schema(expected_media, content_type)

            async def aiter_json(response: httpx2.Response) -> AsyncIterator["JSON"]:

                async for chunk in response.aiter_text():
                    data_ = ""
                    for line in chunk.splitlines(keepends=True):
                        data_ += line
                        if not data_.endswith(("\r\r", "\n\n", "\r\n\r\n")):
                            continue

                        v: dict[str, JSON] = {}
                        for l in data_.splitlines(keepends=False):
                            if l == "":
                                continue
                            cmd, _, value = l.partition(":")
                            if cmd not in ("event", "data", "id", "retry", ""):
                                # ignore
                                continue
                            v[cmd or "comment"] = value.lstrip()
                        data_ = ""
                        yield v
        elif content_type == "application/json":
            """
            this will iter arrays for OpenAPI 3.x
            """

            schema_ = self._sequence_array_items(expected_media)
            import ijson

            class ReadEventStream:
                """
                Using a AsyncIterator input to feed a coroutine
                """

                def __init__(self, response: httpx2.Response) -> None:
                    self._aiter_bytes = response.aiter_bytes()

                async def read(self, num_bytes: int) -> bytes:
                    if num_bytes == 0:
                        return b""

                    try:
                        return await anext(self._aiter_bytes)
                    except StopAsyncIteration:
                        return b""

            async def aiter_json(response: httpx2.Response) -> AsyncIterator["JSON"]:
                reader = ReadEventStream(response)
                async for item in ijson.items(reader, "item"):
                    yield item
        else:
            raise NotImplementedError(content_type)

        try:
            """__aenter__"""
            stream = aiter_json(result)
            yield AsyncRequestBase.Sequencer(headers, stream, schema_.get_type())
        finally:
            """__aexit__"""
            await session.aclose()


class OperationIndex:
    class OperationTag:
        def __init__(self, oi: "OperationIndex") -> None:
            self._oi = oi
            self._operations: dict[str, tuple[str, str, OperationType, Sequence[ServerType] | None]] = {}
            self._tags: dict[str, OperationIndex.OperationTag] = {}

        def __getattr__(self, item: str) -> "RequestType":
            if item in self._operations:
                (method, path, op, servers) = self._operations[item]
                return self._oi._api._createRequest(self._oi._api, method, path, op, servers)
            else:
                # a nested tag - typed as the common case, a Request
                return cast("RequestType", self._tags[item])

    class Iter:
        def __init__(self, api: "OpenAPI", use_operation_tags: bool):
            self.operations: list[str] = []
            self.r: Iterator[int]
            pi: PathItemType
            for pi in api.paths.values():
                op: OperationType
                if pi.ref:
                    #                    pi = pi.ref._target
                    pi = cast("PathItemType", cast(ReferenceBase, pi.ref)._target)

                for method in pi.model_fields_set & HTTP_METHODS:
                    op = getattr(pi, method)
                    if op.operationId is None:
                        continue
                    if use_operation_tags and op.tags:
                        for tag in op.tags:
                            tags = []
                            while tag:
                                tags.append(tag)
                                tag = api._operationindex.tag(tag)
                                tag = getattr(tag, "parent", None)
                            self.operations.append(f"{'.'.join(tags[::-1])}.{op.operationId}")
                    else:
                        self.operations.append(op.operationId)

                if hasattr(pi, "additionalOperations"):  # v32 # noqa: SIM102
                    if pi.additionalOperations:
                        for method, op in pi.additionalOperations.items():
                            if op.operationId is None:
                                continue
                            if use_operation_tags and op.tags:
                                for tag in op.tags:
                                    tags = []
                                    while tag:
                                        tags.append(tag)
                                        tag = api._operationindex.tag(tag)
                                        tag = getattr(tag, "parent", None)

                                    self.operations.append(f"{'.'.join(tags[::-1])}.{op.operationId}")
                            else:
                                self.operations.append(op.operationId)

            self.r = iter(range(len(self.operations)))

        def __iter__(self):
            return self

        def __next__(self):
            return self.operations[next(self.r)]

    def __init__(self, api: "OpenAPI", use_operation_tags: bool):
        self._api: OpenAPI = api
        self._root: RootType = api._root

        self._operations: dict[str, tuple[str, str, OperationType, Sequence[ServerType] | None]] = {}
        self._tags: dict[str, OperationIndex.OperationTag] = collections.defaultdict(
            lambda: OperationIndex.OperationTag(self)
        )
        pi: PathItemType
        for path, pi in self._root.paths.items():
            op: OperationType
            servers: Sequence[ServerType] | None
            if pi.ref:
                # _resolve_references replaced the $ref string with a Reference
                pi = cast("PathItemType", cast(ReferenceBase, pi.ref)._target)
            for method in pi.model_fields_set & HTTP_METHODS:
                op = getattr(pi, method)
                if op.operationId is None:
                    continue
                operationId = op.operationId.replace(" ", "_")
                # v20 does not have server
                if hasattr(op, "servers"):
                    servers = op.servers or cast("v3xPathItemType", pi).servers or None
                else:
                    servers = None
                item = (method, path, op, servers)

                if use_operation_tags and op.tags:
                    for tag in op.tags:
                        tree: list[str] = []
                        t: str | None = tag
                        v: TagType | None
                        while t:
                            tree.append(t)
                            if (v := self.tag(t)) is None:
                                break
                            t = getattr(v, "parent", None)
                            if t in tree:
                                break

                        x = self
                        for t in tree[::-1]:
                            if t not in x._tags:
                                x._tags[t] = OperationIndex.OperationTag(self)
                            x = x._tags[t]

                        if (other := x._operations.get(operationId, None)) is not None:
                            raise OperationIdDuplicationError(operationId, [item, other])
                        x._operations[operationId] = item

                else:
                    if (other := self._operations.get(operationId, None)) is not None:
                        raise OperationIdDuplicationError(operationId, [item, other])
                    self._operations[operationId] = item

            if hasattr(pi, "additionalOperations"):  # v32 # noqa: SIM102
                if pi.additionalOperations:
                    for method, op in pi.additionalOperations.items():
                        if op.operationId is None:
                            continue
                        operationId = op.operationId.replace(" ", "_")
                        servers = op.servers or cast("v3xPathItemType", pi).servers or None
                        item = (method, path, op, servers)
                        if use_operation_tags and op.tags:
                            for tag in op.tags:
                                if (other := self._tags[tag]._operations.get(operationId, None)) is not None:
                                    raise OperationIdDuplicationError(operationId, [item, other])
                                self._tags[tag]._operations[operationId] = item
                        else:
                            if (other := self._operations.get(operationId, None)) is not None:
                                raise OperationIdDuplicationError(operationId, [item, other])
                            self._operations[operationId] = item

        # convert to dict as pickle does not like local functions
        self._tags = dict(self._tags)
        self._use_operation_tags = use_operation_tags

    def __getattr__(self, item: str) -> "RequestType":
        """
        the sad smiley interface

        :param item: the operationId
        :return:
        """
        if self._use_operation_tags and item in self._tags:
            # a tag - typed as the common case, a Request
            return cast("RequestType", self._tags[item])
        elif item in self._operations:
            (method, path, op, servers) = self._operations[item]
            return self._api._createRequest(self._api, method, path, op, servers)
        else:
            raise KeyError(f"operationId {item} not found in tags or operations")

    def __getitem__(self, item: str | tuple[str, "HTTPMethodType"]) -> "RequestType":
        """
        index operator interface
        access operations by operationId or (path, method)

        :param item: operationId or tuple of path & method
        :return:
        """
        return getattr(self, item) if isinstance(item, str) else self._api.createRequest(item)

    def __iter__(self) -> Iter:
        return self.Iter(self._api, self._use_operation_tags)

    def __getstate__(self):
        return self.__dict__

    def __setstate__(self, values):
        self.__dict__.update(values)

    def tag(self, name: str):
        for tag in self._api._root.tags:
            if tag.name == name:
                break
        else:
            return None
        return tag
