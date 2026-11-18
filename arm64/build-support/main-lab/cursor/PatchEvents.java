import java.nio.file.*;
import java.util.zip.*;
import jdk.internal.org.objectweb.asm.*;
public class PatchEvents {
    public static void main(String[] a) throws Exception {
        String base="com/nuvio/app/features/player/desktop/", cls=base+"NativePlayerController", entry=cls+".class";
        try(ZipFile jar=new ZipFile(a[0])){
            ClassReader reader=new ClassReader(jar.getInputStream(jar.getEntry(entry)));
            ClassWriter writer=new ClassWriter(reader,ClassWriter.COMPUTE_MAXS);int[] hits={0};
            reader.accept(new ClassVisitor(Opcodes.ASM8,writer){
                public MethodVisitor visitMethod(int access,String n,String desc,String sig,String[] e){
                    var mv=super.visitMethod(access,n,desc,sig,e);
                    if(!n.equals("handlePlayerEvent")||!desc.equals("(Ljava/lang/String;D)V"))return mv;
                    hits[0]++;return new MethodVisitor(Opcodes.ASM8,mv){
                        public void visitCode(){super.visitCode();super.visitVarInsn(Opcodes.ALOAD,0);
                            super.visitFieldInsn(Opcodes.GETFIELD,cls,"host","L"+base+"NativePlayerHost;");
                            super.visitVarInsn(Opcodes.ALOAD,1);
                            super.visitMethodInsn(Opcodes.INVOKESTATIC,base+"WaylandPlayerHost","onControlEvent","(Ljava/awt/Component;Ljava/lang/String;)V",false);}
                    };
                }
            },0);
            if(hits[0]!=1)throw new IllegalStateException();Files.write(Path.of(a[1],entry),writer.toByteArray());
        }
    }
}
