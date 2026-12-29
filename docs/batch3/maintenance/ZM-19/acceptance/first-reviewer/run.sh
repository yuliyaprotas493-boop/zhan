#!/bin/bash
set -eu
umask 077
export TMPDIR=$PWD/private HOME=$PWD/private PYTHONPATH=$PWD/private
exec nice -n 12 python3 -B /opt/zhan-history/site-09/childwatch.py python3 -B "$@"
