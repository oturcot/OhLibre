"use strict";

const assert = require("node:assert/strict");
const { releaseNotes } = require("./release-notes.js");

const args = {
  body: "## What's Changed\n* Example\n\n**Full Changelog**: https://example.com",
  version: "1.2.3-beta.1",
  imageOwner: "example",
  amd64: { debian: "13.7", python: "3.13.9" },
  arm64: { debian: "13.7", python: "3.13.9" }
};

assert.equal(releaseNotes(args), [
  "Pre-release built from `main`.",
  "Docker image: `example/ohlibre:1.2.3-beta.1`",
  "",
  "## Container build dependencies",
  "- Debian: `13.7`",
  "- Python: `3.13.9`",
  "",
  args.body
].join("\n"));

const stable = releaseNotes({
  ...args,
  version: "1.2.3",
  arm64: { debian: "13.8", python: "3.13.10" }
});
assert.ok(!stable.includes("Pre-release"));
assert.ok(stable.includes("- Debian (amd64): `13.7`\n- Debian (arm64): `13.8`"));
assert.ok(stable.includes("- Python (amd64): `3.13.9`\n- Python (arm64): `3.13.10`"));
assert.ok(stable.endsWith(args.body));
assert.throws(() => releaseNotes({ ...args, amd64: { debian: "", python: "3.13.9" } }));
assert.throws(() => releaseNotes({ ...args, body: "" }));
assert.throws(() => releaseNotes({ ...args, imageOwner: "bad/name" }));
