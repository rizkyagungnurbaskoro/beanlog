"""Freeze imports between BeanLog's top-level application packages."""

import ast
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import NamedTuple


def _discover_packages(root: Path) -> frozenset[str]:
    """Find regular and namespace packages without importing them."""
    return frozenset(
        path.name
        for path in root.iterdir()
        if path.is_dir() and path.name != "__pycache__" and path.name.isidentifier()
    )


APP_ROOT = Path(__file__).resolve().parents[1] / "app"
APP_PACKAGES = _discover_packages(APP_ROOT)

# Existing, accepted package-to-package edges. Known legacy violations are kept
# separately below so they do not become blanket permission for the same edge.
ALLOWED_PACKAGE_EDGES = {
    # account
    ("account", "core"),
    ("account", "db"),
    ("account", "identity"),
    ("account", "ops"),
    ("account", "photos"),
    # assistant
    # Settings (engine URL, token, turn limit) and the shared error types.
    ("assistant", "core"),
    # The signed-in principal, the workspace-bound session and the per-account budget.
    ("assistant", "identity"),
    # The read-only taste facts the explanation is built from.
    ("assistant", "intelligence"),
    # The shared bound for the coffee id path parameter.
    ("assistant", "library"),
    # brewing
    ("brewing", "core"),
    ("brewing", "db"),
    ("brewing", "identity"),
    ("brewing", "inventory"),
    ("brewing", "library"),
    # db
    ("db", "core"),
    # devtools
    ("devtools", "core"),
    ("devtools", "db"),
    ("devtools", "identity"),
    ("devtools", "library"),
    ("devtools", "ops"),
    # feedback
    ("feedback", "core"),
    ("feedback", "identity"),
    ("feedback", "photos"),
    # identity
    ("identity", "core"),
    ("identity", "db"),
    ("identity", "ops"),
    # intelligence
    ("intelligence", "brewing"),
    ("intelligence", "core"),
    ("intelligence", "identity"),
    ("intelligence", "inventory"),
    ("intelligence", "library"),
    ("intelligence", "sensory"),
    ("intelligence", "sync"),
    # inventory
    ("inventory", "brewing"),
    ("inventory", "core"),
    ("inventory", "db"),
    ("inventory", "identity"),
    ("inventory", "library"),
    ("inventory", "photos"),
    # library
    ("library", "brewing"),
    ("library", "core"),
    ("library", "db"),
    ("library", "identity"),
    ("library", "inventory"),
    ("library", "photos"),
    # ops
    ("ops", "brewing"),
    ("ops", "core"),
    ("ops", "db"),
    ("ops", "feedback"),
    ("ops", "identity"),
    ("ops", "inventory"),
    ("ops", "library"),
    ("ops", "photos"),
    ("ops", "sensory"),
    ("ops", "sync"),
    # photos
    ("photos", "core"),
    ("photos", "db"),
    ("photos", "identity"),
    ("photos", "inventory"),
    ("photos", "library"),
    ("photos", "sensory"),
    # sensory
    ("sensory", "brewing"),
    ("sensory", "core"),
    ("sensory", "db"),
    ("sensory", "identity"),
    ("sensory", "inventory"),
    ("sensory", "library"),
    ("sensory", "photos"),
    ("sensory", "sync"),
    # sync
    ("sync", "brewing"),
    ("sync", "core"),
    ("sync", "db"),
    ("sync", "identity"),
    ("sync", "inventory"),
    ("sync", "library"),
    ("sync", "photos"),
}

# (source module, target module, is function-local) -> tolerated imported names.
# Any other import or a scope change on a disallowed edge is a new violation.
KNOWN_EDGE_VIOLATIONS = {
    # Function-local import limits the library -> sensory cycle to coffee deletion.
    ("app.library.service", "app.sensory.models", True): frozenset({"Tasting"}),
    # Function-local import limits the library -> sync cycle to coffee deletion.
    ("app.library.service", "app.sync.models", True): frozenset({"BrewObservation"}),
    # The function-local workspace liveness check reads identity's membership model.
    ("app.db.ownership", "app.identity.models", True): frozenset({"WorkspaceMembership"}),
    # Account export currently includes entries from the feedback journal at module scope.
    ("app.account.export", "app.feedback.service", False): frozenset({"feedback_dir", "iter_entries_of"}),
    # Identity's admin command lists feedback entries through a function-local import.
    ("app.identity.admin", "app.feedback.service", True): frozenset({"feedback_dir", "printable", "read_entries"}),
}

# Existing cross-package private imports, scoped to the exact source, target,
# and private name. Aliasing a public name to a private local name is allowed.
KNOWN_PRIVATE_IMPORTS = {
    # Account deletion reuses identity's cookie cleanup.
    ("app.account.router", "app.identity.router"): frozenset({"_clear_cookies"}),
    # Brewing models reuse library's validation helpers.
    ("app.brewing.models", "app.library.models"): frozenset({"_flag", "_int_range", "_not_blank"}),
    # Brewing queries reuse library's LIKE-pattern escaping.
    ("app.brewing.service", "app.library.service"): frozenset({"_escape_like"}),
    ("app.brewing.sessions", "app.library.service"): frozenset({"_escape_like"}),
    # Inventory reasons reuse library's bounded text validator.
    ("app.inventory.schemas", "app.library.schemas"): frozenset({"_long_text"}),
    # PostgreSQL imports preserve the existing photo storage-key format.
    ("app.ops.pg_import", "app.photos.storage"): frozenset({"_KEY"}),
    # Sensory models reuse brewing's model validation helpers.
    ("app.sensory.models", "app.brewing.models"): frozenset({"_in", "_opt_text"}),
    # Sensory schemas reuse brewing's null rejection helper.
    ("app.sensory.schemas", "app.brewing.schemas"): frozenset({"_reject_nulls"}),
}


class ImportRef(NamedTuple):
    source_module: str
    source_package: str
    target_module: str
    target_package: str
    imported_name: str
    function_local: bool
    lineno: int


def _top_level_package(module: str) -> str | None:
    parts = module.split(".")
    if len(parts) >= 2 and parts[0] == "app" and parts[1] in APP_PACKAGES:
        return parts[1]
    return None


def _resolve_import_from(module: str, node: ast.ImportFrom, is_package: bool) -> str:
    if node.level == 0:
        return node.module or ""

    source_parts = module.split(".")
    package_parts = source_parts if is_package else source_parts[:-1]
    base_length = len(package_parts) - node.level + 1
    if base_length < 1:
        return ""
    base = package_parts[:base_length]
    if node.module:
        base.extend(node.module.split("."))
    return ".".join(base)


def _import_refs(module: str, tree: ast.AST, source_package: str, is_package: bool) -> Iterator[ImportRef]:
    """Yield absolute and relative internal imports, including function-local ones."""
    function_local_nodes = {
        id(descendant)
        for function in ast.walk(tree)
        if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
        for descendant in ast.walk(function)
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            candidates = ((alias.name, "") for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported_module = _resolve_import_from(module, node, is_package)
            candidates = (
                (f"app.{alias.name}" if imported_module == "app" else imported_module, alias.name)
                for alias in node.names
            )
        else:
            continue

        for target_module, imported_name in candidates:
            target_package = _top_level_package(target_module)
            if target_package is None or target_package == source_package:
                continue
            yield ImportRef(
                module,
                source_package,
                target_module,
                target_package,
                imported_name,
                id(node) in function_local_nodes,
                node.lineno,
            )


def _module_scope_nodes(tree: ast.AST) -> Iterator[ast.AST]:
    """Walk module statements without entering functions, classes, or lambdas."""
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        yield node
        yield from _module_scope_nodes(node)


def _literal_all_exports(tree: ast.AST) -> frozenset[str] | None:
    """Return static __all__ contributions, or None when exports are dynamic."""
    nodes = list(_module_scope_nodes(tree))
    exports = set()
    handled_targets = set()
    for node in nodes:
        value = None
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "__all__" for target in node.targets
        ):
            value = node.value
            handled_targets.update(
                id(target)
                for target in node.targets
                if isinstance(target, ast.Name) and target.id == "__all__"
            )
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and isinstance(node.target, ast.Name):
            if node.target.id == "__all__":
                value = node.value
                handled_targets.add(id(node.target))
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "__all__"
        ):
            return None  # append/extend and other mutation methods are dynamic here.
        else:
            continue

        if value is None:
            return None
        try:
            literal = ast.literal_eval(value)
        except (TypeError, ValueError, SyntaxError):
            return None
        if not isinstance(literal, (list, tuple, set, frozenset)) or not all(
            isinstance(name, str) for name in literal
        ):
            return None
        exports.update(literal)

    for node in nodes:
        if (
            isinstance(node, ast.Name)
            and node.id == "__all__"
            and isinstance(node.ctx, (ast.Store, ast.Del))
            and id(node) not in handled_targets
        ):
            return None
        if (
            isinstance(node, (ast.Attribute, ast.Subscript))
            and isinstance(node.ctx, (ast.Store, ast.Del))
            and isinstance(node.value, ast.Name)
            and node.value.id == "__all__"
        ):
            return None
    return frozenset(exports)


def _target_tree(module: str, target_trees: Mapping[str, ast.AST] | None) -> ast.AST | None:
    if target_trees is not None:
        return target_trees.get(module)

    parts = module.split(".")
    if parts[0] != "app":
        return None
    base = APP_ROOT.joinpath(*parts[1:])
    module_path = base.with_suffix(".py")
    package_path = base / "__init__.py"
    path = module_path if module_path.is_file() else package_path
    if not path.is_file():
        return None  # A namespace package has no module body or __all__.
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _wildcard_private_exports(
    module: str, target_trees: Mapping[str, ast.AST] | None
) -> frozenset[str] | None:
    tree = _target_tree(module, target_trees)
    if tree is None:
        return frozenset()
    exports = _literal_all_exports(tree)
    if exports is None:
        return None
    return frozenset(name for name in exports if name.startswith("_"))


def _private_name(ref: ImportRef) -> str | None:
    # Include private modules as well as private names imported from public ones.
    for name in (*ref.target_module.split(".")[1:], ref.imported_name):
        if name.startswith("_"):
            return name
    return None


def _check_tree(
    module: str,
    tree: ast.AST,
    source_package: str,
    is_package: bool = False,
    target_trees: Mapping[str, ast.AST] | None = None,
) -> list[str]:
    violations = []
    for ref in _import_refs(module, tree, source_package, is_package):
        edge = (ref.source_package, ref.target_package)
        legacy_edge_names = KNOWN_EDGE_VIOLATIONS.get(
            (ref.source_module, ref.target_module, ref.function_local), frozenset()
        )
        if edge not in ALLOWED_PACKAGE_EDGES and ref.imported_name not in legacy_edge_names:
            imported = ref.imported_name or "<module>"
            violations.append(
                f"{module}:{ref.lineno}: new package edge {ref.source_package} -> "
                f"{ref.target_package} via {ref.target_module} ({imported})"
            )

        direct_private_name = _private_name(ref)
        private_names = [direct_private_name] if direct_private_name is not None else []
        if ref.imported_name == "*":
            wildcard_names = _wildcard_private_exports(ref.target_module, target_trees)
            if wildcard_names is None:
                violations.append(
                    f"{module}:{ref.lineno}: wildcard import from {ref.target_module} "
                    "has a dynamic __all__, so private exports cannot be excluded"
                )
            else:
                private_names.extend(wildcard_names)

        legacy_private_names = KNOWN_PRIVATE_IMPORTS.get((ref.source_module, ref.target_module), frozenset())
        for private_name in sorted(set(private_names)):
            if private_name not in legacy_private_names:
                violations.append(
                    f"{module}:{ref.lineno}: private import {private_name} from {ref.target_module} "
                    f"crosses {ref.source_package} -> {ref.target_package}"
                )
    return sorted(set(violations))


def _check_source(
    module: str,
    source: str,
    source_package: str,
    target_sources: Mapping[str, str] | None = None,
) -> list[str]:
    target_trees = (
        {name: ast.parse(text, filename=name) for name, text in target_sources.items()}
        if target_sources is not None
        else None
    )
    return _check_tree(module, ast.parse(source, filename=module), source_package, target_trees=target_trees)


def _check_path(path: Path) -> list[str]:
    relative = path.relative_to(APP_ROOT)
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    if len(relative.parts) < 2 or relative.parts[0] not in APP_PACKAGES:
        return []  # app/main.py is the composition root, not a package.

    module_parts = list(relative.with_suffix("").parts)
    is_package = module_parts[-1] == "__init__"
    if is_package:
        module_parts.pop()
    module = "app." + ".".join(module_parts)
    return _check_tree(module, tree, relative.parts[0], is_package)


def test_app_import_boundaries() -> None:
    paths = sorted(APP_ROOT.rglob("*.py"))
    assert paths, f"No application modules found under {APP_ROOT}"
    violations = [problem for path in paths for problem in _check_path(path)]
    assert not violations, "New package-boundary violations:\n" + "\n".join(violations)


def test_checker_flags_synthetic_new_edge_and_private_import() -> None:
    problems = _check_source(
        "app.feedback.synthetic",
        "from app.library.models import Coffee\nfrom app.core.config import _secret\n",
        "feedback",
    )

    assert len(problems) == 2
    assert any("new package edge feedback -> library" in problem for problem in problems)
    assert any("private import _secret from app.core.config" in problem for problem in problems)


def test_legacy_local_import_cannot_move_to_module_scope() -> None:
    module_scope = _check_source(
        "app.library.service", "from app.sensory.models import Tasting\n", "library"
    )
    function_scope = _check_source(
        "app.library.service",
        "def delete_coffee():\n    from app.sensory.models import Tasting\n",
        "library",
    )

    assert any("new package edge library -> sensory" in problem for problem in module_scope)
    assert function_scope == []


def test_namespace_package_discovery_does_not_require_init(tmp_path: Path) -> None:
    root = tmp_path / "app"
    (root / "namespace").mkdir(parents=True)

    assert _discover_packages(root) == frozenset({"namespace"})


def test_checker_flags_private_name_exported_to_wildcard_import() -> None:
    problems = _check_source(
        "app.feedback.synthetic",
        "from app.core.config import *\n",
        "feedback",
        {"app.core.config": "__all__ = ['public', '_secret']\n"},
    )

    assert len(problems) == 1
    assert "private import _secret from app.core.config" in problems[0]
