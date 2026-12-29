---
Status: active
Owner: CT
Created: 2026-12-29
Last verified: 2026-12-29
Kind: issue
Level: I1
---

# The release script pushes the tag before it builds

## Agent Index

- **Kind:** issue
- **Status:** active
- **Level:** I1
- **Last verified:** 2026-12-29
- **Resolution:** Open
- **Severity:** Medium. A failed build leaves a public tag with no release files.
- **Affected version:** master @ 058107d (v0.11.0)
- **Read when:** cutting a release, or changing `scripts/release-common.sh` here or in a sibling repo.
- **Search terms:** release-common.sh, tag before build, failed release build, tag with no assets, `just release-patch`, RELEASE_BUILD
- **Relates to:** [CLI orchestration](../architecture/cli-orchestration.md)

## Summary

`scripts/release-common.sh` creates the tag, pushes `master` and the tag, and
only then runs the build. If the build fails, the tag is already public. No
GitHub Release or wheel exists for it.

## Impact

The release files feed the pip index, so a tag without them publishes nothing
installable. The release must be finished by hand, or the public tag removed.

The preflight lowers the chance. Its default, `just ci-slow`, runs `just ci`,
which builds the wheel and smoke-tests it. The build after the tag can still
fail on its own, for example on a full disk or a network error. A run with
`RELEASE_PREFLIGHT` set to a lighter check loses that protection.

## Environment / versions

Bash on Linux, `scripts/release-common.sh` at `058107d`. No released version is
known to have hit this. v0.11.0 has both of its files.

## Evidence

The order in `pdomain_release_main` is preflight, `git tag -a`,
`git push origin "$RELEASE_BRANCH"`, `git push origin "$VERSION"`, then
`rm -rf dist` and `$RELEASE_BUILD`.

On 2026-12-29 the function ran in a scratch repository with a local bare
remote, a stub `gh`, `RELEASE_PREFLIGHT=true` and `RELEASE_BUILD=false`:

```text
Pushing master and exact tag v0.1.0 to origin...
 * [new tag]         v0.1.0 -> v0.1.0
Building release artifacts: false
ERROR: Release build failed after tagging v0.1.0.
       The tag is already pushed. Fix the build, then run:
```

`git ls-remote --tags origin` then listed `v0.1.0`.

Twelve sibling repos have a copy with the same order: pdomain-book-contracts,
pdomain-book-tools, pdomain-index-npm, pdomain-index-pip,
pdomain-ocr-labeler-spa, pdomain-ocr-simple-gui, pdomain-ocr-synth,
pdomain-ocr-trainer-spa, pdomain-ocr-training, pdomain-ops,
pdomain-pgdp-measure and pdomain-prep-for-pgdp. Only the order was compared.
The failure was reproduced with this repo's copy.

## Root-cause hypotheses

1. Confirmed by reading: the build replaced a step that started a GitHub
   workflow, which needed a pushed tag. The workflows were removed on
   2026-09-13 and the order stayed.

## Defects to fix

- The script pushes before it has built the files.
- After a failed build, the script cannot be run again for the same version.
  It computes the next tag from the existing ones.

## Next steps

1. Create the tag locally, build, and push only after the build succeeds. The
   tag must exist before the build, because hatch-vcs reads the version from it.
2. Delete the local tag if the build fails, so the script can run again.
3. Add a test with a local bare remote and `RELEASE_BUILD=false`. It should
   find no tag on the remote.
4. Copy the fix to the sibling repos.

## What is NOT broken

- A failed preflight stops the script before it makes a tag.
- `SKIP_PUSH=1` keeps the commit and tag local.
- The error message gives a working way to finish the release by hand.

## Resolution

Open.
