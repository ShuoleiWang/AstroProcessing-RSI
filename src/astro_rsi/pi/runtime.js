// AstroProcessing-RSI: the PixInsight side of a session.
//
// This file is package data: script.py copies it into every generated script after the
// session object (ASTRO_RSI_SESSION) and ends the script with astroRsiRun(ASTRO_RSI_SESSION). The
// run opens the inputs, checks their WCS, runs the steps with every parameter checked, saves
// the outputs create-only, and rewrites the result file (session.result_path) after each of
// these, so the Python runner can tell how far a session got. No ExternalProcess, no network,
// no dialogs.

var ASTRO_RSI_IDENT = /^[A-Za-z_][A-Za-z0-9_]*$/;
var ASTRO_RSI_DOTTED = /^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$/;
var ASTRO_RSI_TAIL = 4000;

function astroRsiRedact(text) {
   return String(text).replace(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g, "<email>");
}

function astroRsiTail(text) {
   text = astroRsiRedact(text);
   return text.length > ASTRO_RSI_TAIL ? text.substring(text.length - ASTRO_RSI_TAIL) : text;
}

function astroRsiRecord(session) {
   var R = {
      format: session.format,  // the runner refuses a record of a format it does not read
      status: "RUNNING",
      pixinsight: coreVersionMajor + "." + coreVersionMinor + "." + coreVersionRelease + "-" +
         (typeof coreVersionBuild != "undefined" ? coreVersionBuild : "?"),
      started_ms: Date.now(),
      finished_ms: null,
      modules: {},  // RC-Astro module -> "version (ML n)", from the console of the steps that ran them
      error: null,
      opens: {},
      steps: [],
      saves: {}
   };
   R.flush = function () {
      var copy = {};
      for (var k in R) if (typeof R[k] != "function") copy[k] = R[k];
      File.writeTextFile(session.result_path, JSON.stringify(copy, null, 1) + "\n");
   };
   R.flush();
   return R;
}

function astroRsiView(id) {
   var v = View.viewById(id);
   if (v == null || v.isNull) throw new Error("no view with id '" + id + "'");
   return v;
}

// ---------------------------------------------------------------- spectrum libraries

var ASTRO_RSI_XSPD = {};
function astroRsiSpectrum(file, name) {
   if (!(file in ASTRO_RSI_XSPD)) {
      var path = File.extractDrive(coreSrcDirPath) + File.extractDirectory(coreSrcDirPath) + "/library/" + file;
      if (!File.exists(path)) throw new Error("PixInsight library file missing: " + astroRsiBase(path));
      ASTRO_RSI_XSPD[file] = File.readTextFile(path);
   }
   var text = ASTRO_RSI_XSPD[file], key = ' name="' + name.replace(/&/g, "&amp;").replace(/"/g, "&quot;") + '"';
   var i = text.indexOf(key);
   if (i < 0) throw new Error("no spectrum named '" + name + "' in " + file);
   var end = text.indexOf(">", i), j = text.indexOf(' data="', i);
   if (j < 0 || j > end) throw new Error("spectrum '" + name + "' in " + file + " has no data");
   j += 7;
   return text.substring(j, text.indexOf('"', j));
}

// ---------------------------------------------------------------- parameters

function astroRsiResolve(value, where) {
   if (value === null || typeof value == "boolean" || typeof value == "number" || typeof value == "string")
      return value;
   if (value instanceof Array) {
      var out = [];
      for (var i = 0; i < value.length; ++i) out.push(astroRsiResolve(value[i], where + "[" + i + "]"));
      return out;
   }
   var keys = Object.keys(value);
   if (keys.length != 1) throw new Error(where + ": unsupported value object with keys " + keys.join(","));
   var k = keys[0], arg = value[k];
   if (typeof arg != "string") throw new Error(where + ": " + k + " needs a string");
   if (k == "$enum") {
      if (!ASTRO_RSI_DOTTED.test(arg)) throw new Error(where + ": bad enum name '" + arg + "'");
      var e = eval(arg);
      // The V8 engine (a session holding a step that needs it) has the constants on the
      // constructor only: Gaia.SortBy_G instead of Gaia.prototype.SortBy_G.
      if (e === undefined && arg.indexOf(".prototype.") > 0) e = eval(arg.replace(".prototype.", "."));
      if (typeof e != "number") throw new Error(where + ": enum " + arg + " is not a number (" + typeof e + ")");
      return e;
   }
   if (k == "$view") { astroRsiView(arg); return arg; }
   if (k == "$curve") return astroRsiSpectrum("filters.xspd", arg);
   if (k == "$white") return astroRsiSpectrum("white-references.xspd", arg);
   throw new Error(where + ": unknown value marker " + k);
}

// Parameter names a fresh instance declares: writable ones first, read-only ones after
// the "Read-only properties" comment of toSource(). Aliases the module also accepts
// (for example StarXTerminator.stars) are not declared and are refused.
function astroRsiDeclared(processName) {
   var src = eval("new " + processName).toSource();
   var cut = src.indexOf("Read-only properties");
   var head = cut < 0 ? src : src.substring(0, cut), tail = cut < 0 ? "" : src.substring(cut);
   function names(s) {
      var out = {}, re = /^P\.([A-Za-z_][A-Za-z0-9_]*)\s*=/gm, m;
      while ((m = re.exec(s)) != null) out[m[1]] = true;
      return out;
   }
   return { writable: names(head), readonly: names(tail) };
}

// A parameter reads back as given: numbers (enums resolve to numbers) within 1e-6 of
// max(1, |value|), booleans, strings and null exactly, tables (arrays, also typed arrays)
// element by element with the same rule. PixInsight keeps some parameters as 32-bit floats,
// which round a value by up to 6e-8 relative; table values are of order one (histogram
// points, curve points, normalised sample coordinates, layer biases), so 1e-6 is 16 times
// that rounding and still far below one 16-bit output level (1.5e-5).
function astroRsiSame(got, want) {
   if (typeof want == "number") {
      if (typeof got != "number") return false;
      return Math.abs(got - want) <= 1e-6 * Math.max(1, Math.abs(want));
   }
   if (want === null || typeof want == "boolean" || typeof want == "string") return got === want;
   if (want instanceof Array) {
      if (got == null || typeof got != "object" || typeof got.length != "number" || got.length != want.length)
         return false;
      for (var i = 0; i < want.length; ++i) if (!astroRsiSame(got[i], want[i])) return false;
      return true;
   }
   return false; // a resolved value is always one of the above
}

function astroRsiInstance(step) {
   if (!ASTRO_RSI_IDENT.test(step.process)) throw new Error("bad process name '" + step.process + "'");
   var declared = astroRsiDeclared(step.process);
   var P = eval("new " + step.process);
   var given = step.params, k;
   for (k in given) {
      if (k.charAt(0) == "$") throw new Error("parameter names may not start with '$': " + k);
      if (declared.readonly[k]) throw new Error(step.process + "." + k + " is read-only");
      if (!declared.writable[k]) throw new Error(step.process + " has no parameter '" + k + "'");
   }
   var missing = [];
   for (k in declared.writable) if (!(k in given)) missing.push(k);
   if (missing.length) throw new Error(step.process + " parameters not set: " + missing.join(", "));
   for (k in given) {
      var raw = given[k], v = astroRsiResolve(raw, step.process + "." + k);
      P[k] = v;
      // Every value must read back as given, tables and enums included (a wrong type is
      // not coerced silently, a refused table row is not dropped silently).
      if (!astroRsiSame(P[k], v))
         throw new Error(step.process + "." + k + " did not take the value given");
   }
   return P;
}

// ---------------------------------------------------------------- steps

function astroRsiWindowIds() {
   var ids = {}, ws = ImageWindow.windows;
   for (var i = 0; i < ws.length; ++i) ids[ws[i].mainView.id] = true;
   return ids;
}

function astroRsiRunStep(step, R) {
   var rec = { id: step.id, status: "RUNNING", seconds: 0, captured: {}, console_tail: "", error: null };
   R.steps.push(rec);
   R.flush();
   var t0 = Date.now(), text = "", window = null, masked = false;
   try {
      var P = step.process == "script" ? null : astroRsiInstance(step);
      var view = step.target == null ? null : astroRsiView(step.target);
      if (step.mask != null) {
         if (view == null) throw new Error("a mask needs a target view");
         window = view.window;
         window.setMask(astroRsiView(step.mask).window, false);
         window.maskEnabled = true;
         masked = true;
      }
      var before = astroRsiWindowIds(), ok = true, ret;
      console.beginLog();
      try {
         if (P == null) {
            ret = (new Function("ctx", step.script))({ view: astroRsiView, target: view });
         } else if (view != null) {
            ok = P.executeOn(view, false);
         } else {
            ok = P.executeGlobal();
         }
      } finally {
         text = console.endLog().toString();
      }
      astroRsiModuleVersions(text, R);
      if (masked) { window.removeMask(); masked = false; }
      if (!ok) throw new Error(step.process + " returned failure");
      var creates = step.creates || [];
      var fresh = [], ws = ImageWindow.windows;
      for (var i = 0; i < ws.length; ++i) if (!before[ws[i].mainView.id]) fresh.push(ws[i]);
      if (creates.length && fresh.length != creates.length)
         throw new Error("expected " + creates.length + " new image(s), got " + fresh.length);
      // A new image the process already named as asked keeps its name; the others are
      // named in window order.
      var named = {}, rest = [];
      for (var f = 0; f < fresh.length; ++f) {
         var fid = fresh[f].mainView.id;
         if (creates.indexOf(fid) >= 0 && !(fid in named)) named[fid] = fresh[f]; else rest.push(fresh[f]);
      }
      for (var c = 0; c < creates.length; ++c) {
         if (creates[c] in named) continue;
         var nw = rest.shift();
         nw.mainView.id = creates[c];
         if (nw.mainView.id != creates[c]) throw new Error("could not name new image " + creates[c]);
      }
      if (ret != null && typeof ret == "object")
         for (var rk in ret) rec.captured[rk] = String(ret[rk]);
      for (var name in step.capture) {
         // A name ending in "*" collects every match (one per line of the result, stored
         // under the name without the "*"); any other name takes the first match.
         var every = name.charAt(name.length - 1) == "*";
         var re = new RegExp(step.capture[name], every ? "g" : ""), found = [], m;
         while ((m = re.exec(text)) != null) {
            found.push(astroRsiRedact(m.length > 1 && m[1] !== undefined ? m[1] : m[0]));
            if (!every) break;
            if (m[0].length == 0) re.lastIndex++;
         }
         if (!found.length) throw new Error("capture '" + name + "' not found in the console");
         rec.captured[every ? name.substring(0, name.length - 1) : name] = found.join("\n");
      }
      rec.status = "OK";
   } catch (x) {
      rec.status = "FAILED";
      rec.error = astroRsiRedact(x.message || String(x));
      // a script step may attach what it measured before failing (x.captured)
      if (x != null && typeof x == "object" && x.captured != null && typeof x.captured == "object")
         for (var xk in x.captured) rec.captured[xk] = String(x.captured[xk]);
      if (masked) try { window.removeMask(); } catch (y) {}
   }
   rec.seconds = (Date.now() - t0) / 1000;
   rec.console_tail = astroRsiTail(text);
   R.flush();
   return rec.status == "OK";
}

// The RC-Astro processes print "BlurXTerminator 2.6.11, ML version 5" when they run; the
// version is read there because enumerating process properties crashes PixInsight.
function astroRsiModuleVersions(text, R) {
   var re = /\b([A-Za-z]+XTerminator) (\d+(?:\.\d+)+), ML version (\S+)/g, m;
   while ((m = re.exec(text)) != null) R.modules[m[1]] = m[2] + " (ML " + m[3] + ")";
}

// ---------------------------------------------------------------- WCS check

function astroRsiWcsCheck(id, points, tolerance, R) {
   var rec = { id: "wcs:" + id, status: "RUNNING", seconds: 0, captured: {}, console_tail: "", error: null };
   R.steps.push(rec);
   var t0 = Date.now();
   try {
      var w = astroRsiView(id).window;
      if (!w.hasAstrometricSolution) throw new Error(id + " has no astrometric solution");
      if (!points.length) throw new Error("no points to check");
      var worst = -1, at = -1;
      for (var i = 0; i < points.length; ++i) {
         var q = points[i], p = w.imageToCelestial(q.x, q.y);
         if (p == null) throw new Error("imageToCelestial failed at point " + i);
         var dra = ((p.x - q.ra_deg) % 360 + 540) % 360 - 180;
         var d = 3600 * Math.sqrt(Math.pow(dra * Math.cos(q.dec_deg * Math.PI / 180), 2) +
            Math.pow(p.y - q.dec_deg, 2));
         if (d > worst) { worst = d; at = i; }
      }
      rec.captured = { worst_arcsec: worst.toFixed(4), worst_point: String(at), points: String(points.length),
         tolerance_arcsec: String(tolerance) };
      if (worst > tolerance)
         throw new Error("WCS off by " + worst.toFixed(3) + " arcsec at point " + at + " (tolerance " + tolerance + ")");
      rec.status = "OK";
   } catch (x) {
      rec.status = "FAILED";
      rec.error = x.message || String(x);
   }
   rec.seconds = (Date.now() - t0) / 1000;
   R.flush();
   return rec.status == "OK";
}

// ---------------------------------------------------------------- open and save

// The file name of a path: messages that leave PixInsight never carry a folder.
function astroRsiBase(path) {
   return String(path).replace(/^.*[\\/]/, "");
}

function astroRsiOpen(id, path) {
   if (!File.exists(path)) throw new Error("input missing: " + astroRsiBase(path));
   var ws = ImageWindow.open(path);
   if (ws.length != 1) {
      for (var i = 0; i < ws.length; ++i) ws[i].forceClose();
      throw new Error(astroRsiBase(path) + " opened as " + ws.length + " images, expected 1");
   }
   ws[0].mainView.id = id;
   if (ws[0].mainView.id != id) throw new Error("could not name view " + id);
   var img = ws[0].mainView.image;
   return { path: path, width: img.width, height: img.height, channels: img.numberOfChannels };
}

function astroRsiMeasure(img) {
   var W = img.width, H = img.height, C = img.numberOfChannels, medians = [], finite = 0;
   var rows = Math.max(1, Math.floor(1048576 / W)), buf = new Float32Array(W * rows);
   for (var c = 0; c < C; ++c) {
      img.selectedChannel = c;
      medians.push(img.median());
      for (var y = 0; y < H; y += rows) {
         var h = Math.min(rows, H - y), n = W * h;
         var a = h == rows ? buf : new Float32Array(n);
         img.getSamples(a, new Rect(0, y, W, y + h), c);
         for (var i = 0; i < n; ++i) if (isFinite(a[i])) ++finite;
      }
   }
   img.resetSelections();
   return { width: W, height: H, channels: C, medians: medians, finite: finite };
}

function astroRsiSave(id, path, R) {
   var t0 = Date.now();
   if (File.exists(path)) throw new Error("refusing to overwrite " + astroRsiBase(path));
   var tmp = path.replace(/\.fits?$/i, "") + ".astro-rsi-partial.fits";
   if (File.exists(tmp)) throw new Error("temporary file exists: " + astroRsiBase(tmp));
   var view = astroRsiView(id), w = view.window;
   if (!view.isMainView) throw new Error(id + " is not a main view");
   var img = view.image;
   if (!(img.isReal && img.bitsPerSample == 32)) w.setSampleFormat(32, true);
   try {
      if (!w.saveAs(tmp, false, false, false, false)) throw new Error("saving " + id + " failed");
      if (!File.exists(tmp)) throw new Error("save of " + id + " reported success but wrote nothing");
      if (File.exists(path)) throw new Error("refusing to overwrite " + astroRsiBase(path) + " (it appeared during the save)");
      File.move(tmp, path);
   } catch (x) {
      // tmp did not exist before the save, so it is this save's own: a partial file left
      // here would make every later run to this target refuse
      if (File.exists(tmp)) File.remove(tmp);
      throw x;
   }
   var rec = astroRsiMeasure(view.image);
   rec.path = path;
   rec.seconds = (Date.now() - t0) / 1000;
   R.saves[id] = rec;
   R.flush();
}

// ---------------------------------------------------------------- session

function astroRsiRun(session) {
   var R = astroRsiRecord(session);
   try {
      var i, ok = true;
      for (i = 0; i < session.opens.length; ++i)
         R.opens[session.opens[i][0]] = astroRsiOpen(session.opens[i][0], session.opens[i][1]);
      R.flush();
      for (i = 0; ok && i < session.wcs_checks.length; ++i)
         ok = astroRsiWcsCheck(session.wcs_checks[i][0], session.wcs_checks[i][1], session.wcs_tolerance_arcsec, R);
      for (i = 0; ok && i < session.steps.length; ++i) ok = astroRsiRunStep(session.steps[i], R);
      if (ok) {
         for (i = 0; i < session.saves.length; ++i) astroRsiSave(session.saves[i][0], session.saves[i][1], R);
         R.status = "OK";
      } else {
         R.status = "FAILED";
         R.error = "a step failed";
      }
   } catch (x) {
      R.status = "FAILED";
      R.error = astroRsiRedact(x.message || String(x));
   }
   try {
      var ws = ImageWindow.windows;
      for (var j = 0; j < ws.length; ++j) ws[j].forceClose();
   } catch (y) {
      if (R.status == "OK") { R.status = "FAILED"; R.error = "closing windows failed: " + y; }
   }
   R.finished_ms = Date.now();
   R.flush();
}
