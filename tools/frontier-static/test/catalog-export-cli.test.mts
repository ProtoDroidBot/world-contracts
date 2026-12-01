import assert from "node:assert/strict";
import path from "node:path";
import test from "node:test";
import { parseArgs, usage } from "../export-frontier-catalogs.mjs";

test("target catalog CLI requires explicit source and preserves paths and owned-force selection", () => {
  const result = parseArgs(["--client-root", "source with spaces", "--out", "target catalogs", "--force"]);
  assert.equal(result.clientRoot, path.resolve("source with spaces"));
  assert.equal(result.out, path.resolve("target catalogs"));
  assert.equal(result.force, true);
  assert.ok(parseArgs(["--client-root", "source"]).out.endsWith(path.join("frontier-catalogs", "3693609")));
  const stillness = parseArgs(["--client-root", "source", "--build", "3712181"]);
  assert.equal(stillness.build, "3712181");
  assert.ok(stillness.out.endsWith(path.join("frontier-catalogs", "3712181")));
  const target = parseArgs(["--client-root", "source", "--build", "3767371"]);
  assert.equal(target.build, "3767371");
  assert.ok(target.out.endsWith(path.join("frontier-catalogs", "3767371")));
  assert.equal(parseArgs(["--help"]).help, true);
  assert.match(usage(), /does not enable gameplay/);
});

test("target catalog CLI rejects duplicate, missing and version-substitution arguments", () => {
  for (const args of [[], ["--client-root"], ["--client-root", "--force"],
    ["--client-root", "source", "--client-root", "other"], ["--client-root", "source", "--build", "3640684"],
    ["--client-root", "source", "--build", "3746036"],
    ["--client-root", "source", "--force", "--force"]]) assert.throws(() => parseArgs(args));
});
