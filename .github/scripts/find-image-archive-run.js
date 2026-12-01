"use strict";

const ARCHES = ["amd64", "arm64"];

async function findImageArchiveRun({ github, owner, repo, targetSha, mode, branch, pullNumber }) {
  const { data: targetCommit } = await github.rest.repos.getCommit({
    owner,
    repo,
    ref: targetSha
  });
  const treeSha = targetCommit.commit.tree.sha;
  let sources = [];
  let events = [];

  if (mode === "pull-request") {
    const { data: pull } = await github.rest.pulls.get({ owner, repo, pull_number: pullNumber });
    if (!pull.merged_at || pull.base.ref !== branch) return null;
    sources = [pull];
    events = ["pull_request"];
  } else if (mode === "merged-pr") {
    const pulls = await github.paginate(github.rest.repos.listPullRequestsAssociatedWithCommit, {
      owner,
      repo,
      commit_sha: targetSha,
      per_page: 100
    });
    sources = pulls.filter(pull => pull.merged_at && pull.base.ref === branch);
    events = ["pull_request"];
  } else if (mode === "commit") {
    sources = [{ head: { sha: targetSha, ref: branch, repo: null } }];
    events = ["push", "workflow_dispatch"];
  } else {
    throw new Error(`Unknown image archive lookup mode: ${mode}`);
  }

  for (const source of sources) {
    const headSha = source.head.sha;
    const runs = await github.paginate(github.rest.actions.listWorkflowRuns, {
      owner,
      repo,
      workflow_id: "ci.yml",
      head_sha: headSha,
      per_page: 100
    });
    const candidates = runs
      .filter(run =>
        events.includes(run.event) &&
        run.head_sha === headSha &&
        run.head_branch === source.head.ref &&
        (!source.head.repo?.full_name ||
          !run.head_repository?.full_name ||
          run.head_repository.full_name === source.head.repo.full_name)
      )
      .sort((a, b) => b.run_number - a.run_number || b.run_attempt - a.run_attempt);
    const latest = candidates[0];
    if (!latest || latest.status !== "completed" || latest.conclusion !== "success") continue;

    const artifacts = await github.paginate(github.rest.actions.listWorkflowRunArtifacts, {
      owner,
      repo,
      run_id: latest.id,
      per_page: 100
    });
    const names = new Set(artifacts.filter(artifact => !artifact.expired).map(artifact => artifact.name));
    if (ARCHES.every(arch => names.has(`ohdio-linux-${arch}-${treeSha}`))) {
      return { runId: String(latest.id), treeSha };
    }
  }

  return null;
}

module.exports = { findImageArchiveRun };
