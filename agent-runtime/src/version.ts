import { readFileSync } from "node:fs";

interface PackageMetadata {
  version?: unknown;
}

const packageJsonUrl = new URL("../package.json", import.meta.url);
const metadata = JSON.parse(readFileSync(packageJsonUrl, "utf8")) as PackageMetadata;

export const VERSION = typeof metadata.version === "string" ? metadata.version : "0.0.0";
