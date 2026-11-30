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
    # Link the package version for this exact manifest, including on a rebuilt run.
    owner_api=users
    if [[ $OWNER_TYPE == Organization ]]; then
        owner_api=orgs
    fi
    package_versions="$owner_api/$GITHUB_REPOSITORY_OWNER/packages/container/${image##*/}/versions"
    image_url=$(gh api --paginate "$package_versions?per_page=100" \
        --jq ".[] | select(.name == \"${source_image##*@}\") | .html_url")
    if [[ -z $image_url ]]; then
        echo "Package version for $source_image is not visible yet. Rerun the release job." >&2
        exit 1
    fi

    # An older run may be recovering after a newer version has shipped.
    latest_tag=$(gh api "repos/$GITHUB_REPOSITORY/releases/latest" --jq .tag_name)
    highest_tag=$(printf '%s\n' "$latest_tag" "$TAG" | sort -V | tail -1)
    make_latest=false
    if [[ $highest_tag == "$TAG" ]]; then
        make_latest=true
    fi
    {
        cat RELEASE.md
        printf '\n## Container image\n\n'
        printf '[View %s in GitHub Container Registry](%s?tag=%s) (Linux amd64 and arm64).\n\n' "$TAG" "$image_url" "$TAG"
        printf '    docker pull %s:%s\n' "$image" "$TAG"
    } | gh release create "$TAG" --verify-tag --title "$TAG" --notes-file - --latest="$make_latest"
fi
