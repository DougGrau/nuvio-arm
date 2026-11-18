package com.nuvio.app.features.player.desktop;

import java.awt.Component;
import java.awt.Window;
import java.lang.reflect.Field;
import java.lang.reflect.Method;

/** Controls the pointer on the actual JBR Wayland seat, including fractional-scale outputs. */
final class PlayerPointer {
    private static Method method(Class<?> target, String name, Class<?>... args) throws ReflectiveOperationException {
        Method method = target.getDeclaredMethod(name, args);
        method.setAccessible(true);
        return method;
    }

    private final Method state, over, entered, peer, x, y, getManager, reset, refresh, nativeCursor;
    private final Field componentPeer;

    PlayerPointer() throws ReflectiveOperationException {
        Class<?> toolkit = Class.forName("sun.awt.wl.WLToolkit");
        Class<?> input = Class.forName("sun.awt.wl.WLInputState");
        Class<?> manager = Class.forName("sun.awt.wl.WLCursorManager");
        Class<?> component = Class.forName("sun.awt.wl.WLComponentPeer");
        state = method(toolkit,"getInputState");
        over = method(input,"isPointerOverSurface");
        entered = method(input,"pointerEnterSerial");
        peer = method(input,"peerForPointerEvents");
        x = method(input,"getPointerX");
        y = method(input,"getPointerY");
        getManager = method(manager,"getInstance");
        reset = method(manager,"reset");
        refresh = method(manager,"updateCursorImmediatelyFor",component);
        nativeCursor = method(manager,"nativeSetCursor",long.class,int.class,long.class);
        componentPeer = Component.class.getDeclaredField("peer");
        componentPeer.setAccessible(true);
    }

    // A false return means that another surface now owns this seat's cursor.
    boolean change(Window owner, boolean hide, int left, int top, int width, int height, int scale)
        throws ReflectiveOperationException {
        Object s = state.invoke(null);
        Object actualPeer = peer.invoke(s);
        if (!(boolean)over.invoke(s) || actualPeer == null || actualPeer != componentPeer.get(owner)) return false;
        long serial = (long)entered.invoke(s);
        if (serial == 0) return false;
        int px = (int)x.invoke(s), py = (int)y.invoke(s);
        if (hide && (px < left || py < top || px >= left + width || py >= top + height)) return false;
        Object manager = getManager.invoke(null);
        reset.invoke(manager);
        // JBR's -1 no-image cursor detaches the buffer from its wl_pointer cursor surface.
        // Its custom-cursor path instead falls back to the default arrow on HiDPI outputs.
        if (hide) nativeCursor.invoke(null,-1L,Math.max(scale,1),serial);
        else refresh.invoke(manager,actualPeer);
        return true;
    }
}
