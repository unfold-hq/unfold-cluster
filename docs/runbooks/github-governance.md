# GitHub merge queues

[Repository policy](../../github/repositories.json) applies changes automatically. Set `apply` to false for preview.
[GitHub Actions](../../.github/workflows/github-governance.yml) reads the latest main
on relevant pushes, hourly and on manual dispatch. The job runs independently of the
cluster. Pull requests and queue commits run offline tests without the App credential.

## Transfer ownership from a previous writer

1. Merge [the client workflow](https://github.com/unfold-hq/unfold-client/pull/21)
   and the cluster workflows. Confirm the named checks actually pass on a pull request.
   The client walk now runs even for documentation changes. Check runner capacity.
2. Install a dedicated GitHub App on the organisation with repository Administration
   read/write, Contents read and Metadata read. Select all repositories for discovery.
   Restrict the github-governance environment to the main branch before setting its
   GOVERNANCE_CLIENT_ID variable and GOVERNANCE_PRIVATE_KEY secret. Protect workflow
   and policy edits as administrator changes. Anyone able to change trusted main code
   can exercise the App's permissions.
3. Dispatch the workflow on main. Inspect the proposed requests in the log.
   Expect no change for unfold, an in-place update of cluster rule 25791226,
   a new client rule and auto-merge enabled on cluster and client. Stop on other changes.
4. Retire the previous writer for the managed rules and auto-merge settings.
   Suspend it and disable automatic approval. Verify the live suspension and retain
   the previous state for recovery. Existing release branch and tag rules stay in
   GitHub outside the scope of this workflow. Review them separately. Record the current settings and rules before cutover.
5. Change apply to true in a reviewed pull request. After merge, check the workflow
   rereads each changed repository successfully. Dispatch again and expect empty
   change lists. Confirm a real queue run reports all required checks before relying
   on it. Enabling auto-merge leaves the choice to enqueue each pull request with its owner.

## Policy and recovery

The [main ruleset](../../github/main-ruleset.json) is also the queue template.
Cluster main requires all 17 checks and resolved conversations. Queue commits test
the integrated result, so the strict up-to-date requirement is off. No bypass is granted.
The other branches use the single check configured for each repository. The reconciler
owns the entire named ruleset. Edit it in Git. It never deletes rulesets or repositories.

New public non-fork repositories use their default branch and a ci.yml workflow with
a gate job. Add an exception in the policy for a different workflow, branch or job.
Only explicitly listed public forks participate. Private and archived repositories are
excluded. Missing workflows, filtered triggers, disabled merge commits or unrecognised
existing protections require review. The job reports a failure and continues with other
repositories. Static inspection cannot prove job success or detect all conditional skips.

For an incident disable the workflow, cancel any running reconciliation and restore
the recorded rules and settings if necessary. A failed run can leave partial changes.
Return apply to false before re-enabling the workflow. Review the next preview.
Removing an override restores defaults. It does not release ownership of a public repository.

Run the offline checks from the repository root with Python 3.10+ and PyYAML installed.

    mise exec -- python3 -m unittest discover -s github

Only run the reconciler locally against a reviewed preview configuration.
