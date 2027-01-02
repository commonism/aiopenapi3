import builtins
import keyword
import re
import typing
import urllib.parse
import uuid
import warnings
from collections.abc import Sequence
from pathlib import Path
from typing import Any, ForwardRef, Literal, TypeGuard, TypeVar, Union, cast

from pydantic import AnyUrl, BaseModel, ConfigDict, Field, PrivateAttr, RootModel, model_validator

from .errors import OperationParameterValidationError, ReferenceResolutionError
from .json import JSONPointer, JSONReference

if typing.TYPE_CHECKING:
    from aiopenapi3 import OpenAPI

    from ._types import (
        DiscriminatorType,
        ParameterType,
        PathItemType,
        ReferenceType,
        SchemaType,
        v3xParameterType,
        v3xSchemaType,
    )

HTTP_METHODS = frozenset(["get", "delete", "head", "post", "put", "patch", "trace", "query"])


class ObjectBase(BaseModel):
    """
    The base class for all schema objects.  Includes helpers for common schema-related functions.
    """

    model_config = ConfigDict(extra="forbid")


class ObjectExtended(ObjectBase):
    extensions: Any | None = Field(default=None)

    @model_validator(mode="before")
    def validate_ObjectExtended_extensions(cls, values):
        """
        FIXME
        https://spec.openapis.org/oas/v3.0.3.html#specification-extensions
        :param values:
        :return: values
        """
        if values is None:
            return None
        if not isinstance(values, dict):
            return values
        e = {}
        rm = set()
        for k, v in values.items():
            if k.startswith("x-"):
                e[k[2:]] = v
                rm.add(k)
        if len(e):
            for i in rm:
                del values[i]
            if "extensions" in values:
                raise ValueError("extensions")
            values["extensions"] = e

        return values


class PathsBase(ObjectBase):
    extensions: dict[str, Any]

    @property
    def _paths(self):
        return self.paths

    def __getitem__(self, item):
        return self.paths[item]

    def items(self):
        return self.paths.items()

    def values(self):
        return self.paths.values()


class PathItemBase:
    #    parameters: Optional[List[Union["ParameterBase", "ReferenceBase"]]]
    parameters: list[Any]


class RootBase:
    @staticmethod
    def resolve(api: "OpenAPI", root: "RootBase", obj, _PathItem, _Reference):
        from . import v20, v30, v31, v32

        def replaceSchemaReference(data):
            def replace(ivalue):
                if not isinstance(ivalue, SchemaBase):
                    return ivalue
                ir = getattr(ivalue, "ref", None)
                if not ir:
                    return ivalue
                return _Reference.model_construct(ref=ir)

            if isinstance(data, list):
                for idx, _item in enumerate(data):
                    n = replace(_item)
                    if _item != n:
                        data[idx] = n

            elif isinstance(data, dict):
                new = {}
                for _k, _v in data.items():
                    n = replace(_v)  # Swagger 2.0 Schema.ref resolver …
                    if _v != n:
                        _v = n
                        new[_k] = _v
                if new:
                    data.update(new)

        if isinstance(obj, ObjectBase):
            for slot in filter(lambda x: not x.startswith("_") or x == "__root__", obj.model_fields_set):
                value = getattr(obj, slot)
                if value is None:
                    continue
                if isinstance(value, (int, bool, float)):
                    continue

                # v3.1 - Schema $ref
                if isinstance(root, (v20.root.Root, v30.root.Root, v31.root.Root, v32.root.Root)):  # noqa: SIM102
                    if isinstance(value, SchemaBase):  # noqa: SIM102
                        if (r := getattr(value, "ref", None)) and not isinstance(r, ReferenceBase):
                            value = _Reference.model_construct(ref=r)
                            setattr(obj, slot, value)

                if isinstance(root, (v30.root.Root, v31.root.Root, v32.root.Root)):  # noqa: SIM102
                    if isinstance(value, (v30.Discriminator, v31.Discriminator, v32.Discriminator)):
                        """
                        Discriminated Unions - implementing undefined behavior
                        sub-schemas not having the discriminated property "const" or enum or mismatching the mapping
                        are a problem
                        pydantic requires these to be mapping Literal and unique
                        creating a separate Model for the sub-schema with the mapping Literal is possible
                        but makes using them horrible

                        we warn about it and force feed the mapping Literal to make it work
                        """

                        if not value.mapping:
                            value.mapping = {}

                            # oneOf/anyOf may not have been visited yet - v3.1 $ref entries are still Schemas
                            for items in (getattr(obj, "oneOf", None), getattr(obj, "anyOf", None)):
                                if items:
                                    replaceSchemaReference(items)

                            for v in getattr(obj, "oneOf", []) + getattr(obj, "anyOf", []):
                                k = Path(JSONReference.split(v.ref)[1]).parts[-1]
                                value.mapping[k] = v

                        for k, v in value.mapping.items():
                            if not isinstance(v, _Reference):
                                if (
                                    "#" not in v
                                    and "/" not in v
                                    and root.components
                                    and root.components.schemas
                                    and v in root.components.schemas
                                ):
                                    api.log.warning(f"Discriminator mapping using Schema name {v} is not recommended.")
                                    value.mapping[k] = _Reference.model_construct(ref=f"#/components/schemas/{v}")
                                else:
                                    value.mapping[k] = _Reference.model_construct(ref=v)
                            else:
                                if v._target is None:
                                    continue
                                from . import errors
                                from .model import Model

                                if "object" not in (t := sorted(Model.types(v._target))):
                                    raise errors.SpecError(f"Discriminated Union on a schema with types {t}")

                                if (p := v.properties.get(value.propertyName, None)) is None:
                                    # Warning Model 'Volume' needs a discriminator field for key 'type'
                                    p = v.properties[value.propertyName] = v._target.__class__(
                                        type="string", additionalProperties=False, enum=[k]
                                    )

                                if (c := getattr(p, "const", None)) is None and len(p.enum or []) == 0:
                                    warnings.warn(
                                        f"Discriminated Union member {v.ref} without const/enum key property {value.propertyName}",
                                        category=errors.DiscriminatorWarning,
                                    )
                                    v.properties[value.propertyName].enum = [k]
                                else:
                                    if c and c != k:
                                        warnings.warn(
                                            f"Discriminated Union member key property const mismatches property mapping {c} != {k}",
                                            category=errors.DiscriminatorWarning,
                                        )
                                        v.properties[value.propertyName].const = k
                                    if p.enum and (len(p.enum) != 1 or p.enum[0] != k):
                                        warnings.warn(
                                            f"Discriminated Union member key property enum mismatches property mapping {p.enum[0]} != {k}",
                                            category=errors.DiscriminatorWarning,
                                        )
                                        v.properties[value.propertyName].enum = [k]

                if not isinstance(value, ReferenceBase):
                    """
                    ref fields embedded in objects -> replace the object with a Reference object

                    PathItem Ref is ambiguous
                    https://github.com/OAI/OpenAPI-Specification/issues/2635
                    """
                    if isinstance(root, (v20.root.Root, v30.root.Root, v31.root.Root, v32.root.Root)):  # noqa: SIM102
                        if isinstance(obj, _PathItem) and slot == "ref":
                            ref = _Reference.model_construct(ref=value)
                            ref._target = api.resolve_jr(root, obj, ref)
                            setattr(obj, slot, ref)

                value = getattr(obj, slot)

                if isinstance(value, PathsBase):
                    value.items()
                    value = value._paths

                if isinstance(value, (str, int, float)):  # , datetime.datetime, datetime.date)):
                    continue
                elif isinstance(value, AnyUrl):
                    pass
                elif isinstance(value, _Reference):
                    value._target = api.resolve_jr(root, obj, value)
                elif issubclass(type(value), ObjectBase) or isinstance(value, (dict, list)):
                    # otherwise, continue resolving down the tree
                    RootBase.resolve(api, root, value, _PathItem, _Reference)
                else:
                    raise TypeError(type(value), value)
        elif isinstance(obj, dict):
            if isinstance(root, (v20.root.Root, v31.root.Root, v32.root.Root)):
                """
                Resolving/Replacing Swagger 2.0 nested Schema.ref
                Schema.properties[name] -> Schema.ref ==> Schema.properties[name] -> Reference
                """
                replaceSchemaReference(obj)

            for k, v in obj.items():
                if isinstance(v, _Reference):
                    if v.ref:
                        v._target = api.resolve_jr(root, obj, v)
                elif isinstance(v, (ObjectBase, dict, list)):
                    RootBase.resolve(api, root, v, _PathItem, _Reference)

        elif isinstance(obj, list):
            if isinstance(root, (v20.root.Root, v31.root.Root, v32.root.Root)):
                replaceSchemaReference(obj)

            # if it's a list, resolve its item's references
            for item in obj:
                if isinstance(item, _Reference):
                    item._target = api.resolve_jr(root, obj, item)
                elif isinstance(item, (ObjectBase, dict, list)):
                    RootBase.resolve(api, root, item, _PathItem, _Reference)

    def _resolve_references(self, api):
        """
        Resolves all reference objects below this object and notes their original
        value was a reference.
        """
        # RootBase.resolve(api, self, self, None, None)
        raise NotImplementedError("specific")

    def resolve_jp(self, jp):
        """
        Given a $ref path, follows the document tree and returns the given attribute.

        :param jp: The path down the spec tree to follow
        :type jp: str #/foo/bar

        :returns: The node requested
        :rtype: ObjectBase
        :raises ValueError: if the given path is not valid
        """
        path = jp.split("/")[1:]
        node = self

        for idx, part in enumerate(path, start=1):
            part = JSONPointer.decode(part)

            if isinstance(node, PathsBase):  # forward
                node = node._paths  # will be dict

            if isinstance(node, dict):
                if part not in node:  # pylint: disable=unsupported-membership-test
                    raise ReferenceResolutionError(f"Invalid path {path[:idx]} in Reference")
                node = node.get(part)
            elif isinstance(node, list):
                node = node[int(part)]
            elif isinstance(node, ObjectBase):
                part = Model.nameof(part)
                if isinstance(node, ReferenceBase) and node._target is None:
                    """unresolved reference - requires resolving the reference first"""
                    return node
                if not hasattr(node, part):
                    raise ReferenceResolutionError(f"Invalid path {path[:idx]} in Reference")
                node = getattr(node, part)
            else:
                raise ReferenceResolutionError(f"Invalid node {node} in Reference {path[:idx]}")

        return node


class ReferenceBase:
    ref: str
    _target: Union["SchemaType", "ParameterType", "ReferenceType", "PathItemType", None]


_T = TypeVar("_T")


def _follow(r: Any, t: type[_T]) -> _T:
    """r, or the target of the references it leads through - a t"""
    seen: set[int] = set()
    ref: str | None = None
    while isinstance(r, ReferenceBase) and not isinstance(r, t):
        # resolving leaves a Reference to itself in place
        if id(r) in seen:
            raise ReferenceResolutionError(f"{r.ref}: leads back to itself")
        seen.add(id(r))
        ref, r = r.ref, r._target
    if not isinstance(r, t):
        raise TypeError(f"{ref}: {type(r).__name__}, not {t.__name__}")
    return r


def _pathitem(pi: Any) -> Any:
    """
    the Path Item pi leads to - through References and Path Items with a $ref of their own
    a $ref to another kind of object, or back to one passed, ends there - as one step did
    """
    passed: set[int] = set()
    while id(pi) not in passed:
        passed.add(id(pi))
        if isinstance(pi, ReferenceBase):
            pi = pi._target
        elif isinstance(pi, PathItemBase) and (ref := getattr(pi, "ref", None)):
            pi = ref
        else:
            break
    return pi


class ParameterBase:
    @staticmethod
    def _encode_path_param(value: Any) -> str:
        # RFC 6570 - everything but unreserved, style delimiters are added after quoting
        # bytes - format: binary, the octets are percent-encoded
        return urllib.parse.quote(value if isinstance(value, bytes) else str(value), safe="")


class DiscriminatorBase:
    pass


#    propertyName: str
#    mapping: Dict[str, str] = Field(default_factory=dict)


class SchemaBase(BaseModel):
    """
    The Base for the Schema
    """

    _model_type: type["BaseModel"] | None = PrivateAttr(default=None)
    """
    use to store _the_ model
    """

    _model_types: list[type["BaseModel"]] = PrivateAttr(default_factory=list)
    """
    sub-schemas add the properties of the parent to the model of the subschemas

    e.g.:

    A:
      type: object
      allOf:
      - B
      - C
      properties:
        data: str

    has to add 'A.data' to B - making B(&A) incompatible to B
    same for C

    A = Union[B(&A)|C(&A)]

    _model_types is used to store these different model representations of the same schema
    """

    _identity: str | None = PrivateAttr(default=None)
    """
    The _identity attribute is set during OpenAPI.__init__ and used to create the class name in get_type()
    """

    #    items: Optional[Union["SchemaType", List["SchemaType"]]]

    def __getstate__(self):
        """
        pickle can't do the _model_type - remove from pydantic's __getstate__
        :return:
        """
        r = BaseModel.__getstate__(self)
        for k, v in {"_model_type": None, "_model_types": []}.items():
            if k in r["__pydantic_private__"]:
                r["__pydantic_private__"] = r["__pydantic_private__"].copy()
                r["__pydantic_private__"][k] = v
        return r

    def _get_identity(self, prefix="XLS", name=None):
        if self._identity is None:
            if name:
                n = re.sub(r"\W", "_", name, flags=re.ASCII)
            else:
                n = str(uuid.uuid4()).replace("-", "_")

            try:
                # n = re.sub(r"^([0-9]+)(.*)", r"CLS\1\2", n)
                int(n[0])
                n += "_"
            except ValueError:
                pass

            if keyword.iskeyword(n) or hasattr(builtins, n):
                n += "_"

            if n != name:
                self._identity = f"{prefix}{n}"
            else:
                self._identity = name
        return self._identity

    def set_type(
        self,
        names: list[str] | None = None,
        discriminators: Sequence[DiscriminatorBase] | None = None,
        extra: list["SchemaBase"] | None = None,
    ) -> type[BaseModel]:
        from .model import Model

        if extra is None or extra == []:
            self._model_type = Model.from_schema(
                cast("SchemaType", self), names, cast(list["DiscriminatorType"], discriminators)
            )
            return self._model_type
        else:
            identity = self._identity
            self._identity = f"{identity}.c{len(self._model_types)}"
            r = Model.from_schema(
                cast("SchemaType", self),
                names,
                cast(list["DiscriminatorType"], discriminators),
                cast(list["SchemaType"], extra),
            )
            self._model_types.append(r)
            self._identity = identity
            return r

    @typing.overload
    def get_type(
        self,
        names: list[str] | None = None,
        discriminators: Sequence[DiscriminatorBase] | None = None,
        extra: list["SchemaBase"] | None = None,
        fwdref: Literal[False] = False,
    ) -> type[BaseModel]: ...

    @typing.overload
    def get_type(
        self,
        names: list[str] | None = None,
        discriminators: Sequence[DiscriminatorBase] | None = None,
        extra: list["SchemaBase"] | None = None,
        *,
        fwdref: Literal[True],
    ) -> ForwardRef: ...

    @typing.overload
    def get_type(
        self,
        names: list[str] | None = None,
        discriminators: Sequence[DiscriminatorBase] | None = None,
        extra: list["SchemaBase"] | None = None,
        fwdref: bool = False,
    ) -> type[BaseModel] | ForwardRef: ...

    def get_type(
        self,
        names: list[str] | None = None,
        discriminators: Sequence[DiscriminatorBase] | None = None,
        extra: list["SchemaBase"] | None = None,
        fwdref: bool = False,
    ) -> type[BaseModel] | ForwardRef:
        if fwdref:
            if "module" in ForwardRef.__init__.__code__.co_varnames:
                # FIXME Python < 3.9 compat
                return ForwardRef(f'__types["{self._get_identity("FWD")}"]', module="aiopenapi3.me")
            else:
                return ForwardRef(f'__types["{self._get_identity("FWD")}"]')
        if extra is None or extra == []:
            if self._model_type is None:
                self._model_type = self.set_type(names, discriminators, extra)
            return self._model_type
        else:
            return self.set_type(names, discriminators, extra)

    def model(self, data: Any) -> Any:
        """
        Generates a model representing this schema from the given data.

        :param data: The data to create the model from.  Should match this schema.
        :type data: dict

        :returns: A new :any:`Model` created in this Schema's type from the data.
        :rtype: self.get_type()
        """

        type_ = cast("SchemaType", self.get_type())
        r = type_.model_validate(data)
        if isinstance(r, RootModel):
            return r.root
        return r


class OperationBase:
    # parameters: Optional[List[Union[ParameterBase, ReferenceBase]]]
    parameters: list[Any]

    def _validate_path_parameters(self, pi_: "PathItemBase", path_: str, loc: tuple[Any, str]):
        """
        Ensures that all parameters for this path are valid
        """
        assert isinstance(path_, str)
        # FIXME { and } are allowed in parameter name, regex can't handle this e.g. {name}}
        path = frozenset(re.findall(r"{([a-zA-Z0-9\-\._~]+)}", path_))

        def parameter_in_path(c: Union["ParameterType", "ReferenceType"]) -> TypeGuard["ParameterType"]:
            if isinstance(c, ParameterBase):
                return c.in_ == "path"
            assert isinstance(c, ReferenceBase)
            return parameter_in_path(cast(Union["ParameterType", "ReferenceType"], c._target))

        assert self.parameters is not None
        assert pi_.parameters is not None
        op: frozenset[str] = frozenset(x.name for x in filter(parameter_in_path, self.parameters))
        pi: frozenset[str] = frozenset(x.name for x in filter(parameter_in_path, pi_.parameters))

        invalid = sorted(filter(lambda x: re.match(r"^([a-zA-Z0-9\-\._~]+)$", x) is None or len(x) == 0, op | pi))
        if invalid:
            # FIXME
            #   OpenAPI does not allow RFC 6570 URI templates
            #   but name:\d+ may be valid though
            raise OperationParameterValidationError(path_, *loc, f"Parameter names are invalid: {invalid}")

        r = (op | pi) - path
        if r:
            raise OperationParameterValidationError(
                path_, *loc, f"Parameter name{'s' if len(r) > 1 else ''} not found in path: {', '.join(sorted(r))}"
            )

        r = path - (op | pi)
        if r:
            raise OperationParameterValidationError(
                path_,
                *loc,
                f"Parameter name{'s' if len(r) > 1 else ''} not found in parameters: {', '.join(sorted(r))}",
            )

    def _validate_deep_object_parameters(self, pi_: "PathItemBase", path_: str, loc: tuple[Any, str]):
        """
        deepObject is defined for objects only - the type of the Schema is known once the references are resolved
        """
        assert self.parameters is not None
        assert pi_.parameters is not None
        for p in [*pi_.parameters, *self.parameters]:
            parameter = cast("v3xParameterType", _follow(p, ParameterBase))
            if parameter.style != "deepObject" or parameter.schema_ is None:
                continue
            schema = cast("v3xSchemaType", _follow(parameter.schema_, SchemaBase))
            types = schema.type if isinstance(schema.type, list) else [schema.type]
            # a Schema without a type - the codec checks the value
            if schema.type is not None and "object" not in types:
                raise OperationParameterValidationError(
                    path_, *loc, f"Parameter {parameter.name}: deepObject requires an object, not {schema.type}"
                )


from .model import Model
