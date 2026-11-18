import jdk.internal.org.objectweb.asm.*;
import java.nio.file.*;
import java.util.jar.*;
public class RedirectHost {
 public static void main(String[] arg)throws Exception {
  String path="androidx/compose/ui/awt/ComposeWindowPanel.class";
  String parent="androidx/compose/ui/awt/RenderSettings";
  int[] count={0};
  try(JarFile jar=new JarFile(arg[0])) {
   ClassReader cr=new ClassReader(jar.getInputStream(jar.getJarEntry(path)));
   ClassWriter cw=new ClassWriter(cr,ClassWriter.COMPUTE_MAXS);
   cr.accept(new ClassVisitor(Opcodes.ASM8,cw) {
    public MethodVisitor visitMethod(int a,String n,String d,String s,String[] e) {
     MethodVisitor orig=super.visitMethod(a,n,d,s,e);if(!n.equals("<init>"))return orig;
     return new MethodVisitor(Opcodes.ASM8,orig) {
      public void visitTypeInsn(int op,String type){
       if(op==Opcodes.CHECKCAST && type.equals(parent)){
        ++count[0];
        super.visitMethodInsn(Opcodes.INVOKESTATIC,"com/nuvio/app/features/player/desktop/WaylandPlayerHost","selectRenderer","(Ljava/lang/Object;)Ljava/lang/Object;",false);
       }
       super.visitTypeInsn(op,type);
      }
     };
    }
   },0);
   if(count[0]!=1)throw new AssertionError(count[0]);
   Path out=Path.of(arg[1],path);Files.createDirectories(out.getParent());Files.write(out,cw.toByteArray());
  }
 }
}
