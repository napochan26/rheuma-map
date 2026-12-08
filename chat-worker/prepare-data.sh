#!/bin/sh
# サイトの公開データを Worker に同梱するためにコピーする（公開前に毎回実行）
set -e
cd "$(dirname "$0")"
mkdir -p data
cp ../map.json ../stations.json data/
