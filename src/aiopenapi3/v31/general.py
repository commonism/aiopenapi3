import typing
from typing import Any, Union

from pydantic import AnyUrl, ConfigDict, Field, PrivateAttr

from ..base import ObjectBase, ObjectExtended, ReferenceBase

if typing.TYPE_CHECKING:
    from .paths import Parameter, PathItem
    from .schemas import Schema


class ExternalDocumentation(ObjectExtended):
    """
    An `External Documentation Object`_ references external resources for extended
    documentation.

    .. _External Documentation Object: https://github.com/OAI/OpenAPI-Specification/blob/main/versions/3.1.0.md#external-documentation-object
    """

    url: AnyUrl = Field(...)
    description: str | None = Field(default=None)


class Reference(ObjectBase, ReferenceBase):
    """
    A `Reference Object`_ designates a reference to another node in the specification.

    .. _Reference Object: https://github.com/OAI/OpenAPI-Specification/blob/main/versions/3.1.0.md#reference-object
    """

    ref: str = Field(alias="$ref")
    summary: str | None = Field(default=None)
    description: str | None = Field(default=None)

    _target: Union["Schema", "Parameter", "Reference", "PathItem", None] = PrivateAttr(default=None)

    model_config = ConfigDict(
        # """This object cannot be extended with additional properties and any properties added SHALL be ignored."""
        extra="ignore"
    )

    def __getattr__(self, item: str) -> Any:
        if item != "_target" and not item.startswith("__pydantic_private__"):
            return getattr(self._target, item)
        else:
            return super().__getattr__(item)  # type: ignore[misc]  # pydantic defines it outside TYPE_CHECKING

    def __setattr__(self, item, value):
        if item != "_target" and not item.startswith("__pydantic_private__"):
            setattr(self._target, item, value)
        else:
            super().__setattr__(item, value)
