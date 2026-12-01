"use strict";

function releaseNotes({ body, version, imageOwner, amd64, arm64 }) {
  if (!/^[0-9]+\.[0-9]+\.[0-9]+(?:-beta\.[0-9]+)?$/.test(version) ||
      !/^[a-z0-9][a-z0-9_-]*$/.test(imageOwner)) {
    throw new Error("Invalid release version or Docker Hub username.");
  }
  for (const metadata of [amd64, arm64]) {
    if (!metadata || !/^[0-9]+(?:\.[0-9]+)*$/.test(metadata.debian) ||
        !/^[0-9]+(?:\.[0-9]+)*$/.test(metadata.python)) {
      throw new Error("Invalid Debian or Python version from a tested image.");
    }
  }
  if (typeof body !== "string" || !body.trim()) {
    throw new Error("The generated changelog is empty.");
  }
  const dependencyLines = ["debian", "python"].flatMap(key => {
    const name = key === "debian" ? "Debian" : "Python";
    return amd64[key] === arm64[key]
      ? [`- ${name}: \`${amd64[key]}\``]
      : [`- ${name} (amd64): \`${amd64[key]}\``, `- ${name} (arm64): \`${arm64[key]}\``];
  });
  return [
    ...(version.includes("-beta.") ? ["Pre-release built from `main`."] : []),
    `Docker image: \`${imageOwner}/ohlibre:${version}\``,
    "",
    "## Container build dependencies",
    ...dependencyLines,
    "",
    body
  ].join("\n");
}

module.exports = { releaseNotes };
