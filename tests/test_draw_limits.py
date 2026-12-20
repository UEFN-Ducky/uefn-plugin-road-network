"""Nature meshes get a cull distance (and ground cover no shadow); city pieces get none: py -3 tests/test_draw_limits.py"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from backend import kit_bake  # noqa: E402


def test_draw_limits():
    tree = kit_bake.draw_limits("/x/WorldGen/Nature/SM_Kit_Tree_Pine.SM_Kit_Tree_Pine")
    assert tree == {"instanceStartCullDistance": 40000, "instanceEndCullDistance": 50000}, tree  # trees keep shadows
    bush = kit_bake.draw_limits("/x/SM_Kit_Bush_Round.SM_Kit_Bush_Round")
    assert bush["instanceEndCullDistance"] == 15000 and bush["bCastShadow"] is False, bush
    assert kit_bake.draw_limits("/x/SM_Kit_Rock_03.SM_Kit_Rock_03")["instanceEndCullDistance"] == 25000
    assert kit_bake.draw_limits("/x/SM_Kit_Plinth.SM_Kit_Plinth") == {}  # buildings and streets are never culled


def test_nature_view():
    """A world's nature view draws trees, boulders and rocks farther, ground cover as before, and rebuilds
    only the nature tiles."""
    far = lambda mesh, view: kit_bake.draw_limits(f"/x/{mesh}.{mesh}", view)["instanceEndCullDistance"]
    assert far("SM_Kit_Tree_Pine", 3) == 150000 and far("SM_Kit_Boulder_01", 3) == 105000 and far("SM_Kit_Rock_03", 3) == 75000
    assert kit_bake.draw_limits("/x/SM_Kit_Tree_Pine.SM_Kit_Tree_Pine", 3)["instanceStartCullDistance"] == 120000
    assert far("SM_Kit_Bush_Round", 3) == 15000 and far("SM_Kit_Log_01", 3) == 20000
    assert kit_bake.draw_limits("/x/SM_Kit_Plinth.SM_Kit_Plinth", 3) == {}
    assert [kit_bake.view_of(a) for a in (None, {}, {"nature_view": 3}, {"nature_view": 99}, {"nature_view": "x"})] == [1, 1, 3, 10, 1]
    groups = {"/x/SM_Kit_Tree_Pine.SM_Kit_Tree_Pine": [[10, 20, 0, 0, 1, 1, 1]], "/x/SM_Kit_Plinth.SM_Kit_Plinth": [[10, 20, 0, 0, 1, 1, 1]]}
    was, same, now = kit_bake.tiles(groups), kit_bake.tiles(groups, 1.0), kit_bake.tiles(groups, 3.0)
    assert was == same and sorted(was) == ["0_0", "n0_0"]
    assert now["n0_0"]["hash"] != was["n0_0"]["hash"] and now["0_0"]["hash"] == was["0_0"]["hash"]


if __name__ == "__main__":
    test_draw_limits()
    test_nature_view()
    print("ok")
