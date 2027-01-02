#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Builds with --host a host's settings package, tempcomp-filter-HOST, from
# tools/hosts/HOST: its filter settings and its chrony.conf tempcomp line;
# with --holdover test 3's tempcomp-holdover; or with --tau a host's
# tempcomp-tau-HOST, its tempcomp line for a chronyd with the tau option
# (README.md).  The filter itself is `cargo deb -p tempcomp-filter`.
#
# Usage: tools/build_deb.sh (--host HOST | --tau HOST | --holdover)
#        [OUTPUT_DIRECTORY]   (default dist)

set -euo pipefail

TOOLS=$(cd "$(dirname "$0")" && pwd)
readonly TOOLS
# The workspace's, so a host's package and the filter it needs agree.
VERSION=$(sed -n 's/^version = "\(.*\)"$/\1/p' "${TOOLS}/../Cargo.toml")
readonly VERSION
readonly HOST_SETTINGS=/etc/tempcomp-filter.toml
readonly CHRONY_CONF=/etc/chrony/conf.d/tempcomp-filter.conf
# Holds the tempcomp line's points, for a host whose line names it.
readonly CHRONY_POINTS=/etc/chrony/tempcomp-filter.points
readonly HOLDOVER_SETTINGS=/etc/tempcomp-holdover.conf
readonly TAU_CONF=/etc/chrony/conf.d/tempcomp-tau.conf
# The chrony with the tau option that --tau requires: CHRONY_SOURCE and
# CHRONY_REVISION in packaging/debian-version on
# https://github.com/charlieh0tel/chrony's debian/tau, whose builds for
# each release (+deb12, +deb13) sort above it.
readonly CHRONY_VERSION=4.9-2~tau1

usage() {
  sed -n 's/^# \(Usage:\|      \)/\1/p' "$0" >&2
  exit 2
}

# Writes the package's control file from template $1 for host $2, if any.
control() {
  sed -e "s/@VERSION@/${VERSION}/g" -e "s/@HOST@/${2:-}/g" \
    -e "s/@CHRONY@/${CHRONY_VERSION}/g" "$1" > "${root}/DEBIAN/control"
}

host() {
  local name=$1 source="${TOOLS}/hosts/$1"
  install -D -m 644 "${source}/tempcomp-filter.toml" "${root}${HOST_SETTINGS}"
  install -D -m 644 "${source}/tempcomp-filter.conf" "${root}${CHRONY_CONF}"
  control "${TOOLS}/deb/host/control" "${name}"
  printf '%s\n' "${HOST_SETTINGS}" "${CHRONY_CONF}" > "${root}/DEBIAN/conffiles"
  if [[ -e "${source}/tempcomp-filter.points" ]]; then
    install -D -m 644 "${source}/tempcomp-filter.points" "${root}${CHRONY_POINTS}"
    echo "${CHRONY_POINTS}" >> "${root}/DEBIAN/conffiles"
  fi
  local script
  for script in preinst postinst postrm; do
    sed "s/@HOST@/${name}/g" "${TOOLS}/deb/host/${script}" > "${root}/DEBIAN/${script}"
    chmod 755 "${root}/DEBIAN/${script}"
  done
}

tau() {
  local name=$1
  install -D -m 644 "${TOOLS}/hosts/${name}/tempcomp-tau.conf" "${root}${TAU_CONF}"
  control "${TOOLS}/deb/tau/control" "${name}"
  echo "${TAU_CONF}" > "${root}/DEBIAN/conffiles"
}

holdover() {
  install -D -m 755 "${TOOLS}/tempcomp-holdover.sh" \
    "${root}/usr/sbin/tempcomp-holdover"
  install -D -m 644 "${TOOLS}/tempcomp-holdover.service" \
    "${root}/lib/systemd/system/tempcomp-holdover.service"
  install -D -m 644 "${TOOLS}/tempcomp-holdover.timer" \
    "${root}/lib/systemd/system/tempcomp-holdover.timer"
  install -D -m 644 "${TOOLS}/tempcomp-holdover.conf" \
    "${root}${HOLDOVER_SETTINGS}"
  control "${TOOLS}/deb/holdover/control"
  echo "${HOLDOVER_SETTINGS}" > "${root}/DEBIAN/conffiles"
  install -m 755 "${TOOLS}/deb/holdover/postinst" \
    "${TOOLS}/deb/holdover/prerm" "${TOOLS}/deb/holdover/postrm" \
    "${root}/DEBIAN/"
}

main() {
  local name host_name="" build
  if [[ ${1:-} == --host && -n ${2:-} ]]; then
    host_name=$2
    name="tempcomp-filter-${host_name}"
    build=host
    shift 2
  elif [[ ${1:-} == --tau && -n ${2:-} ]]; then
    host_name=$2
    name="tempcomp-tau-${host_name}"
    build=tau
    shift 2
  elif [[ ${1:-} == --holdover ]]; then
    name=tempcomp-holdover
    build=holdover
    shift
  else
    usage
  fi
  local output=${1:-dist}
  # Global: the EXIT trap runs after main has returned.
  root=$(mktemp -d)
  trap 'rm -rf "${root}"' EXIT
  # mktemp's 0700 would be the package's "./".
  chmod 755 "${root}"
  install -d "${root}/DEBIAN"
  case "${build}" in
    host) host "${host_name}" ;;
    tau) tau "${host_name}" ;;
    holdover) holdover ;;
  esac
  install -D -m 644 "${TOOLS}/../LICENSE" "${root}/usr/share/doc/${name}/copyright"
  mkdir -p "${output}"
  dpkg-deb --root-owner-group --build "${root}" \
    "${output}/${name}_${VERSION}_all.deb"
}

main "$@"
