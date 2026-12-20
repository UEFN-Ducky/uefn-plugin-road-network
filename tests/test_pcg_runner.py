"""The tile script runs through Epic's execute_python, and the older tool where that is all UEFN has:
py -3 tests/test_pcg_runner.py"""
import ast
import asyncio
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "backend"))
import pcg_batch  # noqa: E402

NEW = "editor_toolset.toolsets.python_scripting.PythonScriptingTools"
OLD = "editor_toolset.toolsets.programmatic.ProgrammaticToolset"


def tile(key, n=3):
    return {"key": key, "find": "City", "drop_graphs": [], "graph_name": "PCG_" + key, "graph_folder": "/G",
            "description": "tile", "label": "City " + key, "centre": [0, 0], "half": 25000.0,
            "meshes": [{"mesh": "/K/SM_A.SM_A", "title": "SM_A", "selector": {"meshes": ["/K/SM_A.SM_A"]},
                        "rows": [[i, 2, 3, 90.0, 1, 1, 1] for i in range(n)]}]}


class Strict(dict):
    """A tool result as execute_python hands it over: reading a field it does not have raises, even with get."""

    def get(self, key, default=None):
        return self[key]


def in_editor(content, short_names):
    """Run the script as execute_python does: top-level await, call_tool(name, **arguments), last expression."""
    calls = []

    async def call_tool(full, /, **kw):  # tools have an argument called name
        if ("." in full) == short_names:
            raise RuntimeError(f"Tool '{full}' not found")
        calls.append(full.rsplit(".", 1)[-1])
        tool = calls[-1]
        if tool == "FindActors":
            return [Strict(label="City 0_0", actorPath=Strict(refPath="/L.Old"))]
        if tool == "RemoveFromScene":
            assert kw["actor"] == {"refPath": "/L.Old"}, kw
        if tool == "SpawnGraphInstance":
            return Strict(actor=Strict(refPath="/L.Vol_" + kw["name"]))
        if tool == "ExecuteGraphInstance":
            return ["ok"]
        return Strict(refPath="/x")

    tree = ast.parse(content)
    tree.body[-1] = ast.Assign([ast.Name("RESULT", ast.Store())], tree.body[-1].value)  # keep the last expression
    ns = {"call_tool": call_tool}
    code = compile(ast.fix_missing_locations(tree), "<tile script>", "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
    asyncio.run(eval(code, ns))
    return ns["RESULT"], calls


def fake_epic(has, short_names=False):
    sent = []

    def epic(toolset, tool, arguments, timeout=120):
        sent.append((toolset, tool))
        if toolset not in has:
            raise ValueError(f"Epic MCP: Toolset '{toolset}' not found. Closest: {NEW}.execute_python")
        content = arguments["script"]["content"]
        if toolset == NEW:
            assert tool == "execute_python" and content.rstrip().endswith("await run()")
            return {"returnValue": json.dumps(in_editor(content, short_names)[0])}
        assert tool == "execute_tool_script" and "await run()" not in content
        return {"returnValue": json.dumps({"0_0": {"volume": "old"}})}
    return epic, sent


def test_execute_python_builds_the_tiles():
    for short_names in (False, True):  # call_tool knows the tools with or without their toolset
        pcg_batch._runner[0] = 0
        epic, sent = fake_epic({NEW}, short_names)
        got = pcg_batch.run(epic, [tile("0_0"), tile("0_1")])
        assert got == {"0_0": {"volume": "/L.Vol_City 0_0", "messages": ["ok"]},
                       "0_1": {"volume": "/L.Vol_City 0_1", "messages": ["ok"]}}, got
        assert sent == [(NEW, "execute_python")], sent


def test_calls_made_in_the_editor():
    _, calls = in_editor(pcg_batch.script([tile("0_0")]) + pcg_batch._RUNNERS[0][2], short_names=True)
    assert calls[0] == "FindActors" and calls.count("RemoveFromScene") == 1 and calls[-1] == "ExecuteGraphInstance", calls


def test_older_uefn_falls_back_and_remembers():
    pcg_batch._runner[0] = 0
    epic, sent = fake_epic({OLD})
    assert pcg_batch.run(epic, [tile("0_0")]) == {"0_0": {"volume": "old"}}
    assert pcg_batch.run(epic, [tile("0_0")]) == {"0_0": {"volume": "old"}}
    assert sent == [(NEW, "execute_python"), (OLD, "execute_tool_script"), (OLD, "execute_tool_script")], sent
    pcg_batch._runner[0] = 0


def test_other_errors_are_not_swallowed():
    pcg_batch._runner[0] = 0

    def epic(toolset, tool, arguments, timeout=120):
        raise ValueError("Asset /G/PCG_0_0 not found")
    try:
        pcg_batch.run(epic, [tile("0_0")])
    except ValueError as e:
        assert "PCG_0_0" in str(e)
    else:
        raise AssertionError("the error was swallowed")
    assert pcg_batch._runner[0] == 0

    def text(toolset, tool, arguments, timeout=120):
        return {"returnValue": "Traceback: boom"}
    try:
        pcg_batch.run(text, [tile("0_0")])
    except ValueError as e:
        assert "boom" in str(e)
    else:
        raise AssertionError("a result that is not the tile map passed")


if __name__ == "__main__":
    for name, f in list(globals().items()):
        if name.startswith("test_"):
            f()
    print("ok")
