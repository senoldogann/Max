#!/bin/sh
# Xcode Cloud runs this right after cloning. Max.xcodeproj is generated from
# project.yml and is not in git, so generate it before Xcode Cloud builds.
set -eu

brew install xcodegen
cd "$CI_PRIMARY_REPOSITORY_PATH/apps"
xcodegen generate
