#!/usr/bin/env bash
set -euo pipefail

image="ghcr.io/${GITHUB_REPOSITORY,,}"
# Record the build digest with the commit so retries reuse the original image.
git -c user.name='github-actions[bot]' -c user.email='41898282+github-actions[bot]@users.noreply.github.com' \
    tag -a "$TAG" "$GITHUB_SHA" -m "$image@$DIGEST"
if ! git push origin "refs/tags/$TAG"; then
    # A previous attempt may already have reserved the tag.
    git fetch --no-tags origin "refs/tags/$TAG"
    [[ $(git rev-parse 'FETCH_HEAD^{commit}') == "$GITHUB_SHA" ]]
    [[ $(git cat-file -t FETCH_HEAD) == tag ]]
    source_image=$(git cat-file tag FETCH_HEAD | sed '1,/^$/d')
else
    source_image="$image@$DIGEST"
fi
[[ ${source_image%@*} == "$image" && ${source_image##*@} =~ ^sha256:[0-9a-f]{64}$ ]]

docker buildx imagetools create --tag "$image:$TAG" "$source_image"
if [[ $(gh release view "$TAG" --json isDraft --jq .isDraft 2>/dev/null) != false ]]; then
    {
        cat RELEASE.md
        printf '\nContainer image: %s:%s\n' "$image" "$TAG"
    } | gh release create "$TAG" --verify-tag --title "$TAG" --notes-file -
fi
