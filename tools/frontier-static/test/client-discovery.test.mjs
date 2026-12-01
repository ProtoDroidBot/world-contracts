import assert from "node:assert/strict";
import fs from "node:fs";
import { createHash } from "node:crypto";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import test from "node:test";
import { discoverFrontierClients, likelyClientRoots, selectBuild, } from "../lib/frontier-client-discovery.mjs";
const DISCOVERY_CLI = path.resolve("tools", "frontier-static", "discover-frontier-client.mjs");
function writeFile(filePath, contents = "fixture") {
    fs.mkdirSync(path.dirname(filePath), { recursive: true });
    fs.writeFileSync(filePath, contents);
}
function populateBuild(buildRoot, { build, platform, sync = build, blueName = platform === "windows" ? "blue.pyd" : "blue.so", codename = "cycle-6", } = {}) {
    writeFile(path.join(buildRoot, "start.ini"), [
        "[main]",
        "version = 20.04",
        `build = ${build}`,
        `codename = ${codename}`,
        "region = ccp",
        `sync = ${sync}`,
        `branch = //frontier/${codename}`,
        "appname = FRONTIER",
        "",
    ].join("\n"));
    for (const relativePath of [
        "code.ccp",
        "manifest.dat",
        "resfileindex.txt",
        path.join("bin64", "staticdata", "mapObjects.db"),
        path.join("bin64", "cacert.pem"),
        path.join("bin64", "packages", "certifi", "cacert.pem"),
        path.join("bin64", "bundle.collision"),
        path.join("bin64", blueName),
        platform === "windows"
            ? path.join("bin64", "exefile.exe")
            : path.join("bin64", "exefile"),
    ]) {
        writeFile(path.join(buildRoot, relativePath));
    }
}
function makeWindowsFixture(root, channel, build, options = {}) {
    fs.mkdirSync(path.join(root, "ResFiles"), { recursive: true });
    const buildRoot = path.join(root, channel);
    populateBuild(buildRoot, { build, platform: "windows", ...options });
    return buildRoot;
}
function makeMacFixture(root, channel, build) {
    const cacheRoot = path.join(root, "SharedCache");
    fs.mkdirSync(path.join(cacheRoot, "ResFiles"), { recursive: true });
    const buildRoot = path.join(cacheRoot, channel, "EVE.app", "Contents", "Resources", "build");
    populateBuild(buildRoot, { build, platform: "macos" });
    return buildRoot;
}
function writeCopiedChannelIndex(buildRoot, channel = "stillness") {
    const rows = ["start.ini", "code.ccp", "bin64/blue.pyd"].map(relative => {
        const contents = fs.readFileSync(path.join(buildRoot, relative));
        const digest = createHash("md5").update(contents).digest("hex");
        return `app:/${relative},00/fixture_${digest},${digest},${contents.length},1,33188`;
    });
    const indexPath = path.join(buildRoot, `index_${channel}.txt`);
    writeFile(indexPath, `${rows.join("\n")}\n`);
    return indexPath;
}
test("discovers the Windows channel layout and records exact metadata", (t) => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "Frontier Client With Spaces "));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    const buildRoot = makeWindowsFixture(root, "stillness", 3474408);
    const candidates = discoverFrontierClients({ clientRoot: root });
    assert.equal(candidates.length, 1);
    const selected = selectBuild(candidates);
    assert.equal(selected.build, 3474408);
    assert.equal(selected.metadata.sync, 3474408);
    assert.equal(selected.metadata.version, "20.04");
    assert.equal(selected.metadata.branch, "//frontier/cycle-6");
    assert.equal(selected.metadata.codename, "cycle-6");
    assert.equal(selected.metadata.region, "ccp");
    assert.equal(selected.nativeBlueName, "blue.pyd");
    assert.equal(selected.buildRoot, fs.realpathSync.native(buildRoot));
    assert.equal(selected.files.mapObjects, fs.realpathSync.native(path.join(buildRoot, "bin64/staticdata/mapObjects.db")));
    assert.equal(selected.resFilesRoot, fs.realpathSync.native(path.join(root, "ResFiles")));
});
test("accepts an explicit Windows build directory with sibling ResFiles", (t) => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "frontier-direct-build-"));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    const buildRoot = makeWindowsFixture(root, "stillness", 3474408, {
        blueName: "blue.dll",
    });
    const [selected] = discoverFrontierClients({ clientRoot: buildRoot });
    assert.equal(selected.channel, "stillness");
    assert.equal(selected.nativeBlueName, "blue.dll");
    assert.equal(selected.clientRoot, fs.realpathSync.native(root));
});
test("identifies a renamed standalone Windows copy by its matching launcher index", t => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "frontier-copied-channel-"));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    const buildRoot = path.join(root, "EF-3767371-Staging");
    populateBuild(buildRoot, { build: 3767371, platform: "windows", codename: "cycle-7" });
    fs.mkdirSync(path.join(buildRoot, "ResFiles"));
    writeCopiedChannelIndex(buildRoot);
    for (const clientRoot of [root, buildRoot]) {
        const [selected] = discoverFrontierClients({ clientRoot });
        assert.equal(selected.channel, "stillness");
        assert.equal(selected.build, 3767371);
        assert.equal(selected.buildRoot, fs.realpathSync.native(buildRoot));
        assert.equal(selected.resFilesRoot, fs.realpathSync.native(path.join(buildRoot, "ResFiles")));
    }
});
test("copied Windows channel inference rejects ambiguous, duplicate and mismatched index evidence", t => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "frontier-copied-channel-invalid-"));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    const buildRoot = makeWindowsFixture(root, "renamed-copy", 3767371);
    const indexPath = writeCopiedChannelIndex(buildRoot);
    const original = fs.readFileSync(indexPath, "utf8");
    const otherIndex = writeCopiedChannelIndex(buildRoot, "utopia");
    assert.throws(() => discoverFrontierClients({ clientRoot: buildRoot }), /Ambiguous copied Frontier channel/);
    fs.unlinkSync(otherIndex);
    for (const relative of ["start.ini", "code.ccp", "bin64/blue.pyd"]) {
        const lines = original.trimEnd().split("\n");
        const rowIndex = lines.findIndex(line => line.startsWith(`app:/${relative},`));
        writeFile(indexPath, `${lines.filter((_, index) => index !== rowIndex).join("\n")}\n`);
        assert.throws(() => discoverFrontierClients({ clientRoot: buildRoot }), /Invalid copied Frontier channel index entry/);
        writeFile(indexPath, `${original}${lines[rowIndex]}\n`);
        assert.throws(() => discoverFrontierClients({ clientRoot: buildRoot }), /Invalid copied Frontier channel index entry/);
        const fields = lines[rowIndex].split(",");
        fields[3] = String(Number(fields[3]) + 1);
        lines[rowIndex] = fields.join(",");
        writeFile(indexPath, `${lines.join("\n")}\n`);
        assert.throws(() => discoverFrontierClients({ clientRoot: buildRoot }), /Copied Frontier channel index does not match/);
        fields[3] = String(Number(fields[3]) - 1);
        fields[2] = "0".repeat(32);
        lines[rowIndex] = fields.join(",");
        writeFile(indexPath, `${lines.join("\n")}\n`);
        assert.throws(() => discoverFrontierClients({ clientRoot: buildRoot }), /Copied Frontier channel index does not match/);
    }
});
test("Windows channel discovery retains unnamed-copy fallback and launcher parent-index precedence", t => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "frontier-channel-defaults-"));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    const buildRoot = makeWindowsFixture(root, "custom-copy", 3767371);
    assert.equal(discoverFrontierClients({ clientRoot: buildRoot })[0].channel, "custom-copy");
    writeCopiedChannelIndex(buildRoot);
    writeCopiedChannelIndex(buildRoot, "utopia");
    writeFile(path.join(root, "index_custom-copy.txt"), "launcher-owned channel");
    assert.equal(discoverFrontierClients({ clientRoot: buildRoot })[0].channel, "custom-copy");
});
test("preserves discovery of the existing macOS SharedCache app layout", (t) => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "frontier-macos-"));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    const buildRoot = makeMacFixture(root, "stillness", 3467658);
    const [selected] = discoverFrontierClients({ clientRoot: root });
    assert.equal(selected.platform, "macos");
    assert.equal(selected.layout, "macos-app");
    assert.equal(selected.nativeBlueName, "blue.so");
    assert.equal(selected.buildRoot, fs.realpathSync.native(buildRoot));
});
test("selects the 3712181 channel and its sibling cache without packaged system geography", t => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "frontier-3712181-"));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    fs.mkdirSync(path.join(root, "ResFiles"));
    const install = path.join(root, "EF-3712181", "EVE Frontier");
    const channel = makeWindowsFixture(install, "stillness", 3712181, { codename: "cycle-7" });
    makeWindowsFixture(install, "utopia", 3366068);
    writeFile(path.join(install, "index_stillness.txt"), "app:/start.ini,00/start,digest,1,1");
    fs.unlinkSync(path.join(channel, "bin64/staticdata/mapObjects.db"));
    for (const clientRoot of [install, channel]) {
        const candidates = discoverFrontierClients({ clientRoot });
        const client = selectBuild(candidates, 3712181);
        assert.equal(client.channel, "stillness");
        assert.equal(client.metadata.sync, 3712181);
        assert.equal(client.metadata.branch, "//frontier/cycle-7");
        assert.equal(client.resFilesRoot, fs.realpathSync.native(path.join(install, "ResFiles")));
        assert.equal(Object.hasOwn(client.files, "mapObjects"), false);
        assert.equal(client.files.collisionBundle, fs.realpathSync.native(path.join(channel, "bin64/bundle.collision")));
        assert.throws(() => selectBuild(candidates, 3693609), /is not installed/);
    }
    fs.rmdirSync(path.join(install, "ResFiles"));
    assert.throws(() => discoverFrontierClients({ clientRoot: channel }), /No ResFiles tree for indexed Frontier channel/);
    assert.throws(() => selectBuild(discoverFrontierClients({ clientRoot: install }), 3712181), /is not installed/);
});
test("omits the collision path when discovering a client without that asset", t => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "frontier-no-collision-"));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    const channel = makeWindowsFixture(root, "nebula", 2703993);
    fs.unlinkSync(path.join(channel, "bin64/bundle.collision"));
    const client = selectBuild(discoverFrontierClients({ clientRoot: channel }), 2703993);
    assert.equal(Object.hasOwn(client.files, "collisionBundle"), false);
});
test("selects a unique newest build and rejects an equal-highest ambiguity", (t) => {
    const firstRoot = fs.mkdtempSync(path.join(os.tmpdir(), "frontier-first-"));
    const secondRoot = fs.mkdtempSync(path.join(os.tmpdir(), "frontier-second-"));
    t.after(() => {
        fs.rmSync(firstRoot, { recursive: true, force: true });
        fs.rmSync(secondRoot, { recursive: true, force: true });
    });
    makeWindowsFixture(firstRoot, "stillness", 3474408);
    makeWindowsFixture(firstRoot, "legacy", 3467658);
    assert.equal(selectBuild(discoverFrontierClients({ clientRoot: firstRoot })).build, 3474408);
    makeWindowsFixture(secondRoot, "stillness", 3474408);
    const ambiguous = discoverFrontierClients({ roots: [firstRoot, secondRoot] });
    assert.throws(() => selectBuild(ambiguous), /ambiguous across equally ranked installs/);
    assert.throws(() => selectBuild(ambiguous, 3474408), /ambiguous across equally ranked installs/);
});
test("rejects incomplete clients and multiple native blue binaries", (t) => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "frontier-invalid-"));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    const buildRoot = makeWindowsFixture(root, "stillness", 3474408);
    fs.rmSync(path.join(buildRoot, "manifest.dat"));
    assert.throws(() => discoverFrontierClients({ clientRoot: root }), /manifest not found/);
    writeFile(path.join(buildRoot, "manifest.dat"));
    writeFile(path.join(buildRoot, "bin64", "blue.dll"));
    assert.throws(() => discoverFrontierClients({ clientRoot: root }), /exactly one Frontier native blue binary/);
});
test("likely Windows roots include the machine-wide CCP cache location", () => {
    const roots = likelyClientRoots({
        platform: "win32",
        env: { SystemDrive: "Z:" },
        homeDirectory: path.resolve("fixture-home"),
    });
    assert.equal(roots.some((candidate) => candidate.toLowerCase().includes("ccp") &&
        candidate.toLowerCase().includes("eve frontier")), true);
});
test("discovery CLI emits JSON for a path containing spaces", (t) => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "Frontier CLI With Spaces "));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    makeWindowsFixture(root, "stillness", 3474408);
    const result = spawnSync(process.execPath, [DISCOVERY_CLI, "--client-root", root, "--build", "3474408", "--json"], { encoding: "utf8" });
    assert.equal(result.status, 0, result.stderr);
    const record = JSON.parse(result.stdout);
    assert.equal(record.metadata.build, 3474408);
    assert.equal(record.nativeBlueName, "blue.pyd");
    assert.equal(record.buildRoot.includes(" "), true);
});
//# sourceMappingURL=client-discovery.test.mjs.map