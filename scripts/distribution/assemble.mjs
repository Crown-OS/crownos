import { constants, copyFile, lstat, mkdir, readdir, readFile, writeFile } from "node:fs/promises";
import { extname, join } from "node:path";
import { pathToFileURL } from "node:url";

import {
  candidate, check, hash, hosts, payloadFiles, serialize
} from "../../crownos-iso/scripts/distribution/candidate.mjs";
import { versionPattern } from "../../crownos-iso/download-worker/src/paths.js";

const formats = { windows: "exe", linux: "tar.zst", macos: "pkg" };

async function stage(source, destination) {
  check((await lstat(source)).isFile(), "expected a regular file " + source);
  await copyFile(source, destination, constants.COPYFILE_FICLONE);
}

// Run in a fresh directory so no artifact from another target can enter a build.
export async function assemble({ platform, version, models, limitations, status }, root) {
  check(Object.hasOwn(hosts, platform) && versionPattern.test(version), "invalid platform or version");
  const media = join(root, "media");
  const out = join(root, "distribution");
  const suffix = {
    x86_64: /\.iso$/, arm64: /\.(iso|img)$/, snapdragon: /\.(iso|img)$/,
    "mac-intel": /\.iso$/, "apple-silicon": /\.json$/,
  }[platform];
  const images = (await readdir(media)).filter(name => suffix.test(name));
  check(images.length === 1, "expected one " + platform + " image");
  const image = "CrownOS-" + platform + "-" + version + extname(images[0]);
  await mkdir(out);
  await stage(join(media, images[0]), join(out, image));
  const assistants = {};
  for (const host of hosts[platform]) {
    const name = "CrownOS-Migration-" + host + "-" + platform + "-" + version + "." + formats[host];
    await stage(join(root, "native", "migration-" + host + "." + formats[host]), join(out, name));
    assistants[host] = name;
  }
  const payload = await payloadFiles(platform, join(media, "payload"));
  for (const { path } of payload) {
    const target = join(out, "payload", path);
    await mkdir(join(target, ".."), { recursive: true });
    await stage(join(media, "payload", path), target);
  }
  const release = {
    platform, version, models, status, limitations, image, assistants, payload,
    minimum_assistant: "0.1.0", guide: "https://crownos.org/download",
  };
  if (platform === "arm64" || platform === "snapdragon") {
    const boardList = join(media, "payload/crownos/aarch64/windows-models");
    const products = (await readFile(boardList, "utf8")).split("\n");
    release.windows_models = models.filter(model => products.includes(model));
  }
  const result = await candidate(release, out);
  await writeFile(join(out, "release.json"), serialize(release));
  await writeFile(join(root, "candidate.json"), serialize(result));
  return result;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const result = await assemble({
    platform: process.env.CROWNOS_PLATFORM, version: process.env.VERSION,
    status: process.env.RELEASE_STATUS, models: JSON.parse(process.env.MODELS),
    limitations: JSON.parse(process.env.LIMITATIONS),
  }, process.cwd());
  console.log("candidate_sha256", hash(serialize(result)));
}
