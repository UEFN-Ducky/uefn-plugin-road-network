"""PCG tiles built in batches: ONE editor script per group of tiles instead of ~40 calls per tile.

Why: a tile is a graph, a spawner and point nodes per mesh, their wires, a volume and a generate. Sent one
call at a time that was a round-trip each (13 s a tile, half an hour for 130 tiles). The script runs the same
Epic tools inside UEFN (execute_python, see run), so a batch costs one round-trip. Batches stay small on
purpose: UEFN frees what a call used only when the call ends, and one call for a whole city took it past
100 GB. The caller meters every batch and lets UEFN settle between them.
"""

from __future__ import annotations

import json

# Measured on a 438-tile city: a batch of 8 tiles grew UEFN by 0.3 GB at most, so batches are three times that
# now. Still bounded: one call for a whole city is what took UEFN past 100 GB.
# ... and the editor bridge answers no call after 120 s, whatever timeout is asked for: a city with every house on it
# made a 20000-point batch take longer, and every build stopped on its first batch (Nov 13 2026). Small batches.
MAX_POINTS = 6000  # instances per batch: bounds what one editor call holds before UEFN can free it
MAX_TILES = 6  # sparse tiles ride together up to this many
CHUNK = 1500  # points per Create Points node: keeps each node's settings a sensible size

_SCRIPT = '''import json
JOBS = json.loads(__JOBS__)
CHUNK = __CHUNK__
P = 'PCGToolset.PCGToolset.'

FORM = {}

def xf(x, y, z, pitch=0.0, yaw=0.0, sx=1.0, sy=1.0, sz=1.0):
    # a point's transform as PCG's Create Points takes it now: translation, a rotator, scale3D
    # (location / scale are refused)
    return {'translation': {'x': x, 'y': y, 'z': z},
            'rotation': {'pitch': pitch, 'yaw': yaw, 'roll': 0},
            'scale3D': {'x': sx, 'y': sy, 'z': sz}}

async def t(name, args):
    if 'execute_tool' in globals():  # UEFN from before execute_python: the sandboxed tool script
        r = await execute_tool(name, json.dumps(args))
        return r.get('returnValue') if hasattr(r, 'get') else r
    # execute_python: call_tool takes keyword arguments and returns the value itself. Which spelling of the
    # name it knows (with or without its toolset) is learnt on the first call, a read (FindActors).
    short = name.rsplit('.', 1)[1]
    if 'short' in FORM:
        return await call_tool(short if FORM['short'] else name, **args)
    try:
        r = await call_tool(name, **args)
        FORM['short'] = False
    except Exception as first:
        try:
            r = await call_tool(short, **args)
        except Exception:
            raise first
        FORM['short'] = True
    return r

async def build(j, placed):
    # the tile's old volume(s), found by label in the level as it is now: a stored actor path goes stale when
    # UEFN reloads the level, and removing by it silently left the old tile (and its instances) in place
    for path in placed.get(j['label'], []):
        await t('EditorToolset.LevelToolset.RemoveFromScene', {'actor': {'refPath': path}})
    for g in j['drop_graphs']:
        if await t('EditorToolset.AssetToolset.Exists', {'path': g}):
            await t('EditorToolset.AssetToolset.Delete', {'path': g})
    if not j['meshes'] and not j.get('chains'):
        return {'removed': True}
    graph = await t(P + 'CreateGraph', {'name': j['graph_name'], 'path': j['graph_folder']})
    for k, m in enumerate(j['meshes']):
        spawn = await t(P + 'AddNode', {
            'graph': graph, 'nativeNodeType': 'Static Mesh Spawner', 'nodeName': 'Spawn%d' % k,
            'nodeTitle': m['title'], 'xPositionIdx': 400, 'yPositionIdx': k * 160,
            'jsonParams': json.dumps({'meshSelector': m['selector']})})
        rows = m['rows']
        for c in range(0, len(rows), CHUNK):
            pts = [{'transform': xf(r[0], r[1], r[2], r[7] if len(r) > 7 else 0, r[3], r[4], r[5], r[6])}
                   for r in rows[c:c + CHUNK]]
            made = await t(P + 'AddNode', {
                'graph': graph, 'nativeNodeType': 'Create Points', 'nodeName': 'Lots%d_%d' % (k, c // CHUNK),
                'xPositionIdx': 0, 'yPositionIdx': k * 160 + c // CHUNK * 40,
                'jsonParams': json.dumps({'pointsToCreate': pts, 'coordinateSpace': 'World',
                                          'bCullPointsOutsideVolume': False})})
            await t(P + 'ConnectNodePins', {'fromNode': made, 'fromPinLabel': 'Out', 'toNode': spawn, 'toPinLabel': 'In'})
    # roads (road_pcg): per mesh, every chain is a Create Points node feeding ONE Create Spline -> Spline Sampler
    # (the mesh's tile length) -> Create Spline -> Spawn Spline Mesh: PCG runs a node once per input data, so each
    # chain is its own spline and each sampled step one bent tile. Collision on: a spline mesh has none by default.
    lanes = {}
    for c in j.get('chains') or []:
        lanes.setdefault(c['mesh'], []).append(c)
    for k, (mesh, cs) in enumerate(sorted(lanes.items())):
        y = (len(j['meshes']) + k) * 200
        name = mesh.rsplit('/', 1)[1]
        line = await t(P + 'AddNode', {'graph': graph, 'nativeNodeType': 'Create Spline', 'nodeName': 'Line%d' % k,
                                       'xPositionIdx': 250, 'yPositionIdx': y, 'jsonParams': json.dumps({'bLinear': True})})
        step = await t(P + 'AddNode', {
            'graph': graph, 'nativeNodeType': 'Spline Sampler', 'nodeName': 'Step%d' % k, 'xPositionIdx': 500,
            'yPositionIdx': y, 'jsonParams': json.dumps({'samplerParams': {
                'mode': 'Distance', 'distanceIncrement': cs[0]['step'], 'bFitToCurve': True, 'bUnbounded': True}})})
        bend = await t(P + 'AddNode', {'graph': graph, 'nativeNodeType': 'Create Spline', 'nodeName': 'Bend%d' % k,
                                       'xPositionIdx': 750, 'yPositionIdx': y, 'jsonParams': json.dumps({'bLinear': False})})
        lay = await t(P + 'AddNode', {
            'graph': graph, 'nativeNodeType': 'Spawn Spline Mesh', 'nodeName': 'Road%d' % k, 'nodeTitle': name,
            'xPositionIdx': 1000, 'yPositionIdx': y, 'jsonParams': json.dumps({
                'splineMeshDescriptor': {'staticMesh': mesh + '.' + name, 'bodyInstance': {
                    'collisionProfileName': 'Custom', 'collisionEnabled': 'QueryAndPhysics'}},  # BlockAll is query-only in Fortnite
                'splineMeshParams': {'forwardAxis': 'X'}})})
        for c, n in enumerate(cs):
            pts = [{'transform': xf(p[0], p[1], p[2])} for p in n['pts']]
            made = await t(P + 'AddNode', {
                'graph': graph, 'nativeNodeType': 'Create Points', 'nodeName': 'Run%d_%d' % (k, c), 'xPositionIdx': 0,
                'yPositionIdx': y + c * 30, 'jsonParams': json.dumps({'pointsToCreate': pts, 'coordinateSpace': 'World',
                                                                      'bCullPointsOutsideVolume': False})})
            await t(P + 'ConnectNodePins', {'fromNode': made, 'fromPinLabel': 'Out', 'toNode': line, 'toPinLabel': 'In'})
        await t(P + 'ConnectNodePins', {'fromNode': line, 'fromPinLabel': 'Out', 'toNode': step, 'toPinLabel': 'Spline'})
        await t(P + 'ConnectNodePins', {'fromNode': step, 'fromPinLabel': 'Out', 'toNode': bend, 'toPinLabel': 'In'})
        await t(P + 'ConnectNodePins', {'fromNode': bend, 'fromPinLabel': 'Out', 'toNode': lay, 'toPinLabel': 'In'})
    await t(P + 'SetGraphDescription', {'graph': graph, 'description': j['description']})
    vol = await t(P + 'SpawnGraphInstance', {
        'graph': graph, 'name': j['label'],
        'transform': {'translation': {'x': j['centre'][0], 'y': j['centre'][1], 'z': 0},
                      'rotation': {'pitch': 0, 'yaw': 0, 'roll': 0},  # translation / scale3D, a rotator
                      'scale3D': {'x': j['half'] / 100, 'y': j['half'] / 100, 'z': 200}}})
    # never regenerate on level load: the instances are saved with the level, rebuilt on demand only
    for prop in ('PCGComponent.GenerationTrigger', 'pCGComponent.generationTrigger'):
        try:
            await t('EditorToolset.ObjectToolset.SetProperties',
                    {'instance': vol['actor'], 'values': json.dumps({prop: 'GenerateOnDemand'})})
            break
        except Exception:
            continue
    # the volume's PCG component runs the graph (was pCGVolume = the actor)
    srcs = []
    for k in ('component', 'pCGComponent', 'pcgComponent'):
        try:
            srcs.append(vol[k])
        except Exception:
            pass
    # a PCGVolumeLite's component is 'PCG Component' (PCGComponentLite); older volumes said PCGComponent
    srcs += [{'refPath': vol['actor']['refPath'] + n} for n in ('.PCG Component', '.PCGComponent')]
    last = None
    for s in srcs:
        try:
            msgs = await t(P + 'ExecuteGraphInstance', {'executionSource': s})
            break
        except Exception as e:
            last = e
    else:
        raise last
    return {'volume': vol['actor']['refPath'], 'messages': [str(x)[:120] for x in (msgs or [])[:3]]}

async def run():
    out, placed = {}, {}
    for a in await t('EditorToolset.LevelToolset.FindActors', {'filter': {'name': JOBS[0]['find']}}) or []:
        p = a['actorPath']
        placed.setdefault(a['label'], []).append(p['refPath'] if hasattr(p, 'get') else p)
    for j in JOBS:
        try:
            out[j['key']] = await build(j, placed)
        except Exception as e:
            out[j['key']] = {'error': str(e)[:300]}
            break  # the caller stops here: finished tiles are kept, the rest wait for the next build
    return out
'''


def points(job: dict) -> int:
    return sum(len(m["rows"]) for m in job["meshes"]) + sum(len(c["pts"]) * 20 for c in job.get("chains") or [])


def batches(jobs: list, max_points: int = MAX_POINTS, max_tiles: int = MAX_TILES) -> list:
    """Jobs grouped in order: a group closes when it holds max_tiles tiles or the next one would pass
    max_points. A tile bigger than max_points goes alone (it can't be split: it is one graph)."""
    out, cur, n = [], [], 0
    for j in jobs:
        p = points(j)
        if cur and (len(cur) >= max_tiles or n + p > max_points):
            out.append(cur)
            cur, n = [], 0
        cur.append(j)
        n += p
    if cur:
        out.append(cur)
    return out


def with_retry(jobs: list, failed: dict, between=None):
    """batches(jobs), then ONE more pass over the jobs that failed. The caller fills failed {key: error} while
    it builds; a retried job that works again drops out of it, so what is left after the loop failed twice.
    between() runs before the second pass (clear UEFN's popups)."""
    yield from batches(jobs)
    again = [j for j in jobs if j["key"] in failed]
    if not again:
        return
    if between:
        between()
    for j in again:
        failed.pop(j["key"])
    yield from batches(again)


def script(jobs: list) -> str:
    """The editor script that builds these tiles. The jobs travel as one JSON string literal."""
    return _SCRIPT.replace("__JOBS__", repr(json.dumps(jobs, separators=(",", ":")))).replace("__CHUNK__", str(CHUNK))


# Epic's tool that runs the script, newest first: (toolset, tool, what the script ends with). execute_python
# returns the script's last expression; the older sandboxed tool called run() itself and is gone from newer UEFN.
_RUNNERS = (
    ("editor_toolset.toolsets.python_scripting.PythonScriptingTools", "execute_python", "\nawait run()\n"),
    ("editor_toolset.toolsets.programmatic.ProgrammaticToolset", "execute_tool_script", ""),
)
_runner = [0]  # the one this UEFN has, found on the first batch


def run(epic, jobs: list, timeout: float = 900) -> dict:
    """Build these tiles in UEFN in one editor call: {tile key: its result} for every tile the script reached.
    epic(toolset, tool, arguments, timeout=) is the plugin's Epic call."""
    while True:
        toolset, tool, tail = _RUNNERS[_runner[0]]
        try:
            out = epic(toolset, tool, {"script": {"language": "Python", "content": script(jobs) + tail}}, timeout=timeout)
            break
        except Exception as e:
            said = str(e).split("Closest")[0]  # "Toolset '<name>' not found. Closest: ..."
            missing = "not found" in said and toolset.rsplit(".", 1)[1] in said
            if not missing or _runner[0] + 1 >= len(_RUNNERS):
                raise
            _runner[0] += 1
    res = out["returnValue"] if isinstance(out, dict) and "returnValue" in out else out
    if isinstance(res, str):
        try:
            res = json.loads(res)
        except ValueError:
            raise ValueError(res[:300]) from None
    return res if isinstance(res, dict) else {}


def _demo() -> None:
    import asyncio

    def job(key: str, n: int) -> dict:
        return {"key": key, "find": "City", "drop_graphs": ["/G/PCG_" + key], "graph_name": "PCG_" + key,
                "graph_folder": "/G", "description": "it's a \"tile\"", "label": "City " + key, "centre": [0, 0],
                "half": 25000.0, "meshes": [{"mesh": "/K/SM_A.SM_A", "title": "SM_A", "selector": {"meshes": ["/K/SM_A.SM_A"]},
                                             "rows": [[i, 2, 3, 90.0, 1, 1, 1] for i in range(n)]}]}
    assert [len(b) for b in batches([job(str(i), 10) for i in range(20)], 6000, 8)] == [8, 8, 4]
    assert [len(b) for b in batches([job("a", 5000), job("b", 5000), job("c", 9000), job("d", 1)], 6000, 8)] == [1, 1, 1, 1]
    assert [len(b) for b in batches([job(str(i), 10) for i in range(50)])] == [6] * 8 + [2]
    calls = []

    async def execute_tool(name, args):
        a = json.loads(args)
        calls.append(name.rsplit(".", 1)[1])
        if name.endswith("FindActors"):  # one old volume of tile 0_0, a neighbour whose label only starts the same
            return {"returnValue": [{"label": "City 0_0", "actorPath": "/L.Old"}, {"label": "City 0_01", "actorPath": "/L.Other"}]}
        if name.endswith("RemoveFromScene"):
            assert a["actor"]["refPath"] == "/L.Old", a
        if name.endswith("Exists"):
            return {"returnValue": True}
        if name.endswith("SpawnGraphInstance"):
            return {"returnValue": {"actor": {"refPath": "/L.Vol_" + a["name"]}}}
        if name.endswith("SetProperties") and "PCGComponent." in a["values"]:
            raise RuntimeError("no such property")  # the first spelling fails, the second is tried
        if name.endswith("ExecuteGraphInstance"):
            return {"returnValue": ["ok"]}
        return {"returnValue": {"refPath": "/x"}}
    ns = {"execute_tool": execute_tool}
    exec(compile(script([job("0_0", 3200), {**job("9_9", 0), "meshes": []}]), "<tile script>", "exec"), ns)
    got = asyncio.run(ns["run"]())
    assert got == {"0_0": {"volume": "/L.Vol_City 0_0", "messages": ["ok"]}, "9_9": {"removed": True}}, got
    assert calls.count("AddNode") == 1 + 3 and calls.count("ConnectNodePins") == 3, calls  # 3200 points = 3 chunks
    assert calls.count("Delete") == 2 and calls.count("SetProperties") == 2 and calls[-3] == "ExecuteGraphInstance", calls
    assert calls.count("RemoveFromScene") == 1 and calls[0] == "FindActors", "only the exact label's volume goes"
    calls.clear()  # a road tile: two chains of one mesh share one spline chain of nodes
    road = {**job("r", 0), "meshes": [], "chains": [{"mesh": "/R/SM_Road", "step": 1000.0, "pts": [[0, 0, 50], [9000, 0, 50]]},
                                                    {"mesh": "/R/SM_Road", "step": 1000.0, "pts": [[0, 900, 50], [0, 9000, 50]]}]}
    exec(compile(script([road]), "<road script>", "exec"), ns)
    assert asyncio.run(ns["run"]())["r"]["volume"] == "/L.Vol_City r"
    assert calls.count("AddNode") == 4 + 2 and calls.count("ConnectNodePins") == 2 + 3, calls
    print("pcg batch ok", len(script([job("0_0", 3200)])), "chars for 3200 points")


if __name__ == "__main__":
    _demo()
