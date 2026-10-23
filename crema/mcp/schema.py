"""
Describe a Python function as an MCP tool: its description and the JSON Schema of its arguments.

The description is the docstring up to its Google-style `Args:` section, and each argument's
description comes from that section. Argument types come from the type hints:

    def open_todos(status: str, limit: int | None = None) -> dict:
        '''ToDos the user may see.

        Args:
            status: Open or Closed.
            limit: Most ToDos to return.
        '''

describes `status` as a required string and `limit` as an optional integer or null.
"""

import inspect
import re
import types
from collections.abc import Callable
from typing import Any, Union, get_args, get_origin, get_type_hints

JSON_TYPES = {int: "integer", str: "string", float: "number", bool: "boolean", type(None): "null"}

ARGS_SECTION = re.compile(r"\n\s*Args:\n")
# One argument of the Args section: "name: text" or "name (type): text", up to the next argument.
ARGUMENT = re.compile(r"^\s*(\w+)\s*(?:\([^)]*\))?:\s*(.*?)(?=\n\s*\w+\s*(?:\(.*\))?:|\Z)", re.MULTILINE | re.DOTALL)


def describe_function(fn: Callable) -> tuple[str, dict[str, Any]]:
    """The tool description and input schema of `fn`, from its docstring and type hints."""
    description, argument_descriptions = parse_docstring(inspect.getdoc(fn) or "")
    schema = input_schema(fn)
    for name, prop in schema["properties"].items():
        if name in argument_descriptions:
            prop["description"] = argument_descriptions[name]
    return description, schema


def parse_docstring(docstring: str) -> tuple[str, dict[str, str]]:
    """The text before the `Args:` section, and each argument's description in it."""
    docstring = inspect.cleandoc(docstring)
    parts = ARGS_SECTION.split(docstring, maxsplit=1)
    if len(parts) == 2:
        description, args = parts
    elif docstring.startswith("Args:"):
        description, args = "", docstring[len("Args:") :]
    else:
        return docstring, {}
    arguments = {name: " ".join(text.split()) for name, text in ARGUMENT.findall(args)}
    return description.strip(), arguments


def input_schema(fn: Callable) -> dict[str, Any]:
    """The JSON Schema of `fn`'s keyword-passable arguments. Those without a default are required."""
    try:
        hints = get_type_hints(fn)
    except (NameError, TypeError):
        hints = {}

    properties, required = {}, []
    for name, param in inspect.signature(fn).parameters.items():
        if param.kind not in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY):
            continue
        properties[name] = type_schema(hints.get(name, Any))
        if param.default is inspect.Parameter.empty:
            required.append(name)

    schema = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    return schema


def type_schema(hint: Any) -> dict[str, Any]:
    """The JSON Schema of a type hint. A hint it can't express, such as Any, allows any value."""
    if hint is list:
        return {"type": "array"}
    if hint is dict:
        return {"type": "object"}
    if hint in JSON_TYPES:
        return {"type": JSON_TYPES[hint]}

    origin, args = get_origin(hint), get_args(hint)
    if origin in (Union, types.UnionType):
        return union_schema(args)
    if origin is list:
        return {"type": "array", "items": type_schema(args[0])} if args else {"type": "array"}
    if origin is dict:
        if len(args) == 2:
            return {"type": "object", "additionalProperties": type_schema(args[1])}
        return {"type": "object"}
    return {}


def union_schema(members: tuple[Any, ...]) -> dict[str, Any]:
    """`T | None` with a simple T is that type or null; any other union is anyOf its members."""
    others = [member for member in members if member is not type(None)]
    if len(others) == 1 and len(others) < len(members):
        schema = type_schema(others[0])
        if "type" in schema:
            types_ = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
            schema["type"] = [*types_, "null"] if "null" not in types_ else types_
            return schema
    return {"anyOf": [type_schema(member) for member in members]}
