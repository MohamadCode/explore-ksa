// Runs static/engine.js under Node for tests/parity.py (reads scenarios on stdin, prints results).
const fs = require("fs"), vm = require("vm"), path = require("path");
globalThis.window = globalThis;
for (const f of ["data.js", "engine.js"]) vm.runInThisContext(fs.readFileSync(path.join(__dirname, "..", "static", f), "utf8"));
const scenarios = JSON.parse(fs.readFileSync(0, "utf8"));
const out = scenarios.map((s) => globalThis.EJEngine.handle(s.message, s.adjustments, s.previous, s.intent, s.city));
process.stdout.write(JSON.stringify(out));
