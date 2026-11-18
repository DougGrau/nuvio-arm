import java.nio.file.*;
import java.util.zip.*;
import jdk.internal.org.objectweb.asm.*;
public class PatchHost {
    public static void main(String[] a) throws Exception {
        String base="com/nuvio/app/features/player/desktop/";
        String entry=base+"NativePlayerHost.class";
        try(ZipFile jar=new ZipFile(a[0])) {
            ClassReader reader=new ClassReader(jar.getInputStream(jar.getEntry(entry)));
            ClassWriter writer=new ClassWriter(reader,ClassWriter.COMPUTE_MAXS);
            int[] hits={0};
            reader.accept(new ClassVisitor(Opcodes.ASM8,writer){
                public MethodVisitor visitMethod(int access,String n,String desc,String sig,String[] exceptions){
                    MethodVisitor target=super.visitMethod(access,n,desc,sig,exceptions);
                    if(!n.equals("setCursorVisible")||!desc.equals("(Z)V"))return target;
                    hits[0]++;
                    return new MethodVisitor(Opcodes.ASM8,target){
                        public void visitCode(){
                            super.visitCode();
                            Label stock=new Label();
                            super.visitMethodInsn(Opcodes.INVOKESTATIC,base+"WaylandPlayerHost","selected","()Z",false);
                            super.visitJumpInsn(Opcodes.IFEQ,stock);
                            super.visitVarInsn(Opcodes.ALOAD,0);super.visitVarInsn(Opcodes.ILOAD,1);
                            super.visitMethodInsn(Opcodes.INVOKESTATIC,base+"WaylandPlayerHost","setPointerVisible","(Ljava/awt/Component;Z)V",false);
                            super.visitInsn(Opcodes.RETURN);
                            super.visitLabel(stock);super.visitFrame(Opcodes.F_SAME,0,null,0,null);
                        }
                    };
                }
            },0);
            if(hits[0]!=1)throw new IllegalStateException("expected one cursor hook");
            Files.write(Path.of(a[1],entry),writer.toByteArray());
        }
    }
}
