"""Exercise the real planner and workers, then run only allowlisted arithmetic syntax."""

import ast
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mananbot.agent import Manager
from mananbot.store import HOME


def verify(project):
    sources = [
        (project / f).read_text(encoding="utf-8") for f in ("calc.py", "test_calc.py")
    ]
    tree = ast.parse(sources[0])
    allowed = (
        ast.Module,
        ast.FunctionDef,
        ast.arguments,
        ast.arg,
        ast.Return,
        ast.BinOp,
        ast.Add,
        ast.Mult,
        ast.Constant,
        ast.Name,
        ast.Load,
        ast.Expr,
        ast.UnaryOp,
        ast.USub,
    )
    for node in ast.walk(tree):
        if not isinstance(node, allowed) or (
            isinstance(node, ast.FunctionDef) and node.decorator_list
        ):
            raise ValueError("Unexpected calculator syntax")
        if isinstance(node, ast.Constant) and (
            type(node.value) != int or abs(node.value) > 100
        ):
            raise ValueError("Nontrivial constant")
    env = {"__builtins__": {}}
    exec(compile(tree, "calc.py", "exec"), env)
    for x in (-2, 0, 4):
        if env["double"](x) != 2 * x or env["triple"](x) != 3 * x:
            raise ValueError("Arithmetic incorrect")
    tests = ast.parse(sources[1])
    checked = set()
    for stmt in tests.body:
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            continue
        if not isinstance(stmt, ast.Assert):
            raise ValueError("Expected plain assertions")
        expr = stmt.test
        if not (
            isinstance(expr, ast.Compare)
            and len(expr.ops) == 1
            and isinstance(expr.ops[0], ast.Eq)
            and isinstance(expr.left, ast.Call)
            and len(expr.left.args) == 1
            and not expr.left.keywords
        ):
            raise ValueError("Expected equality assertion")
        name = ast.unparse(expr.left.func).removeprefix("calc.")
        if name not in ("double", "triple"):
            raise ValueError("Unexpected test target")
        x = ast.literal_eval(expr.left.args[0])
        expected = ast.literal_eval(expr.comparators[0])
        if type(x) != int or type(expected) != int or env[name](x) != expected:
            raise ValueError("Generated assertion failed")
        checked.add(name)
    if checked != {"double", "triple"}:
        raise ValueError("Insufficient assertions")
    print("Both functions and generated assertions passed.")


def main():
    with tempfile.TemporaryDirectory(dir=HOME) as d:
        project = Path(d)
        manager = Manager([project])
        try:
            for role, goal in [
                (
                    "coder",
                    "Create calc.py containing only a Python function double(x) returning x * 2. Write the file. No commands.",
                ),
                (
                    "architect",
                    "Have one coder append triple(x) returning x * 3 to calc.py preserving double(x). In test_calc.py write only import calc and these two module-level assertions: assert calc.double(2) == 4 and assert calc.triple(2) == 6 on separate lines. No commands or other work.",
                ),
            ]:
                task = manager.submit(
                    project, goal, mode=role, auto=True, restricted=True, seconds=300
                )
                while task.status in ("queued", "running"):
                    time.sleep(0.25)
                print(*task.events, sep="\n", flush=True)
                if task.status != "done":
                    raise RuntimeError(task.result)
            verify(project)
        finally:
            manager.close()


if __name__ == "__main__":
    main()
