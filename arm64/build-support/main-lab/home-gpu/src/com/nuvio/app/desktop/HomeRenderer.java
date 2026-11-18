package com.nuvio.app.desktop;
import java.awt.Component;
import java.awt.Graphics2D;
import java.awt.Point;
import java.awt.Window;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.nio.file.Path;
import javax.swing.SwingUtilities;
import org.jetbrains.skia.*;
import org.jetbrains.skiko.*;
import org.jetbrains.skiko.swing.*;

public final class HomeRenderer implements SwingRenderer {
    private final SkikoRenderDelegate delegate;
    private final Component layer;
    private final SwingRenderer fallback;
    private static Field peer;
    private static Method lock,unlock,displayInstance,displayPtr,surface,surfacePtr,position,size;
    private static boolean loaded;
    private long handle,parent;
    private DirectContext context;
    private Surface target;
    private BackendRenderTarget framebuffer;
    private int width,height,stencil;
    private boolean failed;

    private static native long open(long display,long parent,int x,int y,int w,int h,int dw,int dh);
    private static native long begin(long handle,int x,int y,int w,int h,int dw,int dh);
    private static native void end(long handle,boolean present);
    private static native void close(long handle);
    private static native String device();

    public static SwingRenderer tryCreate(SwingLayerProperties p,SkikoRenderDelegate delegate,GraphicsApi api,SkiaLayerAnalytics analytics){
        if(api!=GraphicsApi.OPENGL||!"WLToolkit".equals(System.getProperty("awt.toolkit.name")))return null;
        try{
            if(!loaded){
                Class<?> toolkit=Class.forName("sun.awt.SunToolkit"),display=Class.forName("sun.awt.wl.WLDisplay"),wlpeer=Class.forName("sun.awt.wl.WLComponentPeer"),wlsurface=Class.forName("sun.awt.wl.WLSurface");
                peer=Component.class.getDeclaredField("peer");peer.setAccessible(true);
                lock=toolkit.getMethod("awtLock");unlock=toolkit.getMethod("awtUnlock");
                displayInstance=display.getMethod("getInstance");displayPtr=display.getMethod("getDisplayPtr");
                surface=wlpeer.getMethod("getSurface");surfacePtr=wlsurface.getMethod("getWlSurfacePtr");
                position=wlpeer.getMethod("javaUnitsToSurfaceUnits",int.class);size=wlpeer.getMethod("javaUnitsToSurfaceSize",int.class);
                System.load(Path.of(System.getProperty("compose.application.resources.dir"),"native","linux","libnuvio_home.so").toString());
                loaded=true;
            }
            Field outer=p.getClass().getDeclaredField("this$0");outer.setAccessible(true);
            return new HomeRenderer((Component)outer.get(p),p,delegate,analytics);
        }catch(Exception|LinkageError ex){System.err.println("[nuvio-home] GPU initialization unavailable: "+ex);return null;}
    }
    private HomeRenderer(Component layer,SwingLayerProperties p,SkikoRenderDelegate delegate,SkiaLayerAnalytics a){
        this.layer=layer;this.delegate=delegate;fallback=new SoftwareSwingRenderer(p,delegate,a);
    }
    private void releaseBuffers(){
        if(target!=null){target.close();target=null;}
        if(framebuffer!=null){framebuffer.close();framebuffer=null;}
    }
    private void release(){
        if(context!=null){context.abandon();releaseBuffers();context.close();context=null;}
        if(handle!=0){close(handle);handle=0;parent=0;}
    }
    @Override public void dispose(){release();fallback.dispose();}
    @Override public void redraw(Graphics2D g){
        if(failed){fallback.redraw(g);return;}
        Window win=SwingUtilities.getWindowAncestor(layer);
        if(win==null||!win.isShowing()||layer.getWidth()<1||layer.getHeight()<1){fallback.redraw(g);return;}
        Point point=SwingUtilities.convertPoint(layer,0,0,win);
        double scale=layer.getGraphicsConfiguration().getDefaultTransform().getScaleX();
        int dw=(int)Math.round(layer.getWidth()*scale),dh=(int)Math.round(layer.getHeight()*scale);
        long dimensions;boolean bound=false;
        try{
            lock.invoke(null);
            try{
                Object windowPeer=peer.get(win);
                Object root=windowPeer==null?null:surface.invoke(windowPeer);
                long next=root==null?0:(long)surfacePtr.invoke(root);
                if(parent!=next)release();
                if(next==0){fallback.redraw(g);return;}
                int x=(int)position.invoke(windowPeer,point.x),y=(int)position.invoke(windowPeer,point.y);
                int w=(int)size.invoke(windowPeer,layer.getWidth()),h=(int)size.invoke(windowPeer,layer.getHeight());
                if(handle==0){handle=open((long)displayPtr.invoke(displayInstance.invoke(null)),next,x,y,w,h,dw,dh);parent=next;}
                if(handle==0)throw new IllegalStateException("No EGL window surface");
                dimensions=begin(handle,x,y,w,h,dw,dh);bound=dimensions!=0;
                if(!bound)throw new IllegalStateException("Could not bind EGL context");
            }finally{unlock.invoke(null);}
            if(context==null){
                context=DirectContext.Companion.makeGL();context.setResourceCacheLimit(96L*1024*1024);
                System.err.println("[nuvio-home] Skia EGL: "+device());
            }
            int nextWidth=(int)(dimensions>>>32),nextHeight=(int)dimensions;
            if(target==null||width!=nextWidth||height!=nextHeight){
                releaseBuffers();width=nextWidth;height=nextHeight;
                framebuffer=BackendRenderTarget.Companion.makeGL(width,height,0,8,0,FramebufferFormat.GR_GL_RGBA8);
                target=Surface.Companion.makeFromBackendRenderTarget(context,framebuffer,SurfaceOrigin.BOTTOM_LEFT,SurfaceColorFormat.RGBA_8888,ColorSpace.Companion.getSRGB(),new SurfaceProps());
                if(target==null)throw new IllegalStateException("Skia framebuffer unsupported");
            }
            org.jetbrains.skia.Canvas canvas=target.getCanvas();
            canvas.clear(0);canvas.save();
            try{canvas.scale((float)width/dw,(float)height/dh);delegate.onRender(canvas,dw,dh,System.nanoTime());}finally{canvas.restore();}
            target.flushAndSubmit(false);
            end(handle,true);bound=false;
        }catch(Exception|LinkageError ex){
            if(bound)end(handle,false);
            release();failed=true;System.err.println("[nuvio-home] Using raster after GPU error: "+ex);
            fallback.redraw(g);
        }
    }
}
