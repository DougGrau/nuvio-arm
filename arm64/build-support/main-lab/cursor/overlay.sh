#!/bin/bash
# Apply the cursor fix to an already assembled STAGING tree; preserve unrelated jar content.
set -eu
base=$(realpath "$1")
here=$(dirname "$(realpath "$0")")
canonical=$(realpath -m "$HOME/.local/opt/nuvio-desktop-arm64/0.1.36-alpha")
if [[ "$base" == "$canonical" || ! -x "$base/bin/nuvio-iris" ]]; then
 echo "Pass a staged Nuvio image." >&2; exit 2
fi
jdk_home=${NUVIO_BUILD_JDK:-${JAVA_HOME:-}}
if [[ ! -x "$jdk_home/bin/javac" ]]; then
 echo 'Set NUVIO_BUILD_JDK to the build JDK directory.' >&2; exit 2
fi
jdk="$jdk_home/bin"
jar=("$base"/lib/app/composeApp-desktop-*.jar)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/classes"
"$jdk/javac" -cp "$base/lib/app/*" -d "$tmp/classes" "$here"/src/*.java
"$jdk/javac" --add-exports=java.base/jdk.internal.org.objectweb.asm=ALL-UNNAMED -d "$tmp" "$here/PatchHost.java" "$here/PatchEvents.java"
for patch in PatchHost PatchEvents; do
 "$jdk/java" --add-exports=java.base/jdk.internal.org.objectweb.asm=ALL-UNNAMED -cp "$tmp" "$patch" "${jar[0]}" "$tmp/classes"
done
python3 - "${jar[0]}" "$tmp/classes" "${2:-}" <<'PY'
from pathlib import Path
import hashlib,json,os,sys,tempfile,zipfile
jar,classes=map(Path, sys.argv[1:3])
receipt=Path(sys.argv[3]) if sys.argv[3] else None
with tempfile.NamedTemporaryFile(dir=jar.parent,prefix='.cursor.',delete=False) as f:
 out=Path(f.name)
try:
 payload={p.relative_to(classes).as_posix():p for p in classes.rglob('*.class')}
 hashes={name:hashlib.sha256(p.read_bytes()).hexdigest() for name,p in payload.items()}
 if len(hashes)!=7: raise RuntimeError('Expected exactly seven cursor classes')
 with zipfile.ZipFile(jar) as z,zipfile.ZipFile(out,'w') as wz:
  for info in z.infolist():
   wz.writestr(info,payload.pop(info.filename).read_bytes() if info.filename in payload else z.read(info))
  for n,p in payload.items():wz.write(p,n,compress_type=zipfile.ZIP_DEFLATED)
 with zipfile.ZipFile(out) as checked:
  for name,digest in hashes.items():
   if hashlib.sha256(checked.read(name)).hexdigest()!=digest: raise RuntimeError(name)
 os.chmod(out, jar.stat().st_mode & 0o777);os.replace(out,jar)
 if receipt:
  with tempfile.NamedTemporaryFile(mode='w',dir=receipt.parent,prefix='.cursor-receipt.',delete=False) as f:
   json.dump({'classes':hashes},f,indent=2,sort_keys=True);f.write('\n')
   receipt_tmp=Path(f.name)
  os.replace(receipt_tmp,receipt)
finally:
 out.unlink(missing_ok=True)
PY
