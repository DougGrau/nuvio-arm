import jdk.internal.org.objectweb.asm.*;
import java.nio.file.*;
import java.util.jar.*;
public class RedirectWindow {
 public static void main(String[] arg)throws Exception {
  String path="androidx/compose/ui/awt/ComposeWindow.class";
  String shim="com/nuvio/app/features/player/desktop/WaylandPlayerHost";
  int[] count={0};
  try(JarFile jar=new JarFile(arg[0])) {
   ClassReader reader=new ClassReader(jar.getInputStream(jar.getJarEntry(path)));
   ClassWriter writer=new ClassWriter(reader,ClassWriter.COMPUTE_MAXS | ClassWriter.COMPUTE_FRAMES);
   reader.accept(new ClassVisitor(Opcodes.ASM8,writer) {
    public MethodVisitor visitMethod(int a,String n,String d,String s,String[] e) {
     MethodVisitor original=super.visitMethod(a,n,d,s,e);
     if(!n.equals("getPlacement") && !n.equals("setPlacement"))return original;
     return new MethodVisitor(Opcodes.ASM8,original) {
      public void visitCode() {
        super.visitCode();++count[0];
        String placement="androidx/compose/ui/window/WindowPlacement";
        Label stock=new Label();super.visitVarInsn(Opcodes.ALOAD,0);
        if(n.equals("getPlacement")){
         super.visitMethodInsn(Opcodes.INVOKESTATIC,shim,"isWindowFullscreen","(Ljava/awt/Window;)Z",false);
         super.visitJumpInsn(Opcodes.IFEQ,stock);
         super.visitFieldInsn(Opcodes.GETSTATIC,placement,"Fullscreen","L"+placement+";");
         super.visitInsn(Opcodes.ARETURN);
        } else {
         super.visitVarInsn(Opcodes.ALOAD,1);
         super.visitMethodInsn(Opcodes.INVOKESTATIC,shim,"applyWindowPlacement","(Ljava/awt/Window;L"+placement+";)Z",false);
         super.visitJumpInsn(Opcodes.IFEQ,stock);
         super.visitInsn(Opcodes.RETURN);
        }
        super.visitLabel(stock);
      }
     };
    }
   },ClassReader.EXPAND_FRAMES);
   if(count[0]!=2)throw new AssertionError(count[0]);
   Path out=Path.of(arg[1],path);Files.createDirectories(out.getParent());Files.write(out,writer.toByteArray());
  }
 }
}
