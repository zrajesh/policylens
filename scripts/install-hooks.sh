#!/usr/bin/env bash
# Configures this clone to use the repository's git hooks and owner identity.
# Usage: scripts/install-hooks.sh [forbidden-terms-regex]
set -euo pipefail

owner_name="zrajesh"
owner_email="54663679+zrajesh@users.noreply.github.com"

git config core.hooksPath scripts/git-hooks
git config user.name "$owner_name"
git config user.email "$owner_email"
git config autobuild.ownerEmail "$owner_email"
if [ "${1:-}" != "" ]; then
  git config autobuild.forbiddenPattern "$1"
fi
chmod +x scripts/git-hooks/*
echo "Hooks installed for $owner_name."
