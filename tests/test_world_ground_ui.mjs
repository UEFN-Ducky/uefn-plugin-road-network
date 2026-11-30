// Ground selection stays valid when no network is open (New world, empty list, deleted world):
// node tests/test_world_ground_ui.mjs
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";

const read = (p) => readFileSync(new URL(`../${p}`, import.meta.url), "utf8").replace(/\r\n/g, "\n");
const world = read("ui/panes/world.js");
const controls = read("ui/controls.js");

const fn = (src, sig) => {
  const a = src.indexOf(sig);
  assert.ok(a >= 0, sig);
  const b = src.indexOf("\n}\n", a);
  assert.ok(b > a, `end of ${sig}`);
  return src.slice(a, b + 2);
};

// resolveGroundFrom returns the right source id or ""
const resolveGroundFrom = new Function(`${fn(world, "function resolveGroundFrom(")}; return resolveGroundFrom;`)();
assert.equal(resolveGroundFrom("new", { id: "a" }), "");
assert.equal(resolveGroundFrom("net", null), "");
assert.equal(resolveGroundFrom("net", { id: "uefn_net" }), "uefn_net");
assert.equal(resolveGroundFrom("net", { id: "w1", generated: { ground_from: "uefn_net" } }), "uefn_net");
assert.equal(resolveGroundFrom("net", { id: "w2", generated: {} }), "w2");

// syncGround resets ground="net" -> "new" and disables the "net" option whenever no network is open
const state = { nets: [], net: "", gen: { ground: "net" } };
let setVal = null, optCall = null, saved = 0;
const ctl = { ground: { set: (v) => { setVal = v; }, setOption: (v, o) => { optCall = { v, ...o }; } } };
const currentNet = () => state.nets.find((n) => n.id === state.net);
const savePrefs = () => { saved += 1; };
const syncGround = new Function("state", "ctl", "currentNet", "savePrefs",
  `${fn(world, "function syncGround(")}; return syncGround;`)(state, ctl, currentNet, savePrefs);

syncGround();
assert.equal(state.gen.ground, "new", "no open net resets ground to new");
assert.equal(setVal, "new");
assert.equal(saved, 1);
assert.equal(optCall.v, "net");
assert.equal(optCall.disabled, true);

// opening a network enables the "net" option and names it in the hint
state.nets = [{ id: "island", name: "Island" }];
state.net = "island";
syncGround();
assert.equal(optCall.disabled, false);
assert.ok(optCall.hint.includes("Island"), optCall.hint);

// newWorld resets ground to "new" and syncs the ground choice + generate button
const nw = fn(world, "function newWorld()");
assert.ok(nw.includes('state.gen.ground = "new"'), "newWorld resets state.gen.ground");
assert.ok(nw.includes("syncGround()"), "newWorld calls syncGround()");
assert.ok(nw.includes("syncGenerate()"), "newWorld calls syncGenerate()");

// loadNets and openNet both call syncGround()
assert.ok(fn(world, "async function loadNets(").includes("syncGround()"), "loadNets calls syncGround()");
assert.ok(fn(world, "async function openNet(").includes("syncGround()"), "openNet calls syncGround()");

// controls.js choices() supports setOption and skips disabled rows
assert.ok(controls.includes("function setOption("), "choices exposes setOption");
assert.ok(controls.includes("if (!r.disabled) set(val, true)"), "disabled choice ignores click");

console.log("world ground ui ok");
