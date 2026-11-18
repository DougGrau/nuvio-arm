#include <jni.h>
#include <wayland-client.h>
#include <wayland-egl.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GL/gl.h>
#include <algorithm>
#include <cstdio>
#include <cstring>
#include "../render/viewport.h"
#include "../render/fractional.h"

struct UiSurface {
    wl_display* display{};wl_surface* parent{};
    wl_event_queue* queue{};wl_registry* registry{};wl_compositor* compositor{};
    wl_subcompositor* sub{};wl_surface* child{};wl_subsurface* role{};
    wp_viewporter* viewporter{};wp_viewport* viewport{};
    wp_fractional_scale_manager_v1* scaleManager{};wp_fractional_scale_v1* scaleHint{};
    wl_egl_window* window{};EGLDisplay egl{};EGLSurface out{};EGLContext context{};
    EGLDisplay prevDisplay{};EGLSurface prevDraw{},prevRead{};EGLContext prevContext{};EGLenum prevApi{};
    int px=0,py=0,w=0,h=0,width=0,height=0,scale120=0;
    bool current=false;
    static void bind(void* d,wl_registry* r,uint32_t id,const char* n,uint32_t ver){
        auto& s=*static_cast<UiSurface*>(d);
        if(!strcmp(n,"wl_compositor"))s.compositor=(wl_compositor*)wl_registry_bind(r,id,&wl_compositor_interface,std::min(ver,4u));
        if(!strcmp(n,"wl_subcompositor"))s.sub=(wl_subcompositor*)wl_registry_bind(r,id,&wl_subcompositor_interface,1);
        if(!strcmp(n,"wp_viewporter"))s.viewporter=(wp_viewporter*)wl_registry_bind(r,id,&wp_viewporter_interface,1);
        if(!strcmp(n,"wp_fractional_scale_manager_v1"))s.scaleManager=(wp_fractional_scale_manager_v1*)wl_registry_bind(r,id,&wp_fractional_scale_manager_v1_interface,1);
    }
    bool init(wl_display* d,wl_surface* p,int x,int y,int lw,int lh,int dw,int dh){
        display=d;parent=p;queue=wl_display_create_queue(d);if(!queue)return false;
        auto* wrapper=(wl_display*)wl_proxy_create_wrapper(d);if(!wrapper)return false;
        wl_proxy_set_queue((wl_proxy*)wrapper,queue);registry=wl_display_get_registry(wrapper);wl_proxy_wrapper_destroy(wrapper);
        static const wl_registry_listener callbacks={bind,[](void*,wl_registry*,uint32_t){}};
        wl_registry_add_listener(registry,&callbacks,this);
        if(wl_display_roundtrip_queue(d,queue)<0||!compositor||!sub||!viewporter)return false;
        child=wl_compositor_create_surface(compositor);
        role=wl_subcompositor_get_subsurface(sub,child,p);wl_subsurface_set_desync(role);
        auto* empty=wl_compositor_create_region(compositor);wl_surface_set_input_region(child,empty);wl_region_destroy(empty);
        viewport=wp_viewporter_get_viewport(viewporter,child);
        if(scaleManager){
            scaleHint=wp_fractional_scale_manager_v1_get_fractional_scale(scaleManager,child);
            static const wp_fractional_scale_v1_listener l={[](void* data,wp_fractional_scale_v1*,uint32_t val){static_cast<UiSurface*>(data)->scale120=(int)val;}};
            wp_fractional_scale_v1_add_listener(scaleHint,&l,this);
        }
        resize(x,y,lw,lh,dw,dh,true);wl_surface_commit(child);wl_surface_commit(p);wl_display_flush(d);
        window=wl_egl_window_create(child,width,height);
        egl=eglGetPlatformDisplay(EGL_PLATFORM_WAYLAND_KHR,d,nullptr);
        if(!window||!egl||!eglInitialize(egl,nullptr,nullptr))return false;
        EGLenum old=eglQueryAPI();eglBindAPI(EGL_OPENGL_API);
        EGLint attr[]={EGL_SURFACE_TYPE,EGL_WINDOW_BIT,EGL_RENDERABLE_TYPE,EGL_OPENGL_BIT,EGL_RED_SIZE,8,EGL_GREEN_SIZE,8,EGL_BLUE_SIZE,8,EGL_ALPHA_SIZE,8,EGL_STENCIL_SIZE,8,EGL_NONE};
        EGLConfig cfg;EGLint n=0;
        if(eglChooseConfig(egl,attr,&cfg,1,&n)&&n){
            context=eglCreateContext(egl,cfg,EGL_NO_CONTEXT,nullptr);
            out=eglCreateWindowSurface(egl,cfg,(EGLNativeWindowType)window,nullptr);
        }
        eglBindAPI(old);return context&&out;
    }
    void resize(int x,int y,int lw,int lh,int dw,int dh,bool initial=false){
        wl_display_dispatch_queue_pending(display,queue);
        int bw=std::max(1,scale120?(lw*scale120+60)/120:dw);
        int bh=std::max(1,scale120?(lh*scale120+60)/120:dh);
        if(!initial&&bw==width&&bh==height&&x==px&&y==py&&lw==w&&lh==h)return;
        width=bw;height=bh;px=x;py=y;w=lw;h=lh;
        if(window)wl_egl_window_resize(window,bw,bh,0,0);
        wl_subsurface_set_position(role,x,y);wp_viewport_set_destination(viewport,lw,lh);
        if(!initial)wl_surface_commit(parent);
    }
    bool begin(){
        prevDisplay=eglGetCurrentDisplay();prevContext=eglGetCurrentContext();prevDraw=eglGetCurrentSurface(EGL_DRAW);prevRead=eglGetCurrentSurface(EGL_READ);prevApi=eglQueryAPI();
        eglBindAPI(EGL_OPENGL_API);
        if(!eglMakeCurrent(egl,out,out,context)){eglBindAPI(prevApi);return false;}
        eglSwapInterval(egl,0);current=true;return true;
    }
    void end(bool present){
        if(!current)return;
        if(present)eglSwapBuffers(egl,out);
        eglMakeCurrent(egl,EGL_NO_SURFACE,EGL_NO_SURFACE,EGL_NO_CONTEXT);
        eglBindAPI(prevApi);if(prevContext)eglMakeCurrent(prevDisplay,prevDraw,prevRead,prevContext);
        current=false;
    }
    ~UiSurface(){
        end(false);if(out)eglDestroySurface(egl,out);if(context)eglDestroyContext(egl,context);
        if(window)wl_egl_window_destroy(window);
        if(scaleHint)wp_fractional_scale_v1_destroy(scaleHint);if(scaleManager)wp_fractional_scale_manager_v1_destroy(scaleManager);
        if(viewport)wp_viewport_destroy(viewport);if(role)wl_subsurface_destroy(role);if(child)wl_surface_destroy(child);
        if(viewporter)wp_viewporter_destroy(viewporter);if(sub)wl_subcompositor_destroy(sub);if(compositor)wl_compositor_destroy(compositor);
        if(registry)wl_registry_destroy(registry);if(display)wl_display_flush(display);if(queue)wl_event_queue_destroy(queue);
    }
};
#define UI(n) Java_com_nuvio_app_desktop_HomeRenderer_##n
extern "C" JNIEXPORT jlong JNICALL UI(open)(JNIEnv*,jclass,jlong d,jlong p,jint x,jint y,jint w,jint h,jint dw,jint dh){
    auto* s=new UiSurface();if(s->init((wl_display*)d,(wl_surface*)p,x,y,w,h,dw,dh))return (jlong)s;delete s;return 0;
}
extern "C" JNIEXPORT jlong JNICALL UI(begin)(JNIEnv*,jclass,jlong id,jint x,jint y,jint w,jint h,jint dw,jint dh){
    auto* s=(UiSurface*)id;s->resize(x,y,w,h,dw,dh);return s->begin()?((jlong)s->width<<32)|(uint32_t)s->height:0;
}
extern "C" JNIEXPORT void JNICALL UI(end)(JNIEnv*,jclass,jlong id,jboolean present){((UiSurface*)id)->end(present);}
extern "C" JNIEXPORT void JNICALL UI(close)(JNIEnv*,jclass,jlong id){delete (UiSurface*)id;}
extern "C" JNIEXPORT jstring JNICALL UI(device)(JNIEnv* e,jclass){const char* name=(const char*)glGetString(GL_RENDERER);return e->NewStringUTF(name?name:"unknown");}
