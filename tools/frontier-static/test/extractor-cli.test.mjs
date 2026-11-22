import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { REQUIRED_RESOURCES, buildRequest, parseArgs, selectBuild, } from "../extract-frontier-static.mjs";
test("combined extraction reports missing geography and collision inputs before resolving cache files", t => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "frontier-extraction-layout-"));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    const resourceIndex = path.join(root, "resfileindex.txt");
    fs.writeFileSync(resourceIndex, `${REQUIRED_RESOURCES.types},ab/cd,unused,7,7\n`);
    const selected = { build: 3712181, files: { resourceIndex }, resFilesRoot: path.join(root, "ResFiles") };
    assert.throws(() => buildRequest(selected, root), error => {
        assert.ok(error instanceof Error);
        assert.match(error.message, /build 3712181 is recognized/);
        assert.match(error.message, /bin64\/staticdata\/mapObjects\.db/);
        assert.match(error.message, /bin64\/bundle\.collision/);
        assert.ok(error.message.includes(REQUIRED_RESOURCES.systems));
        return true;
    });
});
test("the Frontier snapshot includes deployable component authority", () => {
    assert.equal(REQUIRED_RESOURCES.spaceComponentsByType, "res:/staticdata/spacecomponentsbytype.fsdbinary");
});
test("the Frontier snapshot includes landscape site authority", () => {
    assert.equal(REQUIRED_RESOURCES.landscapes, "res:/staticdata/landscape.fsdbinary");
    assert.equal(REQUIRED_RESOURCES.ecosystems, "res:/staticdata/ecosystem.fsdbinary");
    assert.equal(REQUIRED_RESOURCES.dungeons, "res:/staticdata/dungeons.fsdbinary");
});
test("the Frontier dungeon resource also supplies Rift authority", () => {
    assert.equal(REQUIRED_RESOURCES.dungeons, "res:/staticdata/dungeons.fsdbinary");
});
test("the Frontier snapshot includes modular ship creation authority", () => {
    assert.equal(REQUIRED_RESOURCES.creationTemplates, "res:/staticdata/creation_templates.fsdbinary");
    assert.equal(REQUIRED_RESOURCES.creationModules, "res:/staticdata/creation_modules.fsdbinary");
    assert.equal(REQUIRED_RESOURCES.creationParts, "res:/staticdata/creation_parts.fsdbinary");
    assert.equal(REQUIRED_RESOURCES.creationHardpointTypes, "res:/staticdata/creation_hardpoint_types.fsdbinary");
});
test("the Frontier snapshot includes client type-list authority", () => {
    assert.equal(REQUIRED_RESOURCES.typeLists, "res:/staticdata/typelist.fsdbinary");
});
test("parseArgs accepts an explicit Frontier client and build", () => {
    const clientRoot = path.resolve("tmp", "frontier client");
    const outDir = path.resolve("tmp", "frontier output");
    const options = parseArgs([
        "--client-root",
        clientRoot,
        "--build",
        "3450341",
        "--out",
        outDir,
        "--force",
        "--dry-run",
    ]);
    assert.equal(options.clientRoot, clientRoot);
    assert.equal(options.build, 3450341);
    assert.equal(options.outDir, outDir);
    assert.equal(options.force, true);
    assert.equal(options.dryRun, true);
});
test("selectBuild chooses the requested build or newest available build", () => {
    const candidates = [{ build: 3450341 }, { build: 3440000 }];
    assert.equal(selectBuild(candidates, null).build, 3450341);
    assert.equal(selectBuild(candidates, 3440000).build, 3440000);
    assert.throws(() => selectBuild(candidates, 1), /is not installed/);
});
//# sourceMappingURL=extractor-cli.test.mjs.map