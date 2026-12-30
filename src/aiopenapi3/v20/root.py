from pydantic import Field

from ..base import ObjectExtended, RootBase
from .general import ExternalDocumentation, Reference
from .info import Info
from .parameter import Parameter
from .paths import PathItem, Paths, Response
from .schemas import Schema
from .security import SecurityRequirement, SecurityScheme
from .tag import Tag


class Root(ObjectExtended, RootBase):
    """
    This is the root document object for the API specification.

    https://github.com/OAI/OpenAPI-Specification/blob/main/versions/2.0.md#swagger-object
    """

    swagger: str = Field(...)
    info: Info = Field(...)
    host: str | None = Field(default=None)
    basePath: str | None = Field(default=None)
    schemes: list[str] = Field(default_factory=list)
    consumes: list[str] = Field(default_factory=list)
    produces: list[str] = Field(default_factory=list)
    paths: Paths = Field(default_factory=lambda: Paths.model_validate({}))
    definitions: dict[str, Schema] = Field(default_factory=dict)
    parameters: dict[str, Parameter] = Field(default_factory=dict)
    responses: dict[str, Response] = Field(default_factory=dict)
    securityDefinitions: dict[str, SecurityScheme] = Field(default_factory=dict)
    security: list[SecurityRequirement] | None = Field(default=None)
    tags: list[Tag] = Field(default_factory=list)
    externalDocs: ExternalDocumentation | None = Field(default=None)

    def _resolve_references(self, api):
        RootBase.resolve(api, self, self, PathItem, Reference)
