"""Rebuild the two Home GPU artifacts from the desktop image's original Skiko JAR."""
import filecmp
import os
import shlex
import subprocess
import tempfile
import zipfile
from pathlib import Path

here = Path(__file__).resolve().parent
native = Path('lib/app/resources/native/linux/libnuvio_home.so')
home_class = 'com/nuvio/app/desktop/HomeRenderer.class'
factory_class = 'org/jetbrains/skiko/swing/SwingRendererKt.class'
asm_export = '--add-exports=java.base/jdk.internal.org.objectweb.asm=ALL-UNNAMED'


def build(source_image, output):
    app = source_image / 'lib/app'
    skiko, = app.glob('skiko-awt-[0-9]*.jar')
    with zipfile.ZipFile(skiko) as jar:
        if home_class in jar.namelist() or factory_class not in jar.namelist():
            raise ValueError('Expected the original Skiko Swing renderer factory in the source image')
    jdk_setting = os.environ.get('NUVIO_BUILD_JDK') or os.environ.get('JAVA_HOME')
    if not jdk_setting:
        raise ValueError('Set NUVIO_BUILD_JDK to the build JDK directory')
    jdk = Path(jdk_setting).resolve(strict=True)
    classes = output / 'classes'
    classes.mkdir()
    classpath = str(app / '*')
    subprocess.run([jdk/'bin/javac', '-proc:none', '--release', '17', '-cp', classpath, '-d', classes,
                    here/'src/com/nuvio/app/desktop/HomeRenderer.java'], check=True)
    subprocess.run([jdk/'bin/javac', asm_export, '-d', output, here/'Patch.java'], check=True)
    subprocess.run([jdk/'bin/java', asm_export, '-cp', os.pathsep.join((str(output), classpath)),
                    'Patch', skiko, classes], check=True)

    patched = output / skiko.name
    with zipfile.ZipFile(skiko) as source, zipfile.ZipFile(patched, 'w') as target:
        target.comment = source.comment
        for member in source.infolist():
            data = (classes / factory_class).read_bytes() if member.filename == factory_class else source.read(member)
            target.writestr(member, data)
        # Preserve the original local7 member metadata for byte-reproducible release JARs.
        extra = zipfile.ZipInfo(home_class, (2026, 11, 15, 7, 13, 38))
        extra.compress_type = zipfile.ZIP_DEFLATED
        target.writestr(extra, (classes / home_class).read_bytes())
    patched.chmod(0o664)

    render = here.parent / 'render'
    objects = []
    for protocol in ('viewport', 'fractional'):
        obj = output / f'{protocol}.o'
        subprocess.run(['cc', '-fPIC', '-c', render/f'{protocol}.c', '-o', obj], check=True)
        objects.append(obj)
    flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'wayland-egl',
                                                'wayland-client', 'egl', 'gl'], text=True))
    library = output / native.name
    subprocess.run(['c++', '-std=c++17', '-O2', '-fPIC', '-shared', '-I'+str(jdk/'include'),
                    '-I'+str(jdk/'include/linux'), here/'ui.cpp', *objects, '-o', library, *flags], check=True)
    library.chmod(0o775)
    return patched, library


def verify(source_image, tested_image):
    with tempfile.TemporaryDirectory() as scratch:
        patched, library = build(source_image, Path(scratch))
        for generated, shipped in ((patched, tested_image/'lib/app'/patched.name), (library, tested_image/native)):
            if not filecmp.cmp(generated, shipped, shallow=False):
                raise ValueError(f'Source build differs from {shipped}')
            if generated.stat().st_mode != shipped.stat().st_mode:
                raise ValueError(f'File mode differs from {shipped}')
            print('Rebuilt identical to', shipped)
