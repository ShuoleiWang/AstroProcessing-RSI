"""runtime.js under Node with a small mock of the PixInsight objects: parameter checks,
the result file rewritten after every step, create-only saves and failure capture."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from astro_rsi.contracts import PiSession, PiStep
from astro_rsi.pi.script import render_session

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="no node on this machine")

# The mock: an in-memory file system, image windows holding a constant per channel, and
# test processes. Fake declares a, b (writable) and ro (read-only); Sticky ignores assignments
# to k; Boom prints a line and throws; Spawn opens one new window per run; Spawn2 opens two,
# naming the second itself; Banner prints RC-Astro version lines; Tabley keeps tables as 32-bit
# floats; Clipper drops table rows; Enumy has its constants on the constructor only. A FITS save
# to a path holding "disk-full" writes its file, then throws; one holding "refused" writes it,
# then reports failure; a TIFF written to a path holding "disk-full" fails after it was created.
MOCK = r"""
const vm = require("vm"), fs = require("fs");
const [sessionPath, preset] = process.argv.slice(2);
const files = JSON.parse(preset), history = [];
let log = "";
class Img {
  constructor(v) { this.width = 4; this.height = 2; this.numberOfChannels = 1; this.v = v;
    this.isReal = true; this.bitsPerSample = 32; this.selectedChannel = 0; }
  median() { return this.v; }
  getSamples(a) { a.fill(this.v); }
  resetSelections() {}
}
const windows = [];
let serial = 0;
function makeWindow(v) {
  const w = { mainView: null,
    saveAs(p) { files[p] = "image " + this.mainView.image.v;
      if (p.includes("disk-full")) throw new Error("disk full");
      return !p.includes("refused"); },
    setSampleFormat() {}, forceClose() { windows.splice(windows.indexOf(this), 1); },
    setMask(m) { this.mask = m; }, removeMask() { this.mask = null; } };
  w.mainView = { id: "Image" + (++serial), image: new Img(v), window: w, isMainView: true,
    isNull: false };
  windows.push(w);
  return w;
}
function source(name, props, ro) {
  return "var P = new " + name + ";\n" + props.map(k => "P." + k + " = 0;\n").join("") +
    "/*\n * Read-only properties\n *\n" + ro.map(k => "P." + k + " = 0;\n").join("") + "*/\n";
}
class Fake { constructor() { this.a = 0; this.b = 0; }
  toSource() { return source("Fake", ["a", "b"], ["ro"]); }
  executeOn(v) {
    log += "Fake ran on " + v.id + "\nvalue 1\nvalue 2\n"; v.image.v += this.a; return true; } }
class Sticky { constructor() { Object.defineProperty(this, "k", { get: () => 0, set: () => {} }); }
  toSource() { return source("Sticky", ["k"], []); }
  executeOn() { return true; } }
class Boom { toSource() { return source("Boom", [], []); }
  executeOn() { log += "*** Error: built to fail\n"; throw new Error("boom"); } }
class Spawn { toSource() { return source("Spawn", [], []); }
  executeOn() { makeWindow(7); return true; } }
class Spawn2 { toSource() { return source("Spawn2", [], []); }
  executeOn() { makeWindow(8); makeWindow(9).mainView.id = "Second"; return true; } }
class Banner { toSource() { return source("Banner", [], []); }
  executeOn() {
    log += "BlurXTerminator 2.6.11, ML version 5\nStarXTerminator 2.1.2, ML version 11\n";
    return true; } }
class Tabley { constructor() { this._t = []; this.e = 0; }
  get t() { return this._t.map(r => r.map(x => typeof x == "number" ? Math.fround(x) : x)); }
  set t(v) { this._t = v.map(r => r.slice()); }
  toSource() { return source("Tabley", ["t", "e"], []); }
  executeOn() { return true; } }
class Clipper { constructor() { this._t = []; }
  get t() { return this._t; }
  set t(v) { this._t = v.slice(0, 2).map(r => r.slice()); }
  toSource() { return source("Clipper", ["t"], []); }
  executeOn() { return true; } }
class Enumy { static Mode = 3; }  // the V8 engine's layout: constants on the constructor only
class FileFormat { constructor(name) { this.name = name; } }
class FileFormatInstance { constructor() { this.isNull = false; }
  create(p) { files[p] = "partial tiff"; this.p = p; return true; }
  setOptions() { return true; }
  writeImage(img) { if (this.p.includes("disk-full")) return false;
    files[this.p] = "tiff " + img.v; return true; }
  close() {} }
class ImageDescription {}
const ctx = {
  coreVersionMajor: 1, coreVersionMinor: 9, coreVersionRelease: 5, coreVersionBuild: 1706,
  Fake, Sticky, Tabley, Clipper, Boom, Spawn, Spawn2, Banner, Enumy,
  FileFormat, FileFormatInstance, ImageDescription,
  Float32Array, JSON, Date, Math, Object, String, Error, RegExp,
  Rect: function () {},
  console: { beginLog() { log = ""; }, endLog() { return log; } },
  File: {
    exists: p => p in files,
    writeTextFile(p, t) {
      files[p] = t; if (p.endsWith("result.json")) history.push(JSON.parse(t)); },
    move(a, b) { if (b in files) throw new Error("exists"); files[b] = files[a]; delete files[a]; },
    remove(p) { delete files[p]; },
    readFile: p => files[p],
  },
  View: { viewById: id => { const w = windows.find(w => w.mainView.id == id);
    return w ? w.mainView : { isNull: true }; } },
  ImageWindow: { get windows() { return windows.slice(); },
    open(p) { if (!(p in files)) return []; return [makeWindow(Number(files[p]))]; } },
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(sessionPath, "utf8"), ctx);
process.stdout.write(JSON.stringify({ history, files }));
"""


def run_js(tmp_path: Path, session: PiSession, files: dict[str, str]) -> dict:
    (tmp_path / "mock.js").write_text(MOCK)
    path = tmp_path / "session.js"
    path.write_text(render_session(session, Path("/w/result.json")))
    out = subprocess.run(
        [NODE, str(tmp_path / "mock.js"), str(path), json.dumps(files)],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    return json.loads(out.stdout)


def fake(step_id: str, **params) -> PiStep:
    return PiStep(step_id, "Fake", {"a": 1, "b": 2, **params}, "L")


def session(*steps: PiStep, saves=None) -> PiSession:
    return PiSession({"L": Path("/in/L.fits")}, tuple(steps), saves or {}, 60)


def test_ok_session_flushes_after_every_step_and_saves_create_only(tmp_path):
    r = run_js(
        tmp_path,
        session(fake("one"), fake("two"), saves={"L": Path("/out/L.fits")}),
        {"/in/L.fits": "3"},
    )
    final = r["history"][-1]
    assert final["status"] == "OK" and [s["status"] for s in final["steps"]] == ["OK", "OK"]
    # one write when the record starts, one after the opens, two per step, one per save, one at
    # the end
    statuses = [[s["status"] for s in h["steps"]] for h in r["history"]]
    assert ["RUNNING"] in statuses and ["OK", "RUNNING"] in statuses
    assert len(r["history"]) == 1 + 1 + 2 * 2 + 1 + 1
    assert r["files"]["/out/L.fits"] == "image 5"  # 3 + a + a
    assert not any("partial" in k for k in r["files"])
    assert final["saves"]["L"]["medians"] == [5]


def test_existing_save_target_is_refused_and_kept(tmp_path):
    r = run_js(
        tmp_path,
        session(fake("one"), saves={"L": Path("/out/L.fits")}),
        {"/in/L.fits": "3", "/out/L.fits": "precious"},
    )
    final = r["history"][-1]
    assert final["status"] == "FAILED" and "refusing to overwrite" in final["error"]
    assert r["files"]["/out/L.fits"] == "precious"


@pytest.mark.parametrize(
    "step, message",
    [
        (fake("x", c=1), "Fake has no parameter 'c'"),
        (PiStep("x", "Fake", {"a": 1}, "L"), "parameters not set: b"),
        (fake("x", ro=1), "Fake.ro is read-only"),
        (PiStep("x", "Sticky", {"k": 2}, "L"), "Sticky.k did not take the value given"),
        (PiStep("x", "Fake", {"a": 1, "b": {"$enum": "Nope.prototype.X"}}, "L"), "Nope"),
        (PiStep("x", "Fake", {"a": 1, "b": 2}, "Missing"), "no view with id 'Missing'"),
    ],
)
def test_parameter_checks_fail_the_step(tmp_path, step, message):
    r = run_js(tmp_path, session(fake("before"), step, fake("after")), {"/in/L.fits": "3"})
    final = r["history"][-1]
    assert final["status"] == "FAILED"
    assert [s["id"] for s in final["steps"]] == ["before", "x"]  # nothing runs after a failure
    assert message in final["steps"][1]["error"]


def test_failure_keeps_the_console_and_reports_truthfully(tmp_path):
    r = run_js(
        tmp_path,
        session(fake("one"), PiStep("boom", "Boom", {}, "L"), saves={"L": Path("/o.fits")}),
        {"/in/L.fits": "3"},
    )
    final = r["history"][-1]
    assert final["status"] == "FAILED" and final["error"] == "a step failed"
    boom = final["steps"][1]
    assert boom["status"] == "FAILED" and boom["error"] == "boom"
    assert "built to fail" in boom["console_tail"]
    assert "/o.fits" not in r["files"] and final["saves"] == {}
    assert final["finished_ms"] is not None


def test_captures_first_and_every_match(tmp_path):
    step = PiStep(
        "c", "Fake", {"a": 0, "b": 0}, "L", capture={"first": r"value (\d)", "all*": r"value (\d)"}
    )
    r = run_js(tmp_path, session(step), {"/in/L.fits": "3"})
    assert r["history"][-1]["steps"][0]["captured"] == {"first": "1", "all": "1\n2"}


@pytest.mark.parametrize("target", ["/out/disk-full.fits", "/out/refused.fits"])
def test_a_failed_save_leaves_neither_the_target_nor_its_partial_file(tmp_path, target):
    r = run_js(tmp_path, session(fake("one"), saves={"L": Path(target)}), {"/in/L.fits": "3"})
    final = r["history"][-1]
    assert final["status"] == "FAILED" and final["saves"] == {}
    assert sorted(r["files"]) == ["/in/L.fits", "/w/result.json"]
