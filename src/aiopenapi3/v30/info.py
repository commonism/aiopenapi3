from pydantic import Field

from ..base import ObjectExtended


class Contact(ObjectExtended):
    """
    Contact object belonging to an Info object, as described `here`_

    .. _here: https://spec.openapis.org/oas/v3.0.3.html#contact-object
    """

    email: str | None = Field(default=None)
    name: str | None = Field(default=None)
    url: str | None = Field(default=None)


class License(ObjectExtended):
    """
    License object belonging to an Info object, as described `here`_

    .. _here: https://spec.openapis.org/oas/v3.0.3.html#license-object
    """

    name: str = Field(...)
    url: str | None = Field(default=None)


class Info(ObjectExtended):
    """
    An OpenAPI Info object, as defined in `the spec`_.

    .. _here: https://spec.openapis.org/oas/v3.0.3.html#info-object
    """

    title: str = Field(...)
    description: str | None = Field(default=None)
    termsOfService: str | None = Field(default=None)
    license: License | None = Field(default=None)
    contact: Contact | None = Field(default=None)
    version: str = Field(...)
