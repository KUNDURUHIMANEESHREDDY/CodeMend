"""Independent, conservative static evidence checks for Python cross-file API changes.

No project code or tests are executed. A positive verdict is *static contract
evidence*, not a claim that a runtime exception was reproduced. The verifier
does not use or trust model-written reasons.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import PurePosixPath

_STRING_METHODS = frozenset({"upper", "lower", "strip", "lstrip", "rstrip", "split", "startswith", "endswith", "replace"})


@dataclass(frozen=True)
class StaticContractEvidence:
    status: str
    kind: str | None = None
    explanation: str = ""


_UNVERIFIED = StaticContractEvidence("unverified")


def _module_names(path: str) -> set[str]:
    parts = PurePosixPath(path).with_suffix("").parts
    if not parts or parts[-1] == "__init__":
        return set()
    full = ".".join(parts)
    return {full, ".".join(parts[1:])} if parts[0] == "src" else {full}


def _function(tree: ast.Module, symbol: str) -> ast.FunctionDef | None:
    matching = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == symbol]
    if len(matching) != 1 or matching[0].decorator_list:
        return None
    return matching[0]


def _literal_return_type(fn: ast.FunctionDef) -> tuple[str, int] | None:
    body = list(fn.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
        body.pop(0)  # docstring
    if len(body) != 1 or not isinstance(body[0], ast.Return) or body[0].value is None:
        return None
    val = body[0].value
    if isinstance(val, ast.Dict):
        return ("dict", body[0].lineno)
    if isinstance(val, ast.List):
        return ("list", body[0].lineno)
    if isinstance(val, ast.Tuple):
        return ("tuple", body[0].lineno)
    if isinstance(val, ast.Constant) and type(val.value) in {str, int, bool, float}:
        return (type(val.value).__name__, body[0].lineno)
    if isinstance(val, ast.Constant) and val.value is None:
        return ("none", body[0].lineno)
    return None


def _required_args(fn: ast.FunctionDef) -> int | None:
    if fn.args.vararg or fn.args.kwarg or fn.args.kwonlyargs:
        return None
    return len(fn.args.posonlyargs) + len(fn.args.args) - len(fn.args.defaults)


def _accepted_old_positional_count(fn: ast.FunctionDef, provided: int) -> bool:
    """A regression requires that the unchanged caller worked with the old API.

    Skip calls with keyword-only, starred or variadic parameters: this limited
    verifier cannot prove their binding without evaluating Python semantics.
    """
    required = _required_args(fn)
    if required is None:
        return False
    maximum = len(fn.args.posonlyargs) + len(fn.args.args)
    return required <= provided <= maximum


def _is_direct_import(
    tree: ast.Module, path: str, symbol: str, caller_path: str | None
) -> bool:
    targets = _module_names(path)
    total_bindings = 0
    matched_bindings = 0
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if (alias.asname or alias.name.split(".")[0]) == symbol:
                    total_bindings += 1
            continue
        if not isinstance(node, ast.ImportFrom):
            continue
        for alias in node.names:
            if (alias.asname or alias.name) != symbol:
                continue
            total_bindings += 1
            if alias.asname is not None or alias.name != symbol:
                continue
            module = node.module or ""
            if node.level and caller_path:
                parents = list(PurePosixPath(caller_path).parent.parts)
                upward = node.level - 1
                if upward >= len(parents):
                    continue
                prefix = parents[:len(parents) - upward] if upward else parents
                module = ".".join([*prefix, module] if module else prefix)
            elif node.level:
                continue
            if module in targets or (module.startswith("src.") and module[4:] in targets):
                matched_bindings += 1
    # A competing import may silently rebind the name after the target import.
    return total_bindings == matched_bindings == 1


def _is_unshadowed(tree: ast.Module, symbol: str) -> bool:
    # Reject ambiguous bindings. These checks may miss exotic dynamic globals,
    # so a positive verdict is still structural, never a runtime guarantee.
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == symbol and isinstance(node.ctx, (ast.Store, ast.Del)):
            return False
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == symbol:
            return False
        if isinstance(node, (ast.Global, ast.Nonlocal)) and symbol in node.names:
            return False
        if isinstance(node, ast.ExceptHandler) and node.name == symbol:
            return False
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)) and any(
            a.arg == symbol for a in (
                node.args.posonlyargs + node.args.args + node.args.kwonlyargs
            )
        ):
            return False
    return True


def verify_python_contract(
    *,
    changed_path: str,
    changed_symbol: str,
    changed_line: int,
    base_source: str,
    head_source: str,
    caller_source: str,
    caller_line: int,
    caller_path: str | None = None,
) -> StaticContractEvidence:
    """Check a model-selected caller reference against two actual file versions.

    Supports: simple literal-return API regression, and new required positional
    arguments. All other patterns deliberately return unverified.
    """
    if not changed_path.endswith(".py") or not changed_symbol.isidentifier():
        return _UNVERIFIED
    try:
        old_tree = ast.parse(base_source)
        new_tree = ast.parse(head_source)
        caller_tree = ast.parse(caller_source)
    except (SyntaxError, ValueError, TypeError):
        return _UNVERIFIED
    old = _function(old_tree, changed_symbol)
    new = _function(new_tree, changed_symbol)
    if old is None or new is None:
        return _UNVERIFIED
    if not _is_direct_import(caller_tree, changed_path, changed_symbol, caller_path):
        return _UNVERIFIED
    if not _is_unshadowed(caller_tree, changed_symbol):
        return _UNVERIFIED

    old_type = _literal_return_type(old)
    new_type = _literal_return_type(new)
    builtin = {"str": str, "dict": dict, "list": list, "tuple": tuple,
               "int": int, "float": float, "bool": bool, "none": type(None)}
    if (
        old_type and new_type
        and old_type[0] != new_type[0]
        and new_type[1] == changed_line
        and old_type[0] == "str"
        and new_type[0] in builtin
    ):
        for node in ast.walk(caller_tree):
            if not isinstance(node, ast.Call) or node.lineno != caller_line:
                continue
            attr = node.func
            if (
                isinstance(attr, ast.Attribute)
                and attr.attr in _STRING_METHODS
                and isinstance(attr.value, ast.Call)
                and isinstance(attr.value.func, ast.Name)
                and attr.value.func.id == changed_symbol
                and not attr.value.args and not attr.value.keywords
                and _accepted_old_positional_count(old, 0)
                and not hasattr(builtin[new_type[0]], attr.attr)
            ):
                return StaticContractEvidence(
                    "static_contract_evidence",
                    "literal-return-method-incompatibility",
                    f"{changed_symbol} changed from a str literal to a {new_type[0]} "
                    f"literal, but its direct caller invokes .{attr.attr}().",
                )
    old_required = _required_args(old)
    new_required = _required_args(new)
    if (
        old_required is not None and new_required is not None
        and new_required > old_required
        and new.lineno <= changed_line <= (new.end_lineno or new.lineno)
    ):
        for node in ast.walk(caller_tree):
            if (
                isinstance(node, ast.Call)
                and node.lineno == caller_line
                and isinstance(node.func, ast.Name)
                and node.func.id == changed_symbol
                and not node.keywords
                and all(not isinstance(arg, ast.Starred) for arg in node.args)
                and _accepted_old_positional_count(old, len(node.args))
                and old_required <= len(node.args) < new_required
            ):
                return StaticContractEvidence(
                    "static_contract_evidence",
                    "required-argument-regression",
                    f"{changed_symbol} now requires {new_required} positional arguments, "
                    f"but this direct caller supplies {len(node.args)}.",
                )
    return _UNVERIFIED
