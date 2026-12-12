"""Check and evaluate the Python in Decipher ``exec`` and ``validate`` blocks, without running it.

Two parts:

* ``lint`` reads custom code before it goes into a survey. It refuses what has no place
  in survey code (imports, file or network access, ``eval``, double-underscore names,
  f-strings, which older Decipher compat levels refuse) and names it doesn't know.
* ``Interpreter`` walks the parsed code itself: a small evaluator for the part of Python
  survey code uses (assignments, if / for / while, comparisons, arithmetic, list and
  string methods, ``error()``, ``p.`` persistent values, ``random``). Nothing is handed to
  Python's own ``exec`` or ``eval``. Code that steps outside that part raises
  ``NotSimulated``, so a check can say it was not simulated instead of guessing.
"""

from __future__ import annotations

import ast
import operator
import random
import re
from collections.abc import Callable
from typing import Any

# Reason: names that give code a way out of the survey (files, network, the interpreter).
_FORBIDDEN_NAMES = {
    "open",
    "eval",
    "exec",
    "compile",
    "__import__",
    "getattr",
    "setattr",
    "delattr",
    "globals",
    "locals",
    "vars",
    "input",
    "breakpoint",
    "exit",
    "quit",
    "help",
    "memoryview",
    "type",
    "object",
    "super",
    "os",
    "sys",
    "subprocess",
    "socket",
    "urllib",
    "urllib2",
    "requests",
    "http",
    "httplib",
    "shutil",
    "pickle",
    "marshal",
    "ctypes",
    "importlib",
    "builtins",
    "__builtins__",
    "file",
    "reload",
    "execfile",
    "gv",
}
_REFUSED_NODES: dict[type, str] = {
    ast.Import: "imports",
    ast.ImportFrom: "imports",
    ast.Global: "global statements",
    ast.Nonlocal: "nonlocal statements",
    ast.ClassDef: "classes",
    ast.AsyncFunctionDef: "async code",
    ast.Await: "async code",
    ast.Yield: "generators",
    ast.YieldFrom: "generators",
    ast.With: "with blocks",
    ast.JoinedStr: "f-strings (use % formatting)",
    ast.Delete: "del statements",
}
BUILTINS = {
    "len",
    "sum",
    "min",
    "max",
    "int",
    "float",
    "str",
    "abs",
    "round",
    "any",
    "all",
    "sorted",
    "range",
    "list",
    "set",
    "dict",
    "tuple",
    "enumerate",
    "zip",
    "bool",
    "reversed",
    "True",
    "False",
    "None",
}
# Names Decipher code may use besides question labels and its own variables.
SURVEY_NAMES = {
    "p",
    "this",
    "error",
    "random",
    "re",
    "res",
    "setMarker",
    "hasMarker",
    "row",
    "col",
    "datetime",
}
_MAX_STEPS = 200_000
_MAX_RANGE = 10_000
_MAX_PATTERN = 300
_MAX_TEXT = 2_000


class NotSimulated(Exception):
    """The code uses something this evaluator does not model."""


class SurveyError(Exception):
    """``error("...")`` was called: Decipher stops the page with this message."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def lint(code: str, known: set[str], helpers: frozenset[str] | set[str] = frozenset()) -> list[str]:
    """Problems with custom Python before it goes into a survey.

    Args:
        code: The exec or validate code.
        known: Question labels and other names the survey defines.
        helpers: Functions and variables the survey's own execs already define; code
            may call them but not define them again.

    Returns:
        One plain sentence per problem; empty when the code may be used.
    """
    try:
        tree = ast.parse(decipher_operators(code))
    except SyntaxError as exc:
        return [f"The Python does not parse: {exc.msg} (line {exc.lineno})."]
    problems: list[str] = []
    assigned = _assigned_names(tree)
    # Reason: a real build redefined the compiler's group_rows helper, which changes
    # every other question that calls it.
    for name in sorted(assigned & (set(known) | set(helpers))):
        problems.append(
            f"{name} is already defined by the survey; use it as it is or pick another name."
        )
    for node in ast.walk(tree):
        for kind, what in _REFUSED_NODES.items():
            if isinstance(node, kind):
                problems.append(f"Survey code may not use {what}.")
        if isinstance(node, ast.Name):
            if node.id.startswith("_") or node.id in _FORBIDDEN_NAMES:
                problems.append(f"Survey code may not use {node.id}.")
            elif (
                isinstance(node.ctx, ast.Load)
                and node.id not in known
                and node.id not in helpers
                and node.id not in assigned
                and node.id not in BUILTINS
                and node.id not in SURVEY_NAMES
            ):
                problems.append(f"{node.id} is not a question or variable in this survey.")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            problems.append(f"Survey code may not use the attribute {node.attr}.")
    return list(dict.fromkeys(problems))


def _assigned_names(tree: ast.AST) -> set[str]:
    """Names the code itself defines (variables, loop names, functions, parameters)."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.FunctionDef):
            names.add(node.name)
            names.update(arg.arg for arg in node.args.args)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
    return names


_BINARY: dict[type, Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_COMPARE: dict[type, Callable[[Any, Any], bool]] = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Is: operator.is_,
    ast.IsNot: operator.is_not,
    ast.In: lambda left, right: left in right,
    ast.NotIn: lambda left, right: left not in right,
}
_STR_METHODS = {
    "lower",
    "upper",
    "strip",
    "lstrip",
    "rstrip",
    "split",
    "startswith",
    "endswith",
    "isdigit",
    "isalpha",
    "isalnum",
    "isspace",
    "replace",
    "join",
    "find",
    "count",
    "title",
    "capitalize",
    "zfill",
    "index",
}
_LIST_METHODS = {
    "append",
    "extend",
    "insert",
    "pop",
    "remove",
    "index",
    "count",
    "sort",
    "reverse",
}
_DICT_METHODS = {"get", "keys", "values", "items", "update", "setdefault", "pop"}
_SET_METHODS = {"add", "discard", "union", "intersection", "difference", "issubset"}


class _Return(Exception):
    def __init__(self, value: Any) -> None:
        self.value = value


class _Break(Exception):
    pass


class _Continue(Exception):
    pass


class Persistent:
    """Decipher's ``p``: values kept for one respondent across pages."""

    def __init__(self) -> None:
        self.values: dict[str, Any] = {}

    def get(self, name: str, default: Any = None) -> Any:
        return self.values.get(name, default)


class _Random:
    """The ``random`` module, drawn from the respondent's own seed."""

    def __init__(self, rng: random.Random) -> None:
        self.rng = rng

    def call(self, name: str, args: list[Any]) -> Any:
        rng = self.rng
        if name == "shuffle":
            rng.shuffle(args[0])
            return None
        if name == "choice":
            return rng.choice(_items(args[0]))
        if name == "randrange":
            return rng.randrange(*args)
        if name == "randint":
            return rng.randint(*args)
        if name == "random":
            return rng.random()
        if name == "sample":
            return rng.sample(_items(args[0]), args[1])
        raise NotSimulated(f"random.{name}")


def _items(value: Any) -> list[Any]:
    """A sequence as a list; ``Q1.rows`` and other survey lists give their items."""
    # Reason: random.choice(Q1.rows) in a real build failed here, because the
    # survey's row lists are walked with iterate(), not Python iteration.
    iterator = getattr(value, "iterate", None)
    return list(iterator()) if iterator is not None else list(value)


class _Today:
    """``datetime.date.today()``: only its year, month and day are read."""

    def __init__(self, day: Any) -> None:
        self.day = day

    def get_attr(self, name: str) -> int:
        if name not in {"year", "month", "day"}:
            raise NotSimulated(f"date.{name}")
        return int(getattr(self.day, name))


class _Datetime:
    """The part of Decipher's ``datetime`` that date checks use: ``datetime.date.today()``.

    Decipher's survey code has ``datetime`` without an import (checked live on
    selfserve/563/261207). The walk uses the real date unless a test fixes one.
    """

    today: Any = None

    def get_attr(self, name: str) -> Any:
        if name != "date":
            raise NotSimulated(f"datetime.{name}")
        return self

    def call_method(self, method: str, args: list[Any]) -> Any:
        import datetime as _dt

        if method != "today" or args:
            raise NotSimulated(f"datetime.date.{method}()")
        return _Today(_Datetime.today or _dt.date.today())


class _Re:
    """The parts of ``re`` validation code uses, with short patterns only."""

    def call(self, name: str, args: list[Any]) -> Any:
        if name not in {"match", "search", "fullmatch", "sub", "findall"}:
            raise NotSimulated(f"re.{name}")
        pattern = str(args[0])
        if len(pattern) > _MAX_PATTERN:
            raise NotSimulated("a very long regular expression")
        texts = [str(arg)[:_MAX_TEXT] if isinstance(arg, str) else arg for arg in args[1:]]
        return getattr(re, name)(pattern, *texts)


class Function:
    """A function the survey code defines with ``def``."""

    def __init__(self, node: ast.FunctionDef, interpreter: Interpreter) -> None:
        self.node = node
        self.interpreter = interpreter

    def __call__(self, *args: Any) -> Any:
        params = [arg.arg for arg in self.node.args.args]
        defaults = self.node.args.defaults
        values = dict(zip(params, args, strict=False))
        missing = params[len(args) :]
        for name, default in zip(params[len(params) - len(defaults) :], defaults, strict=False):
            if name in missing:
                values[name] = self.interpreter.evaluate(default)
        if any(name not in values for name in params):
            raise NotSimulated(f"a call to {self.node.name} with missing arguments")
        saved = self.interpreter.local
        self.interpreter.local = values
        try:
            self.interpreter.block(self.node.body)
        except _Return as done:
            return done.value
        finally:
            self.interpreter.local = saved
        return None


class Interpreter:
    """Evaluate survey Python over a world of question objects.

    ``names`` resolves question labels to objects (supplied by the respondent walker);
    ``functions`` holds survey helpers such as ``setMarker``.
    """

    def __init__(
        self,
        names: Callable[[str], Any],
        *,
        rng: random.Random,
        persistent: Persistent,
        functions: dict[str, Callable[..., Any]] | None = None,
        shared: dict[str, Any] | None = None,
    ) -> None:
        self.names = names
        self.random = _Random(rng)
        self.re = _Re()
        self.persistent = persistent
        self.functions = functions or {}
        # Variables and functions defined by init code, seen by every later block.
        self.shared = shared if shared is not None else {}
        self.local: dict[str, Any] | None = None
        self.scope: dict[str, Any] = {}
        self.steps = 0

    # Entry points.

    def run(self, code: str, extra: dict[str, Any] | None = None, *, keep: bool = False) -> None:
        """Run a block of statements.

        Args:
            code: Exec or validate code.
            extra: Names for this block only, such as ``this``.
            keep: Keep the block's variables for later blocks (init code).

        Raises:
            SurveyError: The code called ``error()``.
            NotSimulated: The code uses something not modelled here.
        """
        tree = _parse(code, "exec")
        self.scope = dict(extra or {})
        try:
            self.block(tree.body)
        except _Return:
            pass
        except (_Break, _Continue) as exc:
            raise NotSimulated("break or continue outside a loop") from exc
        if keep:
            self.shared.update(self.scope)

    def expression(self, code: str, extra: dict[str, Any] | None = None) -> Any:
        """Evaluate one expression (a ``cond`` attribute or piped ``${...}`` text)."""
        tree = _parse(code, "eval")
        self.scope = dict(extra or {})
        return self.evaluate(tree.body)

    # Statements.

    def block(self, body: list[ast.stmt]) -> None:
        for statement in body:
            self.statement(statement)

    def statement(self, node: ast.stmt) -> None:
        self._tick()
        if isinstance(node, ast.Expr):
            self.evaluate(node.value)
        elif isinstance(node, ast.Assign):
            value = self.evaluate(node.value)
            for target in node.targets:
                self.assign(target, value)
        elif isinstance(node, ast.AugAssign):
            current = self.evaluate(_as_load(node.target))
            self.assign(node.target, self._binary(node.op, current, self.evaluate(node.value)))
        elif isinstance(node, ast.If):
            self.block(node.body if self.truth(self.evaluate(node.test)) else node.orelse)
        elif isinstance(node, ast.For):
            self._for(node)
        elif isinstance(node, ast.While):
            while self.truth(self.evaluate(node.test)):
                self._tick()
                try:
                    self.block(node.body)
                except _Break:
                    break
                except _Continue:
                    continue
        elif isinstance(node, ast.Pass):
            return
        elif isinstance(node, ast.Break):
            raise _Break
        elif isinstance(node, ast.Continue):
            raise _Continue
        elif isinstance(node, ast.Return):
            raise _Return(self.evaluate(node.value) if node.value else None)
        elif isinstance(node, ast.FunctionDef):
            self._store(node.name, Function(node, self))
        elif isinstance(node, ast.Try):
            self._try(node)
        else:
            raise NotSimulated(type(node).__name__)

    def _for(self, node: ast.For) -> None:
        items = list(self._iterate(self.evaluate(node.iter)))
        for item in items:
            self._tick()
            self.assign(node.target, item)
            try:
                self.block(node.body)
            except _Break:
                return
            except _Continue:
                continue
        self.block(node.orelse)

    def _try(self, node: ast.Try) -> None:
        try:
            self.block(node.body)
        except (SurveyError, NotSimulated, _Return, _Break, _Continue):
            raise
        except Exception:
            if not node.handlers:
                raise
            self.block(node.handlers[0].body)
        else:
            self.block(node.orelse)
        finally:
            self.block(node.finalbody)

    def assign(self, target: ast.expr, value: Any) -> None:
        if isinstance(target, ast.Name):
            if target.id in self.functions or target.id in {"p", "random", "re"}:
                raise NotSimulated(f"assigning to {target.id}")
            if self.local is None and self._is_question(target.id):
                raise NotSimulated(f"replacing question {target.id}")
            self._store(target.id, value)
        elif isinstance(target, ast.Attribute):
            owner = self.evaluate(target.value)
            if isinstance(owner, Persistent):
                owner.values[target.attr] = value
                return
            setter = getattr(owner, "set_attr", None)
            if setter is None:
                raise NotSimulated(f"setting .{target.attr}")
            setter(target.attr, value)
        elif isinstance(target, ast.Subscript):
            owner = self.evaluate(target.value)
            if isinstance(target.slice, ast.Slice):
                if not isinstance(owner, list):
                    raise NotSimulated("setting a slice")
                parts = [
                    self.evaluate(part) if part is not None else None
                    for part in (target.slice.lower, target.slice.upper, target.slice.step)
                ]
                owner[slice(*parts)] = list(value)
                return
            key = self.evaluate(target.slice)
            if isinstance(owner, list | dict):
                owner[key] = value
            else:
                raise NotSimulated("setting an item")
        elif isinstance(target, ast.Tuple | ast.List):
            values = list(value)
            if len(values) != len(target.elts):
                raise NotSimulated("unpacking a different number of values")
            for element, item in zip(target.elts, values, strict=True):
                self.assign(element, item)
        else:
            raise NotSimulated(type(target).__name__)

    # Expressions.

    def evaluate(self, node: ast.expr) -> Any:  # noqa: C901 - one branch per node kind
        self._tick()
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            return self._load(node.id)
        if isinstance(node, ast.Attribute):
            return self._attribute(self.evaluate(node.value), node.attr)
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                result: Any = True
                for value in node.values:
                    result = self.evaluate(value)
                    if not self.truth(result):
                        return result
                return result
            result = False
            for value in node.values:
                result = self.evaluate(value)
                if self.truth(result):
                    return result
            return result
        if isinstance(node, ast.UnaryOp):
            value = self.evaluate(node.operand)
            if isinstance(node.op, ast.Not):
                return not self.truth(value)
            if isinstance(node.op, ast.USub):
                return -_plain(value)
            if isinstance(node.op, ast.UAdd):
                return +_plain(value)
            raise NotSimulated("~")
        if isinstance(node, ast.BinOp):
            return self._binary(node.op, self.evaluate(node.left), self.evaluate(node.right))
        if isinstance(node, ast.Compare):
            left = self.evaluate(node.left)
            for op, right_node in zip(node.ops, node.comparators, strict=True):
                right = self.evaluate(right_node)
                compare = _COMPARE.get(type(op))
                if compare is None:
                    raise NotSimulated(type(op).__name__)
                try:
                    if not compare(_plain(left), _plain_container(right)):
                        return False
                except TypeError:
                    return False  # None < 3 is an error in Python 3 and false in Decipher's 2
                left = right
            return True
        if isinstance(node, ast.IfExp):
            return self.evaluate(node.body if self.truth(self.evaluate(node.test)) else node.orelse)
        if isinstance(node, ast.Call):
            return self._call(node)
        if isinstance(node, ast.List):
            return [self.evaluate(element) for element in node.elts]
        if isinstance(node, ast.Tuple):
            return tuple(self.evaluate(element) for element in node.elts)
        if isinstance(node, ast.Set):
            return {_plain(self.evaluate(element)) for element in node.elts}
        if isinstance(node, ast.Dict):
            return {
                _plain(self.evaluate(key)) if key is not None else None: self.evaluate(value)
                for key, value in zip(node.keys, node.values, strict=True)
            }
        if isinstance(node, ast.Subscript):
            owner = self.evaluate(node.value)
            if isinstance(node.slice, ast.Slice):
                parts = [
                    self.evaluate(part) if part is not None else None
                    for part in (node.slice.lower, node.slice.upper, node.slice.step)
                ]
                return owner[slice(*parts)]
            key = self.evaluate(node.slice)
            getter = getattr(owner, "get_item", None)
            if getter is not None:
                return getter(key)
            try:
                return owner[_plain(key)]
            except (KeyError, IndexError, TypeError) as exc:
                raise CodeFailure(exc) from exc
        if isinstance(node, ast.ListComp | ast.GeneratorExp | ast.SetComp):
            values = self._comprehension(node.generators, lambda: self.evaluate(node.elt))
            if isinstance(node, ast.SetComp):
                return {_plain(value) for value in values}
            return values
        if isinstance(node, ast.DictComp):
            pairs = self._comprehension(
                node.generators, lambda: (self.evaluate(node.key), self.evaluate(node.value))
            )
            return dict(pairs)
        if isinstance(node, ast.Lambda):
            raise NotSimulated("lambda")
        raise NotSimulated(type(node).__name__)

    def _comprehension(self, generators: list[ast.comprehension], make: Callable[[], Any]) -> list:
        results: list[Any] = []
        saved = dict(self.scope)

        def loop(index: int) -> None:
            if index == len(generators):
                results.append(make())
                return
            generator = generators[index]
            for item in list(self._iterate(self.evaluate(generator.iter))):
                self._tick()
                self.assign(generator.target, item)
                if all(self.truth(self.evaluate(test)) for test in generator.ifs):
                    loop(index + 1)

        try:
            loop(0)
        finally:
            for name in list(self.scope):
                if name not in saved:
                    del self.scope[name]
            self.scope.update(saved)
        return results

    def _call(self, node: ast.Call) -> Any:
        if node.keywords and not isinstance(node.func, ast.Name):
            raise NotSimulated("keyword arguments")
        args = [self.evaluate(arg) for arg in node.args]
        keywords = {item.arg: self.evaluate(item.value) for item in node.keywords if item.arg}
        if isinstance(node.func, ast.Name):
            name = node.func.id
            if name == "error":
                raise SurveyError(str(_plain(args[0])) if args else "")
            if name in self.functions:
                return self.functions[name](*args, **keywords)
            if name in BUILTINS:
                return _builtin(name, args, keywords)
            value = self._load(name)
            if callable(value):
                return value(*args)
            raise NotSimulated(f"calling {name}")
        if isinstance(node.func, ast.Attribute):
            owner = self.evaluate(node.func.value)
            method = node.func.attr
            if isinstance(owner, _Random):
                return owner.call(method, args)
            if isinstance(owner, _Re):
                return owner.call(method, args)
            if isinstance(owner, Persistent):
                if method == "get":
                    return owner.get(*args)
                raise NotSimulated(f"p.{method}")
            caller = getattr(owner, "call_method", None)
            if caller is not None:
                return caller(method, args)
            return _method(owner, method, args)
        raise NotSimulated("calling an expression")

    # Helpers.

    def truth(self, value: Any) -> bool:
        return bool(value)

    def _binary(self, op: ast.operator, left: Any, right: Any) -> Any:
        function = _BINARY.get(type(op))
        if function is None:
            raise NotSimulated(type(op).__name__)
        left, right = _plain(left), _plain(right)
        if isinstance(left, str) and isinstance(op, ast.Mult) and isinstance(right, int):
            right = min(right, _MAX_TEXT)
        try:
            return function(left, right)
        except (TypeError, ZeroDivisionError) as exc:
            raise CodeFailure(exc) from exc

    def _iterate(self, value: Any) -> Any:
        iterator = getattr(value, "iterate", None)
        if iterator is not None:
            return iterator()
        if isinstance(value, list | tuple | set | dict | str | range):
            return value
        raise NotSimulated("looping over this value")

    def _load(self, name: str) -> Any:
        if self.local is not None and name in self.local:
            return self.local[name]
        if name in self.scope:
            return self.scope[name]
        if name in self.shared:
            return self.shared[name]
        if name == "p":
            return self.persistent
        if name == "random":
            return self.random
        if name == "re":
            return self.re
        if name == "datetime":
            return _Datetime()
        if name in {"True", "False", "None"}:
            return {"True": True, "False": False, "None": None}[name]
        if name in self.functions:
            return self.functions[name]
        found = self.names(name)
        if found is None:
            raise NotSimulated(f"the name {name}")
        return found

    def _store(self, name: str, value: Any) -> None:
        if self.local is not None:
            self.local[name] = value
        else:
            self.scope[name] = value

    def _is_question(self, name: str) -> bool:
        try:
            return self.names(name) is not None
        except NotSimulated:
            return False

    def _attribute(self, owner: Any, name: str) -> Any:
        if name.startswith("_"):
            raise NotSimulated(f".{name}")
        getter = getattr(owner, "get_attr", None)
        if getter is not None:
            return getter(name)
        if isinstance(owner, Persistent):
            return owner.values.get(name)
        raise NotSimulated(f".{name} on {type(owner).__name__}")

    def _tick(self) -> None:
        self.steps += 1
        if self.steps > _MAX_STEPS:
            raise NotSimulated("code that runs too long")


class CodeFailure(NotSimulated):
    """Python itself would fail here (a wrong type, a missing key): Decipher would stop."""

    def __init__(self, exc: Exception) -> None:
        super().__init__(f"a run-time error ({exc.__class__.__name__}: {exc})")


# Decipher lets survey code spell comparisons as words, so they need no escaping in XML.
_WORD_OPERATORS = {"gt": ">", "lt": "<", "ge": ">=", "le": "<="}


def decipher_operators(code: str) -> str:
    """The code with Decipher's ``gt``, ``lt``, ``ge`` and ``le`` written as Python operators.

    Words inside strings, and attributes such as ``x.gt``, are left alone.
    """
    if not any(word in code for word in _WORD_OPERATORS):
        return code
    import io
    import tokenize

    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(code).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return code
    changed = False
    out = []
    for index, token in enumerate(tokens):
        before = tokens[index - 1].string if index else ""
        if token.type == tokenize.NAME and token.string in _WORD_OPERATORS and before != ".":
            out.append((tokenize.OP, _WORD_OPERATORS[token.string]))
            changed = True
        else:
            out.append((token.type, token.string))
    return tokenize.untokenize(out) if changed else code


def _parse(code: str, mode: str) -> Any:
    try:
        code = decipher_operators(code)
        return ast.parse(code.strip() if mode == "eval" else code, mode=mode)
    except SyntaxError as exc:
        raise NotSimulated(f"code that does not parse ({exc.msg})") from exc


def _as_load(node: ast.expr) -> ast.expr:
    copy = ast.parse(ast.unparse(node), mode="eval").body
    return copy


def _plain(value: Any) -> Any:
    """A survey object as the number or text Python would compare."""
    convert = getattr(value, "plain", None)
    return convert() if convert is not None else value


def _plain_container(value: Any) -> Any:
    if isinstance(value, list | tuple | set):
        return [_plain(item) for item in value]
    return _plain(value)


def _builtin(name: str, args: list[Any], keywords: dict[str, Any]) -> Any:
    plain = [_plain(arg) for arg in args]
    if name == "range":
        if any(not isinstance(arg, int) for arg in plain) or len(range(*plain)) > _MAX_RANGE:
            raise NotSimulated("a very long range")
        return range(*plain)
    if name == "len":
        sized = getattr(args[0], "size", None)
        return sized() if sized is not None else len(plain[0])
    if name in {"sorted", "list", "tuple", "set", "enumerate", "reversed", "zip", "any", "all"}:
        expanded = [list(arg.iterate()) if getattr(arg, "iterate", None) else arg for arg in args]
        if name == "sorted":
            key = keywords.get("key")
            items = list(expanded[0])
            ordered = (
                sorted(items, key=key, reverse=bool(keywords.get("reverse")))
                if key
                else (sorted(items, key=_plain, reverse=bool(keywords.get("reverse"))))
            )
            return ordered
        function = {
            "list": list,
            "tuple": tuple,
            "set": set,
            "enumerate": enumerate,
            "reversed": reversed,
            "zip": zip,
            "any": any,
            "all": all,
        }[name]
        result = function(*expanded)
        return list(result) if name in {"enumerate", "reversed", "zip"} else result
    if name in {"sum", "min", "max"}:
        items = (
            [_plain(item) for item in args[0].iterate()]
            if len(args) == 1 and getattr(args[0], "iterate", None)
            else [_plain(item) for item in plain[0]]
            if len(plain) == 1
            else plain
        )
        try:
            return {"sum": sum, "min": min, "max": max}[name](items)
        except (TypeError, ValueError) as exc:
            raise CodeFailure(exc) from exc
    functions: dict[str, Callable[..., Any]] = {
        "int": int,
        "float": float,
        "str": str,
        "abs": abs,
        "round": round,
        "bool": bool,
        "dict": dict,
    }
    try:
        return functions[name](*plain)
    except (TypeError, ValueError) as exc:
        raise CodeFailure(exc) from exc


def _method(owner: Any, method: str, args: list[Any]) -> Any:
    plain = [_plain(arg) for arg in args]
    allowed = (
        _STR_METHODS
        if isinstance(owner, str)
        else _LIST_METHODS
        if isinstance(owner, list)
        else _DICT_METHODS
        if isinstance(owner, dict)
        else _SET_METHODS
        if isinstance(owner, set)
        else set()
    )
    if method not in allowed:
        raise NotSimulated(f".{method}() on {type(owner).__name__}")
    if isinstance(owner, str) and method == "join":
        return owner.join(str(_plain(item)) for item in args[0])
    try:
        return getattr(owner, method)(*plain)
    except (TypeError, ValueError, KeyError, IndexError) as exc:
        raise CodeFailure(exc) from exc


__all__ = [
    "CodeFailure",
    "Interpreter",
    "NotSimulated",
    "Persistent",
    "SurveyError",
    "decipher_operators",
    "lint",
]
