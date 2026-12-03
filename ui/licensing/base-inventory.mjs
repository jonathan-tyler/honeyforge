import { readFile, writeFile } from "node:fs/promises";
import { gunzipSync } from "node:zlib";
import { format } from "prettier";
import { downloadSource } from "./download-source.mjs";

const tag = process.argv[2];

if (!tag || !/^26\.\d+\.\d+$/.test(tag)) {
  throw new Error(
    "Supply the exact Node 26 default source tag recorded beside the runtime FROM.",
  );
}

const containerfile = await readFile(
  "apps/honeyforge-tui/Containerfile",
  "utf8",
);

const digest = [
  ...containerfile.matchAll(
    /^FROM registry\.access\.redhat\.com\/hi\/nodejs@(sha256:[a-f0-9]{64})/gm,
  ),
].at(-1)?.[1];

if (!digest) {
  throw new Error("Runtime digest not found");
}

const origin = `https://api-hummingbird.hummingbird-project.io/v1/images/nodejs/sbom/${tag}`;
const response = await downloadSource(origin);
const decoded =
  response[0] === 0x1f && response[1] === 0x8b
    ? gunzipSync(response)
    : response;
const sbom = JSON.parse(decoded.toString("utf8"));

const packages = sbom.amd64.packages
  .filter((item) => item.category === "runtime")
  .map((item) => {
    const { name, license, purl } = item;
    const version = item.version ?? item.evr;
    const type = item.type ?? purl?.match(/^pkg:([^/]+)\//)?.[1];
    const sourceRpm = item.source_package ?? item.sourcerpm ?? "";

    if (
      !name ||
      !version ||
      !type ||
      !license ||
      !purl ||
      (type === "rpm" && !sourceRpm)
    ) {
      throw new Error(`Incomplete publisher SBOM metadata for ${name}`);
    }

    return { name, version, type, license, purl, sourceRpm };
  });

if (packages.length === 0 || packages.length !== sbom.amd64.runtime_count) {
  throw new Error("Publisher SBOM runtime package count does not match");
}

const content = {
  publisher: "Project Hummingbird / Red Hat",
  sourceTag: tag,
  digest,
  platform: "linux/amd64",
  origin,
  materialModifications:
    "None by honeyforge; original base layers and included notices are retained.",
  packages,
};

await writeFile(
  "../licensing/base-runtime.json",
  await format(JSON.stringify(content), { parser: "json" }),
);
console.log(
  `Inventoried ${packages.length} runtime-base packages from the publisher SBOM for ${digest}.`,
);
