import jdk.internal.org.objectweb.asm.*;
import java.nio.file.*;
import java.util.jar.*;
public class RenderOnlyMain {
 public static void main(String[] arg)throws Exception {
  String path="com/nuvio/app/MainKt.class";
  int[] count={0,0};
  try(JarFile jar=new JarFile(arg[0])) {
   ClassReader reader=new ClassReader(jar.getInputStream(jar.getJarEntry(path)));
   ClassWriter writer=new ClassWriter(reader,ClassWriter.COMPUTE_MAXS);
   reader.accept(new ClassVisitor(Opcodes.ASM8,writer) {
    public MethodVisitor visitMethod(int a,String n,String d,String s,String[] e) {
     MethodVisitor original=super.visitMethod(a,n,d,s,e);
     if(!n.equals("main"))return original;
     return new MethodVisitor(Opcodes.ASM8,original) {
      public void visitMethodInsn(int op,String owner,String method,String desc,boolean iface){
        if(method.equals("initGtkEarly") && desc.equals("()Z")){
          count[0]++;super.visitMethodInsn(Opcodes.INVOKESTATIC,"com/nuvio/app/features/player/desktop/WaylandPlayerHost","initGtkEarly","(Lcom/nuvio/app/features/player/desktop/NativePlayerBridge;)Z",false);
        } else if(method.equals("preloadNativePlayerBridgeAsync") && desc.equals("()V")){
          count[1]++;super.visitMethodInsn(Opcodes.INVOKESTATIC,"com/nuvio/app/features/player/desktop/WaylandPlayerHost","preloadBridge","()V",false);
        } else super.visitMethodInsn(op,owner,method,desc,iface);
      }
     };
    }
   },0);
   if(count[0]!=1 || count[1]!=1)throw new AssertionError(java.util.Arrays.toString(count));
   Path out=Path.of(arg[1],path);Files.createDirectories(out.getParent());Files.write(out,writer.toByteArray());
  }
 }
}
