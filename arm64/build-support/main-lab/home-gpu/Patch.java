import jdk.internal.org.objectweb.asm.*;
import java.nio.file.*;
import java.util.jar.*;
public class Patch{
 public static void main(String[] a)throws Exception{
  String name="org/jetbrains/skiko/swing/SwingRendererKt.class";
  try(JarFile j=new JarFile(a[0])){
   ClassReader r=new ClassReader(j.getInputStream(j.getJarEntry(name)));ClassWriter w=new ClassWriter(r,ClassWriter.COMPUTE_FRAMES);
   int[] count={0};
   r.accept(new ClassVisitor(Opcodes.ASM8,w){
    public MethodVisitor visitMethod(int access,String n,String d,String sig,String[] e){
     MethodVisitor old=super.visitMethod(access,n,d,sig,e);
     if(!n.equals("createSwingRenderer"))return old;count[0]++;
     return new MethodVisitor(Opcodes.ASM8,old){
      public void visitCode(){super.visitCode();for(int i=0;i<4;i++)super.visitVarInsn(Opcodes.ALOAD,i);
       super.visitMethodInsn(Opcodes.INVOKESTATIC,"com/nuvio/app/desktop/HomeRenderer","tryCreate",d,false);
       Label fallback=new Label();super.visitInsn(Opcodes.DUP);super.visitJumpInsn(Opcodes.IFNULL,fallback);super.visitInsn(Opcodes.ARETURN);super.visitLabel(fallback);super.visitInsn(Opcodes.POP);}
     };
    }
   },ClassReader.EXPAND_FRAMES);
   if(count[0]!=1)throw new Exception("renderer factory missing");
   Path p=Path.of(a[1],name);Files.createDirectories(p.getParent());Files.write(p,w.toByteArray());
  }
 }
}
