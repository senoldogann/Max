"""No test binds a port, lets its socket close and has a server bind the number again.

Between the close and the server's bind another test (or anything on the
machine) can take the port, so the test fails or talks to the wrong server.
Tests keep the bound socket open and hand it over instead, for example
``uvicorn.Server.serve(sockets=[sock])``.
"""

import ast
from pathlib import Path

_TESTS = Path(__file__).resolve().parents[1]

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _own_nodes(function: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.AST]:
    """The nodes of ``function`` itself, without those of functions defined in it."""
    found: list[ast.AST] = []
    pending: list[ast.AST] = [function]
    while pending:
        node = pending.pop()
        found.append(node)
        pending.extend(
            child for child in ast.iter_child_nodes(node) if not isinstance(child, _FUNCTIONS)
        )
    return found


def _method_targets(nodes: list[ast.AST], method: str) -> set[str]:
    """Every ``X`` (as source text) that ``X.<method>(...)`` is called on."""
    return {
        ast.unparse(node.func.value)
        for node in nodes
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == method
    }


def _with_targets(nodes: list[ast.AST]) -> set[str]:
    return {
        ast.unparse(item.optional_vars)
        for node in nodes
        if isinstance(node, ast.With | ast.AsyncWith)
        for item in node.items
        if item.optional_vars is not None
    }


def _carries(value: ast.expr, name: str) -> bool:
    """Whether ``value`` hands on the socket ``name`` itself, not only what a
    method of it returned (``sock.getsockname()[1]`` does not)."""
    receivers = {id(part.value) for part in ast.walk(value) if isinstance(part, ast.Attribute)}
    return any(
        ast.unparse(part) == name and id(part) not in receivers
        for part in ast.walk(value)
        if isinstance(part, ast.Name | ast.Attribute)
    )


def _reads_port(value: ast.AST, name: str) -> bool:
    return any(
        isinstance(part, ast.Call)
        and isinstance(part.func, ast.Attribute)
        and part.func.attr == "getsockname"
        and ast.unparse(part.func.value) == name
        for part in ast.walk(value)
    )


def _returns_port_without(nodes: list[ast.AST], name: str) -> bool:
    """Whether the function returns the port of the socket ``name`` (directly or
    through a variable it was assigned to) without the socket itself."""
    ports = {
        target.id
        for node in nodes
        if isinstance(node, ast.Assign) and _reads_port(node.value, name)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    return any(
        isinstance(node, ast.Return)
        and node.value is not None
        and _is_port(node.value, name, ports)
        and not _carries(node.value, name)
        for node in nodes
    )


def _is_port(value: ast.expr, name: str, ports: set[str]) -> bool:
    """Whether ``value`` is the port itself (or a tuple holding it), not something
    computed with it while the socket was still open, such as a request's answer."""
    match value:
        case ast.Name(id=variable):
            return variable in ports
        case ast.Tuple(elts=items):
            return any(_is_port(item, name, ports) for item in items)
        case ast.Subscript(value=inner):
            return _is_port(inner, name, ports)
        case ast.Call(func=ast.Name(id="cast" | "int"), args=arguments):
            return any(_is_port(argument, name, ports) for argument in arguments)
        case ast.Call():
            return _reads_port(value, name) and isinstance(value.func, ast.Attribute)
        case _:
            return False


def _function_findings(function: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    nodes = _own_nodes(function)
    bound = _method_targets(nodes, "bind") & _method_targets(nodes, "getsockname")
    findings: list[str] = []
    for name in sorted(bound & _method_targets(nodes, "close")):
        findings.append(f"{function.name}:{function.lineno} closes {name} after binding it")
    for name in sorted(bound & _with_targets(nodes)):
        if _returns_port_without(nodes, name):
            findings.append(
                f"{function.name}:{function.lineno} returns the port of {name}, which closes"
            )
    return findings


def bind_close_reuse(source: str) -> list[str]:
    """Functions in ``source`` that bind a socket, read its port and close it again."""
    return [
        finding
        for node in ast.walk(ast.parse(source))
        if isinstance(node, _FUNCTIONS)
        for finding in _function_findings(node)
    ]


_CLOSED_BY_HAND = """
def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port
"""

_CLOSED_BY_WITH = """
def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]

def free_port_named() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return port
"""

_HANDED_OVER = """
async def serve(app: FastAPI) -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        await uvicorn.Server(uvicorn.Config(app, port=port)).serve(sockets=[sock])

async def call(app: FastAPI) -> str:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        async with serving(sock, app):
            return await fetch(sock.getsockname()[1])

def bound(stack: ExitStack) -> tuple[socket.socket, int]:
    sock = stack.enter_context(socket.socket())
    sock.bind(("127.0.0.1", 0))
    return sock, sock.getsockname()[1]
"""


def test_the_check_finds_a_port_closed_by_hand() -> None:
    assert bind_close_reuse(_CLOSED_BY_HAND) == ["_free_port:2 closes sock after binding it"]


def test_the_check_finds_a_port_returned_out_of_its_with_block() -> None:
    assert bind_close_reuse(_CLOSED_BY_WITH) == [
        "free_port:2 returns the port of sock, which closes",
        "free_port_named:7 returns the port of sock, which closes",
    ]


def test_the_check_allows_a_socket_handed_to_the_server() -> None:
    assert bind_close_reuse(_HANDED_OVER) == []


def test_no_test_binds_closes_and_reuses_a_port() -> None:
    findings = [
        f"{path.relative_to(_TESTS)}: {finding}"
        for path in sorted(_TESTS.rglob("*.py"))
        for finding in bind_close_reuse(path.read_text(encoding="utf-8"))
    ]
    assert findings == [], "\n".join(findings)
