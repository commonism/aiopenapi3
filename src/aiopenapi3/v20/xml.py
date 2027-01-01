from pydantic import Field

from .general import ObjectExtended


class XML(ObjectExtended):
    """
    A metadata object that allows for more fine-tuned XML model definitions.

    https://spec.openapis.org/oas/v2.0.html#xml-object
    """

    name: str | None = Field(default=None)
    namespace: str | None = Field(default=None)
    prefix: str | None = Field(default=None)
    attribute: bool = Field(default=False)
    wrapped: bool = Field(default=False)
