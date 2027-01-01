from pydantic import Field

from ..base import ObjectExtended
from .general import ExternalDocumentation


class Tag(ObjectExtended):
    """
    Allows adding meta data to a single tag that is used by the Operation Object. It is not mandatory to have a Tag Object per tag used there.

    .. _Tag Object: https://spec.openapis.org/oas/v2.0.html#tag-object
    """

    name: str = Field(...)
    description: str | None = Field(default=None)
    externalDocs: ExternalDocumentation | None = Field(default=None)
