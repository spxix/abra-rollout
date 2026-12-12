#!/bin/bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
cd "$here/../../../../.codex/worktrees/task-13-omni/AbraNext"
tmp=$(mktemp -d /tmp/task13-outer.XXXXXXXX)
trap 'rm -rf "$tmp"' EXIT
npm run typecheck >"$tmp/types" || { cat "$tmp/types"; exit 1; }
npm run lint >"$tmp/lint" || { cat "$tmp/lint"; exit 1; }
npm test >"$tmp/default" 2>&1 || { tail -50 "$tmp/default"; exit 1; }
mkdir "$tmp/tree" "$tmp/home"
cp "$(command -v node)" "$tmp/node"
cp -a packages tests acp package.json log.mts node_modules "$tmp/tree/"
chown -R 1001:1001 "$tmp/tree" "$tmp/home"
chmod 711 "$tmp"
chmod 755 "$tmp/node"
(cd "$tmp/tree" && setpriv --reuid=1001 --regid=1001 --clear-groups env -i HOME="$tmp/home" PATH="$tmp:/usr/bin:/bin" node --experimental-strip-types --test tests/general.test.ts) >"$tmp/guest" 2>&1 || { grep -E '✖|Error:' "$tmp/guest" | head -15; exit 1; }
python - "$tmp" "$here" <<'PY'
import hashlib,json,pathlib,re,subprocess,sys
tmp,out=map(pathlib.Path,sys.argv[1:])
def count(name):
 s=(tmp/name).read_text()
 assert re.search(r'fail 0\b',s)
 return int(re.search(r'pass (\d+)',s)[1])
tree=subprocess.check_output(['git','write-tree']).decode().strip()
assert not subprocess.check_output(['git','diff','--name-only'])
result=dict(tree=tree,typecheck=True,lint=True,default_and_general=count('default'),general_uid1001=count('guest'))
(out/('outer-'+tree[:12]+'.json')).write_text(json.dumps(result,indent=2)+'\n')
print(result)
PY
