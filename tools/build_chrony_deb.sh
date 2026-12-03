#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Builds Debian's chrony with the patches in chrony/ added, in a container
# of the release: the release's own source package, each patch appended to
# its debian/patches, and a version that sorts above the release's and
# below its next (CHRONY_SUFFIX).
#
# Usage: tools/build_chrony_deb.sh [OUTPUT_DIRECTORY]   (default dist)
#
# chrony/debian-version sets CHRONY_RELEASE, the Debian release;
# CHRONY_VERSION, its chrony; and CHRONY_SUFFIX.

set -euo pipefail

# Set in the container, where chrony/ is /patches.
PATCHES=${PATCHES:-$(cd "$(dirname "$0")/../chrony" && pwd)}
readonly PATCHES
# shellcheck source=chrony/debian-version
source "${PATCHES}/debian-version"
readonly CHRONY_RELEASE CHRONY_VERSION CHRONY_SUFFIX

# Runs in the container, as root, in an empty directory: /patches is
# chrony/, /output the output directory, $1 the caller's uid:gid.
build() {
  local owner=$1 patch
  export DEBIAN_FRONTEND=noninteractive
  sed -i 's/^Types: deb$/Types: deb deb-src/' /etc/apt/sources.list.d/debian.sources
  apt-get update -q
  apt-get install -q -y --no-install-recommends build-essential devscripts quilt
  apt-get source -q "chrony=${CHRONY_VERSION}"
  cd chrony-*/
  apt-get build-dep -q -y .
  for patch in /patches/*.patch; do
    cp "${patch}" debian/patches/
    basename "${patch}" >> debian/patches/series
  done
  DEBEMAIL=ch@murgatroid.com DEBFULLNAME="Christopher Hoover" \
    dch --newversion "${CHRONY_VERSION}${CHRONY_SUFFIX}" --distribution "${CHRONY_RELEASE}" \
    --force-distribution "tempcomp: add tau option (chrony-tempcomp)."
  dpkg-buildpackage -b -us -uc
  cp ../chrony_*.deb /output/
  chown "${owner}" /output/chrony_*.deb
}

main() {
  local output=${1:-dist}
  mkdir -p "${output}"
  output=$(cd "${output}" && pwd)
  docker run --rm -e PATCHES=/patches \
    -v "${PATCHES}:/patches:ro" -v "${output}:/output" \
    -v "$(cd "$(dirname "$0")" && pwd)/build_chrony_deb.sh:/build.sh:ro" -w /build \
    "debian:${CHRONY_RELEASE}" /build.sh --in-container "$(id -u):$(id -g)"
}

if [[ ${1:-} == --in-container ]]; then
  build "$2"
else
  main "$@"
fi
