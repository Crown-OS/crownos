import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { generateKeyPairSync } from "node:crypto";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { assemble } from "../scripts/distribution/assemble.mjs";
import { candidate, hosts, releaseFiles, serialize } from "../crownos-iso/scripts/distribution/candidate.mjs";
import { seal } from "../crownos-iso/scripts/distribution/inventory.mjs";
import { mediaPath } from "../crownos-iso/download-worker/src/paths.js";

async function fixture(t, platform) {
  const root = await mkdtemp(join(tmpdir(), "crown-candidate-"));
  t.after(() => rm(root, { force: true, recursive: true }));
  async function put(path, bytes) {
    await mkdir(dirname(join(root, path)), { recursive: true });
    await writeFile(join(root, path), bytes);
  }
  if (hosts[platform].includes("macos")) {
    await put("native/migration-macos.pkg", "mock");
    await put(platform === "apple-silicon" ? "media/aurora.json" : "media/mac.iso", "mock");
  } else {
    await put("native/migration-linux.tar.zst", "mock");
    await put("native/migration-windows.exe", "mock");
    if (platform === "x86_64") {
      await put("media/test.iso", "mock");
      await put("media/payload/crownos/boot/x86_64/vmlinuz-linux", "MZ-test");
      await put("media/payload/crownos/boot/x86_64/initramfs-linux.img", "mock");
      await put("media/payload/crownos/x86_64/airootfs.sfs", "hsqs-test");
    } else {
      await put("media/test.img", "mock");
      await put("media/payload/crownos/boot/aarch64/crownos.efi", "MZ-test");
      await put("media/payload/crownos/aarch64/airootfs.sfs", "hsqs-test");
      await put("media/payload/crownos/aarch64/windows-models", "Board-" + platform + "\n");
    }
  }
  return root;
}

test("assemble each distribution and check every public download path", async t => {
  const entries = [];
  for (const platform of Object.keys(hosts)) {
    const root = await fixture(t, platform);
    const models = platform === "x86_64" ? [] : ["Board-" + platform];
    if (platform === "snapdragon") models.push("lenovo,thinkpad-t14s-lcd");
    const build = await assemble({platform, models, status:"stable", version:"1.0.0", limitations:[]}, root);
    for (const key of releaseFiles(build).keys()) assert.ok(mediaPath(key), key);
    entries.push(...build.entries);
    const release = await import(join(root,"distribution/release.json"), {with:{type:"json"}});
    if (platform === "snapdragon") {
      assert.deepEqual(build.entries.find(entry => entry.host === "windows").models, ["Board-snapdragon"]);
      assert.deepEqual(build.entries.find(entry => entry.host === "linux").models, models);
      await writeFile(join(root,"distribution/payload/crownos/aarch64/airootfs.sfs"),"hsqs-change");
      await assert.rejects(candidate(release.default,join(root,"distribution")),/signed payload/);
    }
  }
  assert.equal(entries.length, 8);
  const inventory = {schema_version:1,sequence:2,entries};
  const pair = generateKeyPairSync("ed25519").privateKey.export({format:"jwk"});
  const key = Buffer.from(pair.x,"base64url").toString("hex");
  const seed = Buffer.from(pair.d,"base64url").toString("hex");
  const {catalog:bytes,signature} = seal(inventory,seed,key);
  assert.equal(bytes,serialize(inventory));
  if (process.env.CROWNOS_TEST_WEBSITE) {
    const check = spawnSync("bun", ["-e", `
      import { isSignedBy } from "./src/util/release-catalog/verify-signature";
      import { parseCatalog } from "./src/util/release-catalog/parse-catalog";
      const { bytes, signature, key } = await Bun.stdin.json();
      const message = new TextEncoder().encode(bytes);
      if (!await isSignedBy(key,signature,message.buffer)) throw Error("bad signature");
      if (parseCatalog(JSON.parse(bytes)).entries.length !== 8) throw Error("incomplete catalog");
      message[0] ^= 1;
      if (await isSignedBy(key,signature,message.buffer)) throw Error("bad signature accepted");
    `],{encoding:"utf8",cwd:process.env.CROWNOS_TEST_WEBSITE,input:JSON.stringify({bytes,signature,key})});
    assert.equal(check.status,0,check.stderr);
  }
  if (process.env.CROWNOS_TEST_FFI) {
    for (const entry of entries) {
      const probe = input => spawnSync(process.env.CROWNOS_TEST_FFI,
        [input,signature,key,entry.host,entry.architecture,entry.models[0] ?? ""], {encoding:"utf8"});
      const result = probe(bytes);
      assert.equal(result.status,0,entry.platform + " " + result.stderr);
      assert.deepEqual(JSON.parse(result.stdout),entry);
      assert.equal(probe(bytes+" ").status,2);
    }
  }
});

test("missing model, mismatched media and missing assistant stop packaging", async t => {
  const spec = {platform:"arm64",models:[],status:"preview",version:"1.2.3",limitations:[]};
  await assert.rejects(assemble(spec, await fixture(t,"arm64")), /model/);
  await assert.rejects(assemble(spec, await fixture(t,"apple-silicon")), /one arm64 image/);
  const root = await fixture(t,"arm64");
  await rm(join(root,"native/migration-windows.exe"));
  await assert.rejects(assemble(spec,root), /migration-windows/);
});
