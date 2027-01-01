from pydantic import Field

from .general import ObjectExtended


class XML(ObjectExtended):
    """

    .. XML Object: https://spec.openapis.org/oas/v3.0.3.html#xml-object
    """

    name: str | None = Field(default=None)
    namespace: str | None = Field(default=None)
    prefix: str | None = Field(default=None)
    attribute: bool = Field(default=False)
    wrapped: bool = Field(default=False)
