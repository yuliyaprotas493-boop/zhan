#!/bin/bash
set -eu
src=$1
kit=$2
shift 2
deps=/opt/codex/runtimes/codex-primary-runtime/dependencies
exec bwrap --die-with-parent --unshare-all --clearenv --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib64 /lib64 --symlink usr/bin /bin --ro-bind /etc/chromium.d /etc/chromium.d --ro-bind /etc/fonts /etc/fonts --ro-bind /etc/ld.so.cache /etc/ld.so.cache --ro-bind /etc/localtime /etc/localtime --ro-bind /etc/hosts /etc/hosts --ro-bind /etc/passwd /etc/passwd --ro-bind /etc/group /etc/group --proc /proc --dev /dev --tmpfs /tmp --tmpfs /home --setenv HOME /home --setenv LANG C.UTF-8 --setenv TMPDIR /tmp --ro-bind "$deps" "$deps" --setenv PATH "$deps/python/bin:$deps/node/bin:/usr/bin:/bin" --ro-bind "$src/run" /run --ro-bind "$kit" /kit --bind "$src/output" /out --chdir /run/docs/batch3/maintenance/ZM-02/acceptance -- "$@"
