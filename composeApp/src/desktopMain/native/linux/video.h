#pragma once
#include <mpv/client.h>
#include <memory>
#include <string>
#include <wayland-client.h>
struct VideoGeometry { int x, y, width, height; double scale; };
class InlineVideo {
public:
    enum class OverlayResult { unavailable, retry, unchanged, submitted };
    static std::shared_ptr<InlineVideo> create(wl_display*,wl_surface*,VideoGeometry);
    ~InlineVideo();
    bool start(mpv_handle*);
    void stop();
    void resize(wl_surface*,VideoGeometry);
    OverlayResult overlay(const unsigned char* pixels, int width, int height, int stride);
    bool wantsHdr() const;
    void setHdr(bool);
    bool showingHdr() const;
    bool presenting() const;
    std::string health() const;
private:
    struct Impl;
    InlineVideo();
    std::unique_ptr<Impl> state;
};
