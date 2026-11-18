#include "video.h"
#include "color.h"
#include "viewport.h"
#include "fractional.h"
#include "presentation.h"
#include <map>
#include <wayland-egl.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GL/gl.h>
#include <mpv/render_gl.h>
#include <algorithm>
#include <atomic>
#include <cmath>
#include <condition_variable>
#include <cstdio>
#include <cstring>
#include <mutex>
#include <thread>
#include <climits>
#include <fcntl.h>
#include <sys/mman.h>
#include <unistd.h>

namespace {
// The host mutex serializes the HUD queue, including buffer-release callbacks.
// AWT reads the shared display connection. HUD updates only dispatch this queue.
struct ShmHud {
    using Result = InlineVideo::OverlayResult;
    struct Buffer {
        wl_buffer* proxy = nullptr;
        uint32_t* data = nullptr;
        int width = 0, height = 0;
        bool busy = false;
        void reset() {
            if (proxy) wl_buffer_destroy(proxy);
            if (data) munmap(data, size_t(width) * height * 4);
            proxy = nullptr; data = nullptr;
        }
        ~Buffer() { reset(); }
        bool allocate(wl_shm* shm, wl_event_queue* queue, int w, int h) {
            reset();
            int bytes = w * h * 4;
            int fd = memfd_create("nuvio-hud", MFD_CLOEXEC);
            if (fd < 0) return false;
            void* map = MAP_FAILED;
            if (posix_fallocate(fd, 0, bytes) == 0)
                map = mmap(nullptr, bytes, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
            if (map != MAP_FAILED) {
                width = w; height = h; data = static_cast<uint32_t*>(map);
                auto* pool = wl_shm_create_pool(shm, fd, bytes);
                if (pool) {
                    wl_proxy_set_queue(reinterpret_cast<wl_proxy*>(pool), queue);
                    proxy = wl_shm_pool_create_buffer(pool, 0, w, h, w*4, WL_SHM_FORMAT_ARGB8888);
                    wl_shm_pool_destroy(pool);
                }
            }
            close(fd);
            if (!proxy) return false;
            static const wl_buffer_listener listener = {
                [](void* data, wl_buffer*) { static_cast<Buffer*>(data)->busy = false; }
            };
            wl_buffer_add_listener(proxy, &listener, this);
            return true;
        }
    } buffers[3];
    Buffer* front = nullptr;
    wl_display* display;
    wl_shm* shm;
    wl_event_queue* queue;
    wl_surface* surface = nullptr;
    wl_subsurface* role = nullptr;
    wp_viewport* viewport = nullptr;

    ShmHud(wl_display* d, wl_shm* s) : display(d), shm(s), queue(wl_display_create_queue(d)) {}
    bool attach(wl_compositor* compositor, wl_subcompositor* sub, wp_viewporter* vp,
                wl_surface* video, wl_region* empty, VideoGeometry g) {
        if (!queue || !(surface = wl_compositor_create_surface(compositor))) return false;
        wl_proxy_set_queue(reinterpret_cast<wl_proxy*>(surface), queue);
        role = wl_subcompositor_get_subsurface(sub, surface, video);
        viewport = wp_viewporter_get_viewport(vp, surface);
        if (!role || !viewport) return false;
        wl_subsurface_set_desync(role);
        wl_subsurface_place_above(role, video);
        wl_surface_set_input_region(surface, empty);
        resize(g);
        return true;
    }
    ~ShmHud() {
        for (auto& b : buffers) b.reset();
        if (viewport) wp_viewport_destroy(viewport);
        if (role) wl_subsurface_destroy(role);
        if (surface) wl_surface_destroy(surface);
        if (queue) wl_event_queue_destroy(queue);
    }
    void resize(VideoGeometry g) {
        wp_viewport_set_destination(viewport, std::max(1,g.width), std::max(1,g.height));
        wl_surface_commit(surface);
    }
    Result draw(const unsigned char* pixels, int w, int h, int stride) {
        if (wl_display_dispatch_queue_pending(display, queue) < 0) return Result::unavailable;
        if (!pixels) {
            if (!front) return Result::unchanged;
            wl_surface_attach(surface, nullptr, 0, 0);
            wl_surface_commit(surface);
            wl_display_flush(display);
            front = nullptr;
            return Result::submitted;
        }
        if (w <= 0 || h <= 0 || int64_t(w)*h > INT_MAX/4 || stride < w*4) return Result::unavailable;
        int left = 0, top = 0, right = w, bottom = h;
        if (front && front->width == w && front->height == h) {
            left = w; right = 0; top = h; bottom = 0;
            for (int y = 0; y < h; ++y) {
                const auto* row = reinterpret_cast<const uint32_t*>(pixels + size_t(y)*stride);
                const auto* old = front->data + size_t(y)*w;
                if (!memcmp(row, old, size_t(w)*4)) continue;
                top = std::min(top, y); bottom = y+1;
                int x = 0;
                while (x < left && row[x] == old[x]) ++x;
                left = x;
                x = w;
                while (x > right && row[x-1] == old[x-1]) --x;
                right = x;
            }
            if (!bottom) return Result::unchanged;
        }
        Buffer* next = nullptr;
        for (auto& b : buffers) {
            if (b.busy) continue;
            // A failed resize allocation must leave the current image intact.
            if (&b == front && (b.width != w || b.height != h)) continue;
            next = &b;
            if (b.proxy && b.width == w && b.height == h) break;
        }
        if (!next) return Result::retry;
        if ((!next->proxy || next->width != w || next->height != h) &&
            !next->allocate(shm, queue, w, h)) return Result::unavailable;
        if (stride == w*4) memcpy(next->data, pixels, size_t(stride)*h);
        else for (int y = 0; y < h; ++y)
            memcpy(next->data + size_t(y)*w, pixels + size_t(y)*stride, size_t(w)*4);
        next->busy = true;
        front = next;
        wl_surface_attach(surface, next->proxy, 0, 0);
        if (wl_surface_get_version(surface) >= WL_SURFACE_DAMAGE_BUFFER_SINCE_VERSION)
            wl_surface_damage_buffer(surface, left, top, right-left, bottom-top);
        else wl_surface_damage(surface, 0, 0, INT_MAX, INT_MAX);
        wl_surface_commit(surface);
        wl_display_flush(display);
        return Result::submitted;
    }
};
}

struct InlineVideo::Impl {
    wl_display* display=nullptr;
    wl_event_queue* queue=nullptr;
    wl_registry* registry=nullptr;
    wl_compositor* compositor=nullptr;
    wl_subcompositor* sub=nullptr;
    wl_shm* shm=nullptr;
    std::unique_ptr<ShmHud> hud;
    wl_surface* child=nullptr;
    wl_subsurface* role=nullptr;
    wp_viewporter* viewporter=nullptr;
    wp_viewport* viewport=nullptr;
    wp_color_manager_v1* colors=nullptr;
    wp_color_management_surface_v1* surfaceColor=nullptr;
    wp_image_description_v1* image=nullptr;
    wp_presentation* presentation=nullptr;
    wp_fractional_scale_manager_v1* scaleManager=nullptr;
    wp_fractional_scale_v1* scaleHint=nullptr;
    struct DecodedFrame { unsigned pending=0;bool visible=false,closed=false,unknown=false,counted=false; };
    std::map<struct wp_presentation_feedback*,std::shared_ptr<DecodedFrame>> pending;
    std::shared_ptr<DecodedFrame> current;
    std::atomic<unsigned> videoDisplayed{0},videoMissed{0},videoUnmeasured{0};
    std::atomic<unsigned> presentedFrames{0},discardedFrames{0},unmeasured{0},preferredScale{0};
    std::atomic<int> bufferWidth{0},bufferHeight{0};
    bool param=false,pq=false,bt=false,ready=false;
    std::atomic<bool> hdr{false},shownHdr{false},shown{false},halt{false},dirty{false},notified{true};
    std::mutex sync;
    std::condition_variable startup, wake;
    bool initialized=false,ok=false;
    VideoGeometry geom{};
    std::thread thread;
    EGLDisplay egl=EGL_NO_DISPLAY;
    EGLContext context=EGL_NO_CONTEXT;
    EGLSurface out=EGL_NO_SURFACE;
    wl_egl_window* native=nullptr;
    mpv_render_context* render=nullptr;
    int w=1,h=1,bits=0;

    static void global(void* data,wl_registry* reg,uint32_t name,const char* iface,uint32_t ver){
        auto& s=*static_cast<Impl*>(data);
        if(!strcmp(iface,"wl_compositor")) s.compositor=(wl_compositor*)wl_registry_bind(reg,name,&wl_compositor_interface,std::min(ver,4u));
        if(!strcmp(iface,"wl_subcompositor")) s.sub=(wl_subcompositor*)wl_registry_bind(reg,name,&wl_subcompositor_interface,1);
        if(!strcmp(iface,"wl_shm")) s.shm=(wl_shm*)wl_registry_bind(reg,name,&wl_shm_interface,1);
        if(!strcmp(iface,"wp_viewporter")) s.viewporter=(wp_viewporter*)wl_registry_bind(reg,name,&wp_viewporter_interface,1);
        if(!strcmp(iface,"wp_fractional_scale_manager_v1"))
            s.scaleManager=(wp_fractional_scale_manager_v1*)wl_registry_bind(reg,name,&wp_fractional_scale_manager_v1_interface,1);
        if(!strcmp(iface,"wp_presentation")){
            s.presentation=(wp_presentation*)wl_registry_bind(reg,name,&wp_presentation_interface,1);
            static const wp_presentation_listener listener={[](void*,wp_presentation*,uint32_t){}};
            wp_presentation_add_listener(s.presentation,&listener,&s);
        }
        if(!strcmp(iface,"wp_color_manager_v1")){
            static const wp_color_manager_v1_listener caps={
                [](void*,wp_color_manager_v1*,uint32_t){},
                [](void* d,wp_color_manager_v1*,uint32_t v){static_cast<Impl*>(d)->param |= v==WP_COLOR_MANAGER_V1_FEATURE_PARAMETRIC;},
                [](void* d,wp_color_manager_v1*,uint32_t v){static_cast<Impl*>(d)->pq |= v==WP_COLOR_MANAGER_V1_TRANSFER_FUNCTION_ST2084_PQ;},
                [](void* d,wp_color_manager_v1*,uint32_t v){static_cast<Impl*>(d)->bt |= v==WP_COLOR_MANAGER_V1_PRIMARIES_BT2020;},
                [](void*,wp_color_manager_v1*){}
            };
            s.colors=(wp_color_manager_v1*)wl_registry_bind(reg,name,&wp_color_manager_v1_interface,1);
            wp_color_manager_v1_add_listener(s.colors,&caps,data);
        }
    }
    bool attach(wl_display* d,wl_surface* parent,VideoGeometry g){
        display=d;geom=g;
        queue=wl_display_create_queue(d);
        if(!queue)return false;
        auto* wrapper=(wl_display*)wl_proxy_create_wrapper(d);
        if(!wrapper)return false;
        wl_proxy_set_queue((wl_proxy*)wrapper,queue);
        registry=wl_display_get_registry(wrapper);wl_proxy_wrapper_destroy(wrapper);
        static const wl_registry_listener listener={global,[](void*,wl_registry*,uint32_t){}};
        wl_registry_add_listener(registry,&listener,this);
        if(wl_display_roundtrip_queue(d,queue)<0 || wl_display_roundtrip_queue(d,queue)<0 || !compositor || !sub || !viewporter)return false;
        child=wl_compositor_create_surface(compositor);
        role=wl_subcompositor_get_subsurface(sub,child,parent);
        wl_subsurface_set_desync(role);
        wl_subsurface_set_position(role,g.x,g.y);
        viewport=wp_viewporter_get_viewport(viewporter,child);
        if(scaleManager){
            scaleHint=wp_fractional_scale_manager_v1_get_fractional_scale(scaleManager,child);
            static const wp_fractional_scale_v1_listener l={
                [](void* data,wp_fractional_scale_v1*,uint32_t scale){
                    auto& s=*static_cast<Impl*>(data);if(scale && s.preferredScale.exchange(scale)!=scale){s.dirty=true;s.wake.notify_one();}
                }};
            wp_fractional_scale_v1_add_listener(scaleHint,&l,this);
        }
        auto* empty=wl_compositor_create_region(compositor);
        wl_surface_set_input_region(child,empty);
        if(shm){
            hud=std::make_unique<ShmHud>(d,shm);
            if(!hud->attach(compositor,sub,viewporter,child,empty,g))hud.reset();
        }
        wl_region_destroy(empty);
        if(colors&&param&&bt&&pq){
            surfaceColor=wp_color_manager_v1_get_surface(colors,child);
            auto* creator=wp_color_manager_v1_create_parametric_creator(colors);
            wp_image_description_creator_params_v1_set_primaries_named(creator,WP_COLOR_MANAGER_V1_PRIMARIES_BT2020);
            wp_image_description_creator_params_v1_set_tf_named(creator,WP_COLOR_MANAGER_V1_TRANSFER_FUNCTION_ST2084_PQ);
            image=wp_image_description_creator_params_v1_create(creator);
            static const wp_image_description_v1_listener description={
                [](void*,wp_image_description_v1*,uint32_t,const char*){},
                [](void* d,wp_image_description_v1*,uint32_t){static_cast<Impl*>(d)->ready=true;},nullptr};
            wp_image_description_v1_add_listener(image,&description,this);
            if(wl_display_roundtrip_queue(d,queue)<0)return false;
        }
        // Wayland applies a new child's stacking and position on a parent commit.
        // The AWT window may remain completely still throughout movie playback.
        wl_surface_commit(child);
        wl_surface_commit(parent);
        wl_display_flush(d);
        return true;
    }
    ~Impl(){
        hud.reset();
        if(shm)wl_shm_destroy(shm);
        clearFeedback();
        if(presentation)wp_presentation_destroy(presentation);
        if(scaleHint)wp_fractional_scale_v1_destroy(scaleHint);
        if(scaleManager)wp_fractional_scale_manager_v1_destroy(scaleManager);
        if(image)wp_image_description_v1_destroy(image);
        if(surfaceColor)wp_color_management_surface_v1_destroy(surfaceColor);
        if(viewport)wp_viewport_destroy(viewport);
        if(role)wl_subsurface_destroy(role);
        if(child)wl_surface_destroy(child);
        if(colors)wp_color_manager_v1_destroy(colors);
        if(viewporter)wp_viewporter_destroy(viewporter);
        if(sub)wl_subcompositor_destroy(sub);
        if(compositor)wl_compositor_destroy(compositor);
        if(registry)wl_registry_destroy(registry);
        if(display)wl_display_flush(display);
        if(queue)wl_event_queue_destroy(queue);
    }
    VideoGeometry geometry(){std::lock_guard<std::mutex> lock(sync);return geom;}
    void size(){
        const auto g=geometry();
        const unsigned fractional=preferredScale.load();
        const double scale=fractional ? fractional/120.0 : g.scale;
        w=std::max(1,(int)std::lround(g.width*scale));h=std::max(1,(int)std::lround(g.height*scale));
        bufferWidth=w;bufferHeight=h;
        wp_viewport_set_destination(viewport,std::max(1,g.width),std::max(1,g.height));
        if(native)wl_egl_window_resize(native,w,h,0,0);
    }
    static void* getGl(void*,const char* name){return (void*)eglGetProcAddress(name);}
    bool init(mpv_handle* m){
        size();
        native=wl_egl_window_create(child,w,h);
        egl=eglGetPlatformDisplay(EGL_PLATFORM_WAYLAND_KHR,display,nullptr);
        if(!native||!egl||!eglInitialize(egl,nullptr,nullptr)||!eglBindAPI(EGL_OPENGL_API))return false;
        EGLConfig cfg{};EGLint n=0;
        for(int b:{10,8}){
            EGLint attr[]={EGL_SURFACE_TYPE,EGL_WINDOW_BIT,EGL_RENDERABLE_TYPE,EGL_OPENGL_BIT,EGL_RED_SIZE,b,EGL_GREEN_SIZE,b,EGL_BLUE_SIZE,b,EGL_NONE};
            if(eglChooseConfig(egl,attr,&cfg,1,&n)&&n){bits=b;break;}
        }
        if(!bits)return false;
        context=eglCreateContext(egl,cfg,EGL_NO_CONTEXT,nullptr);
        out=eglCreateWindowSurface(egl,cfg,(EGLNativeWindowType)native,nullptr);
        if(!context||!out||!eglMakeCurrent(egl,out,out,context))return false;
        eglSwapInterval(egl,0);
        mpv_opengl_init_params gl{getGl,nullptr};
        mpv_render_param params[]={{MPV_RENDER_PARAM_API_TYPE,(void*)MPV_RENDER_API_TYPE_OPENGL},{MPV_RENDER_PARAM_OPENGL_INIT_PARAMS,&gl},{MPV_RENDER_PARAM_INVALID,nullptr}};
        if(mpv_render_context_create(&render,m,params)<0)return false;
        mpv_render_context_set_update_callback(render,[](void* d){auto* s=static_cast<Impl*>(d);s->notified=true;s->wake.notify_one();},this);
        return true;
    }
    void finalize(const std::shared_ptr<DecodedFrame>& f){
        if(!f || !f->closed || f->pending || f->counted)return;
        f->counted=true;
        if(f->visible)videoDisplayed++;
        else if(f->unknown)videoUnmeasured++;
        else videoMissed++;
    }
    void closeFrame(){
        if(current){current->closed=true;finalize(current);}
        current.reset();
    }
    void clearFeedback(){
        for(auto& item:pending){
            if(auto g=item.second){g->unknown=true;g->pending--;finalize(g);}
            wp_presentation_feedback_destroy(item.first);
        }
        pending.clear();closeFrame();
    }
    void acknowledge(struct wp_presentation_feedback* f,bool displayed){
        if(displayed)presentedFrames++;else discardedFrames++;
        auto it=pending.find(f);
        if(it!=pending.end()){
            if(auto group=it->second){group->visible |= displayed;group->pending--;finalize(group);}
            pending.erase(it);
        }
        wp_presentation_feedback_destroy(f);
    }
    void recordFeedback(bool newVideo){
        if(!presentation)return;
        if(newVideo){closeFrame();current=std::make_shared<DecodedFrame>();}
        if(pending.size()>=16){unmeasured++;if(current)current->unknown=true;return;}
        auto* f=wp_presentation_feedback(presentation,child);
        static const struct wp_presentation_feedback_listener l={
            [](void*,struct wp_presentation_feedback*,wl_output*){},
            [](void* data,struct wp_presentation_feedback* f,uint32_t,uint32_t,uint32_t,uint32_t,uint32_t,uint32_t,uint32_t){
                static_cast<Impl*>(data)->acknowledge(f,true);
            },
            [](void* data,struct wp_presentation_feedback* f){static_cast<Impl*>(data)->acknowledge(f,false);}};
        pending.emplace(f,current);if(current)current->pending++;
        wp_presentation_feedback_add_listener(f,&l,this);
    }
    void run(mpv_handle* m){
        bool success=init(m);
        {std::lock_guard<std::mutex> lock(sync);initialized=true;ok=success;}
        startup.notify_one();
        bool lastHdr=false;
        while(success && !halt){
            {std::unique_lock<std::mutex> lock(sync);wake.wait_for(lock,std::chrono::milliseconds(70),[&]{return halt.load()||dirty.load()||notified.load();});}
            if(halt)break;
            if(wl_display_dispatch_queue_pending(display,queue)<0)break;
            notified=false;
            bool force=dirty.exchange(false);
            if(force)size();
            const bool next=hdr.load()&&ready&&bits>=10;
            if(next!=lastHdr){
                if(next)wp_color_management_surface_v1_set_image_description(surfaceColor,image,WP_COLOR_MANAGER_V1_RENDER_INTENT_PERCEPTUAL);
                else wp_color_management_surface_v1_unset_image_description(surfaceColor);
                force=true; lastHdr=next;
            }
            if(!(mpv_render_context_update(render)&MPV_RENDER_UPDATE_FRAME)&&!force)continue;
            mpv_opengl_fbo fbo{0,w,h,bits==10?GL_RGB10_A2:GL_RGBA8};int flip=1, depth=bits,wait=1;
            mpv_render_param frame[]={{MPV_RENDER_PARAM_OPENGL_FBO,&fbo},{MPV_RENDER_PARAM_FLIP_Y,&flip},{MPV_RENDER_PARAM_DEPTH,&depth},{MPV_RENDER_PARAM_BLOCK_FOR_TARGET_TIME,&wait},{MPV_RENDER_PARAM_INVALID,nullptr}};
            mpv_render_frame_info info{};
            const auto got=mpv_render_context_get_info(render,{MPV_RENDER_PARAM_NEXT_FRAME_INFO,&info});
            const bool newVideo=got>=0 && (info.flags&MPV_RENDER_FRAME_INFO_PRESENT) && !(info.flags&(MPV_RENDER_FRAME_INFO_REDRAW|MPV_RENDER_FRAME_INFO_REPEAT));
            if(mpv_render_context_render(render,frame)<0)break;
            recordFeedback(newVideo);
            if(!eglSwapBuffers(egl,out))break;
            mpv_render_context_report_swap(render);shown=true;shownHdr=next;
        }
        clearFeedback();
        shown=false;shownHdr=false;
        if(render){mpv_render_context_set_update_callback(render,nullptr,nullptr);mpv_render_context_free(render);render=nullptr;}
        if(egl && context)eglMakeCurrent(egl,EGL_NO_SURFACE,EGL_NO_SURFACE,EGL_NO_CONTEXT);
        if(out){eglDestroySurface(egl,out);out=EGL_NO_SURFACE;}
        if(context){eglDestroyContext(egl,context);context=EGL_NO_CONTEXT;}
        if(native){wl_egl_window_destroy(native);native=nullptr;}
        if(child){wl_surface_attach(child,nullptr,0,0);wl_surface_commit(child);wl_display_flush(display);}
        eglReleaseThread();
    }
};
InlineVideo::InlineVideo():state(new Impl){}
InlineVideo::~InlineVideo(){stop();}
std::shared_ptr<InlineVideo> InlineVideo::create(wl_display* d,wl_surface* parent,VideoGeometry geom){
    auto s=std::shared_ptr<InlineVideo>(new InlineVideo());
    if(!s->state->attach(d,parent,geom))return {};
    return s;
}
bool InlineVideo::start(mpv_handle* mpv){
    auto& s=*state;s.halt=false;s.initialized=false;s.ok=false;s.notified=true;s.dirty=true;
    s.thread=std::thread(&Impl::run,&s,mpv);
    std::unique_lock<std::mutex> lock(s.sync);s.startup.wait(lock,[&]{return s.initialized;});return s.ok;
}
void InlineVideo::stop(){auto& s=*state;s.halt=true;s.wake.notify_all();if(s.thread.joinable())s.thread.join();overlay(nullptr,0,0,0);}
void InlineVideo::resize(wl_surface* parent,VideoGeometry g){
    auto& s=*state;
    {std::lock_guard<std::mutex> lock(s.sync);s.geom=g;}
    // Called while the JVM holds the AWT lock and owns the borrowed parent.
    wl_subsurface_set_position(s.role,g.x,g.y);
    if(s.hud)s.hud->resize(g);
    wl_surface_commit(parent);
    wl_display_flush(s.display);
    s.dirty=true;s.wake.notify_one();
}
InlineVideo::OverlayResult InlineVideo::overlay(const unsigned char* pixels,int w,int h,int stride){
    return state->hud ? state->hud->draw(pixels,w,h,stride) : OverlayResult::unavailable;
}
bool InlineVideo::wantsHdr()const{return state->ready&&state->bits>=10;}
void InlineVideo::setHdr(bool value){state->hdr=value;state->notified=true;state->wake.notify_one();}
bool InlineVideo::showingHdr()const{return state->shownHdr;}
bool InlineVideo::presenting()const{return state->shown;}

std::string InlineVideo::health()const{
    auto& s=*state;
    std::string report=std::string("main-output=")+(s.shownHdr?"pq-bt2020-10bit":(s.shown?"sdr":"pending"))+"\n";
    report+="render-width="+std::to_string(s.bufferWidth.load())+"\nrender-height="+std::to_string(s.bufferHeight.load())+"\n";
    if(s.presentation){
        report+="compositor-presented="+std::to_string(s.presentedFrames.load())+"\n";
        report+="compositor-discarded="+std::to_string(s.discardedFrames.load())+"\n";
        report+="video-frames-presented="+std::to_string(s.videoDisplayed.load())+"\n";
        report+="video-frames-missed="+std::to_string(s.videoMissed.load())+"\n";
        report+="video-frames-unsampled="+std::to_string(s.videoUnmeasured.load())+"\n";
        report+="compositor-unsampled="+std::to_string(s.unmeasured.load())+"\n";
    }
    return report;
}
